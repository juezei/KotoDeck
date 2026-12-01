"""本地 HTTP API 服务（供桌面端/浏览器/移动端 WebView 统一调用）。"""
import http.server
import json
import mimetypes
import os
import secrets
import shutil
import subprocess
import threading
import time
import urllib.parse
import uuid
import zlib

from adapters import BY_NAME, detect_adapter, get_adapter
from core.common import APP_VERSION, DEFAULT_UPDATE_REPO, PROJECTS_DIR, RESOURCE_DIR, ROOT_DIR, load_dotenv, load_json, save_json, unique_source_texts, validate
from core.profiler import build_profiles
from core.project import (
    Project, compute_game_fingerprint, find_project_by_dir,
    find_project_by_fingerprint, list_projects, merge_project_data,
    open_or_create_project, relocate_project,
)
from core.qa import export_review_csv, import_review_csv, run_qa
from core.saves import (
    create_backup, delete_backup, detect_save_dirs, get_vault_dir,
    list_backups, make_cloud_backend, restore_backup, sync_cloud,
    sync_project_translation,
)
from core.llm import PROVIDER_PRESETS, list_models as llm_list_models, test_connection as llm_test_connection
from core.packaging import export_ntpack, export_renpy_tl, export_standalone_patch, import_ntpack
from core.pipeline import run_auto_pipeline, upgrade_project_version
from core.rules import load_rules, save_rules
from core.term_extractor import extract_terms
from core.translator import retranslate_single_line, translate_project, translate_runtime_texts
from core.image_ocr import (
    _previews_dir, load_images_manifest, read_original_image_bytes,
    scan_game_images, set_image_applied, translate_and_render_images, update_single_image,
)
from core.screen_ocr import capture_screen_region, ocr_and_translate_image
from core.updater import check_update, download_update, schedule_frozen_replace
from server.project_helpers import (
    auto_find_cover_image as _auto_find_cover_image,
    ensure_auto_cover as _ensure_auto_cover,
    estimate_translation as _estimate_translation,
    find_game_exe as _find_game_exe,
    import_any_dict as _import_any_dict,
    pick_dialog as _pick_dialog,
    search_entries as _search_entries,
    sync_names_from_dict as _sync_names_from_dict,
)
from server.settings_store import (
    SETTINGS_PATH,
    is_masked as _is_masked,
    load_settings as _store_load_settings,
    mask_secret as _mask_secret,
    normalize_profile as _normalize_profile,
    public_settings as _public_settings,
    resolve_secret as _resolve_secret,
    save_settings as _store_save_settings,
)
from server.tasks import TASKS, TASKS_LOCK, start_bg_task
from core.identity import match_existing_project, scan_games_root
from core.process_manager import GAME_PROCESSES
from core.project import list_project_objects
from server.tasks import cancel_task, get_task, list_tasks
from server.routes_ocr import handle_ocr_post, handle_project_ocr_get, handle_project_ocr_post
from server.routes_runtime import handle_runtime_get, handle_runtime_post
from server.routes_saves import handle_saves_get, handle_saves_post

WEB_DIR = os.path.join(RESOURCE_DIR, "web")
LIVE_LOCK = threading.Lock()
LIVE_RECENT = {}      # project_id -> list[{"src": str, "dst": str, "ts": float}]
LIVE_OVERRIDES = {}   # project_id -> list[{"src": str, "dst": str, "ts": float}]
RATE_LOCK = threading.Lock()
RUNTIME_RATE_BUCKETS = {}  # client_ip -> list[timestamp]
RUNTIME_RATE_LIMIT_PER_MIN = 60
RUNTIME_MAX_BODY_BYTES = 64 * 1024
API_MAX_BODY_BYTES = 16 * 1024 * 1024
LAST_PING = 0.0
API_TOKEN = os.environ.get("NEXTTRANS_API_TOKEN") or secrets.token_urlsafe(24)


class PayloadTooLargeError(Exception):
    pass


def _check_runtime_rate_limit(client_ip):
    """滑动窗口速率限制：每分钟每 IP 最多 RUNTIME_RATE_LIMIT_PER_MIN 次 Runtime 请求。"""
    now = time.time()
    cutoff = now - 60.0
    with RATE_LOCK:
        bucket = RUNTIME_RATE_BUCKETS.get(client_ip)
        if bucket is None:
            bucket = []
            RUNTIME_RATE_BUCKETS[client_ip] = bucket
        bucket[:] = [t for t in bucket if t > cutoff]
        if len(bucket) >= RUNTIME_RATE_LIMIT_PER_MIN:
            return False
        bucket.append(now)
        return True


def _load_settings():
    return _store_load_settings(SETTINGS_PATH)


def _save_settings(patch):
    return _store_save_settings(patch, SETTINGS_PATH)

class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _is_loopback_client(self):
        ip = (self.client_address[0] if self.client_address else "") or ""
        return ip in ("127.0.0.1", "::1", "::ffff:127.0.0.1")

    def _is_runtime_path(self, path=None):
        p = (path if path is not None else self.path).partition("?")[0]
        return p.startswith("/api/runtime/") or p == "/api/xunity/translate"

    def _is_public_get(self, path):
        if path in ("/api/ping", "/api/runtime/dict"):
            return True
        parts = [p for p in path.split("/") if p]
        if len(parts) >= 4 and parts[0] == "api" and parts[1] == "projects":
            if parts[3] == "cover" or (parts[3] == "images" and len(parts) >= 5):
                return True
        return False

    def _extract_token(self):
        tok = (self.headers.get("X-NT-Token") or "").strip()
        if tok:
            return tok
        _, _, qs = self.path.partition("?")
        if qs:
            params = urllib.parse.parse_qs(qs)
            return (params.get("token") or [""])[0].strip()
        return ""

    def _check_auth(self, path, is_post=False):
        if not path.startswith("/api/"):
            return True
        if self._is_runtime_path(path):
            # 本机回环游戏免 Token，非本机（LAN）必须携带有效 Token
            if not self._is_loopback_client():
                tok = self._extract_token()
                if not tok or not secrets.compare_digest(tok, API_TOKEN):
                    self._send_json(401, {"error": "unauthorized"})
                    return False
            ip = (self.client_address[0] if self.client_address else "unknown")
            if not _check_runtime_rate_limit(ip):
                self._send_json(429, {"error": "rate limit exceeded"})
                return False
            return True
        if not is_post and self._is_public_get(path):
            return True
        tok = self._extract_token()
        if not tok or not secrets.compare_digest(tok, API_TOKEN):
            self._send_json(401, {"error": "unauthorized"})
            return False
        return True

    def _send_json(self, code, data):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        if self._is_runtime_path():
            self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self, max_bytes=None):
        limit = max_bytes if max_bytes is not None else (
            RUNTIME_MAX_BODY_BYTES if self._is_runtime_path() else API_MAX_BODY_BYTES
        )
        n = int(self.headers.get("Content-Length") or 0)
        if n < 0 or n > limit:
            if 0 < n <= 65536:
                try:
                    self.rfile.read(n)
                except Exception:
                    pass
            raise PayloadTooLargeError(f"请求体过大（上限 {limit} 字节）")
        return json.loads(self.rfile.read(n).decode("utf-8")) if n else {}

    def do_OPTIONS(self):
        self.send_response(204)
        if self._is_runtime_path():
            self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-NT-Token")
        self.end_headers()

    def _send_file(self, fpath, ctype=None):
        body = open(fpath, "rb").read()
        if not ctype:
            ctype = mimetypes.guess_type(fpath)[0] or "application/octet-stream"
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        self.wfile.write(body)
    def _send_index_html(self):
        fp = os.path.join(WEB_DIR, "index.html")
        with open(fp, "r", encoding="utf-8") as f:
            html = f.read()
        # 仅向本机回环客户端注入 API Token，LAN 匿名访问绝不暴露 Token
        if self._is_loopback_client():
            meta_tag = f'<meta name="nt-token" content="{API_TOKEN}">'
            if "</head>" in html:
                html = html.replace("</head>", f"  {meta_tag}\n</head>", 1)
            else:
                html = meta_tag + html
        body = html.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path, _, qs = self.path.partition("?")
        if path in ("/", "/index.html"):
            return self._send_index_html()
        if path in ("/style.css", "/app.js", "/favicon.svg", "/icon.ico"):
            fp = os.path.join(WEB_DIR, path.lstrip("/"))
            if os.path.isfile(fp):
                ct_map = {
                    ".css": "text/css; charset=utf-8",
                    ".js": "application/javascript; charset=utf-8",
                    ".svg": "image/svg+xml",
                    ".ico": "image/x-icon",
                }
                ct = ct_map.get(os.path.splitext(path)[1].lower(), "application/octet-stream")
                return self._send_file(fp, ct)
        if not self._check_auth(path, is_post=False):
            return
        if path == "/api/projects":
            return self._send_json(200, {"projects": list_projects()})
        if path == "/api/ping":
            global LAST_PING
            LAST_PING = time.time()
            return self._send_json(200, {"ok": True})
        if handle_runtime_get(self, path, qs, load_settings_fn=_load_settings, live_lock=LIVE_LOCK, live_overrides=LIVE_OVERRIDES):
            return
        if path == "/api/settings":
            return self._send_json(200, {"settings": _public_settings(_load_settings())})
        if path == "/api/llm/detect-local":
            from server.settings_store import detect_local_llm_services
            return self._send_json(200, {"services": detect_local_llm_services()})
        if path == "/api/llm/presets":
            return self._send_json(200, {"presets": PROVIDER_PRESETS})
        if path == "/api/update/info":
            import sys
            return self._send_json(200, {"version": APP_VERSION, "is_frozen": bool(getattr(sys, "frozen", False))})
        if handle_saves_get(self, path, qs, load_settings_fn=_load_settings):
            return
        if path == "/api/games/running":
            return self._send_json(200, {"running": GAME_PROCESSES.list_running()})
        if path == "/api/tasks":
            params = urllib.parse.parse_qs(qs)
            pid = (params.get("project_id") or [""])[0].strip()
            lim = min(200, max(1, int((params.get("limit") or ["50"])[0])))
            return self._send_json(200, {"tasks": list_tasks(project_id=pid, limit=lim)})
        if path.startswith("/api/tasks/"):
            tid = path.split("/")[-1]
            view = get_task(tid)
            return self._send_json(200, view) if view else self._send_json(404, {"error": "task not found"})
        parts = [p for p in path.split("/") if p]
        if len(parts) == 4 and parts[0] == "api" and parts[1] == "projects":
            try:
                proj = Project(parts[2])
            except ValueError as e:
                return self._send_json(400, {"error": str(e)})
            sub = parts[3]
            if sub == "save-dirs":
                return self._send_json(200, detect_save_dirs(proj))
            if sub == "estimate":
                return self._send_json(200, _estimate_translation(proj, _load_settings()))
            if sub == "cover":
                cp = proj.cover_path()
                if cp:
                    return self._send_file(cp)
                return self._send_json(404, {"error": "no cover"})
            if sub == "glossary":
                return self._send_json(200, {"glossary": load_json(proj.glossary_path, [])})
            if sub == "terms":
                return self._send_json(200, {"terms": load_json(proj.terms_path, {})})
            if sub == "rules":
                return self._send_json(200, {"rules": load_rules(proj)})
            if sub == "context-cache":
                params = urllib.parse.parse_qs(qs)
                src_q = (params.get("src") or [""])[0].strip() or None
                limit = min(1000, max(10, int((params.get("limit") or ["200"])[0])))
                return self._send_json(200, {"entries": proj.list_context_entries(src=src_q, limit=limit)})
            if sub == "live-recent":
                cache = proj.load_cache()
                locked = proj.get_locked_keys()
                with LIVE_LOCK:
                    recs = list(reversed(LIVE_RECENT.get(proj.id) or []))
                items = [
                    {
                        "src": x["src"],
                        "dst": cache.get(x["src"], x.get("dst", "")),
                        "locked": x["src"] in locked,
                        "ts": x.get("ts", 0),
                    }
                    for x in recs[:40]
                ]
                return self._send_json(200, {"items": items})
            if sub == "entries":
                params = urllib.parse.parse_qs(qs)
                q = (params.get("q") or [""])[0].strip().lower()
                flt = (params.get("filter") or ["all"])[0]
                page = max(1, int((params.get("page") or ["1"])[0]))
                size = min(100, max(10, int((params.get("size") or ["40"])[0])))
                return self._send_json(200, _search_entries(proj, q, flt, page, size))
            if sub == "qa-issues":
                params = urllib.parse.parse_qs(qs)
                cat = (params.get("category") or [""])[0]
                lim = int((params.get("limit") or ["100"])[0])
                rep = load_json(proj.qa_path, {"counts": {}, "issues": []})
                issues = [x for x in rep.get("issues", []) if not cat or x.get("category") == cat][:lim]
                return self._send_json(200, {"counts": rep.get("counts", {}), "issues": issues})
            if handle_project_ocr_get(self, proj, sub, qs):
                return
        self._send_json(404, {"error": "not found"})

    def do_POST(self):
        path = self.path.partition("?")[0]
        if not self._check_auth(path, is_post=True):
            return
        try:
            body = self._read_json()
            if handle_ocr_post(self, path, body, load_settings_fn=_load_settings):
                return
            if handle_runtime_post(self, path, body, load_settings_fn=_load_settings, live_lock=LIVE_LOCK, live_recent=LIVE_RECENT):
                return
            if self.path == "/api/settings":
                return self._send_json(200, {"settings": _public_settings(_save_settings(body))})
            if self.path == "/api/test-llm":
                st = _load_settings()
                cfg = {
                    "protocol": body.get("protocol") or st.get("protocol", "openai"),
                    "api_base": body.get("api_base") or st["api_base"],
                    "api_key": _resolve_secret(body.get("api_key"), st["api_key"]) if "api_key" in body else st["api_key"],
                    "model": body.get("model") or st["model"],
                    "timeout": int(body.get("timeout") or st.get("timeout", 25)),
                }
                return self._send_json(200, llm_test_connection(cfg))
            if self.path == "/api/llm/models":
                st = _load_settings()
                cfg = {
                    "protocol": body.get("protocol") or st.get("protocol", "openai"),
                    "api_base": body.get("api_base") or st["api_base"],
                    "api_key": _resolve_secret(body.get("api_key"), st["api_key"]) if "api_key" in body else st["api_key"],
                }
                return self._send_json(200, {"models": llm_list_models(cfg)})
            if self.path == "/api/llm/profiles":
                st = _load_settings()
                profs = list(st["llm_profiles"])
                act = body.get("action") or "save"
                if act == "activate":
                    pid = str(body.get("id") or "")
                    if not any(x["id"] == pid for x in profs):
                        return self._send_json(400, {"error": "方案不存在"})
                    return self._send_json(200, {"settings": _public_settings(_save_settings({"active_profile_id": pid}))})
                if act == "delete":
                    pid = str(body.get("id") or "")
                    if len(profs) <= 1:
                        return self._send_json(400, {"error": "至少保留一个大模型配置方案"})
                    profs = [x for x in profs if x["id"] != pid]
                    new_act = st["active_profile_id"] if any(x["id"] == st["active_profile_id"] for x in profs) else profs[0]["id"]
                    return self._send_json(200, {"settings": _public_settings(_save_settings({"llm_profiles": profs, "active_profile_id": new_act}))})
                prof = _normalize_profile(body.get("profile") or {})
                idx = next((i for i, x in enumerate(profs) if x["id"] == prof["id"]), -1)
                if idx >= 0:
                    if _is_masked(prof["api_key"]):
                        prof["api_key"] = profs[idx].get("api_key", "")
                    profs[idx] = prof
                else:
                    if _is_masked(prof["api_key"]):
                        prof["api_key"] = ""
                    profs.append(prof)
                patch = {"llm_profiles": profs}
                if body.get("activate"):
                    patch["active_profile_id"] = prof["id"]
                saved = _save_settings(patch)
                pub_prof = dict(prof, api_key=_mask_secret(prof["api_key"]))
                return self._send_json(200, {"profile": pub_prof, "settings": _public_settings(saved)})
            if self.path == "/api/update/check":
                st = _load_settings()
                cfg = {**st, **{k: v for k, v in body.items() if v is not None}}
                return self._send_json(200, check_update(cfg))
            if self.path == "/api/update/apply":
                import sys
                dl = (body.get("download_url") or "").strip()
                if not dl:
                    return self._send_json(400, {"error": "缺少更新包下载地址"})
                def _run_upd(cb, stop_ev):
                    pkg = download_update(dl, progress_cb=cb, stop_event=stop_ev, expected_sha256=(body.get("sha256") or "").strip())
                    if getattr(sys, "frozen", False):
                        res = schedule_frozen_replace(pkg["src_dir"], pkg["tmp_root"])
                        return {**res, "mode": "frozen_auto_restart"}
                    return {"applying": False, "mode": "source_downloaded", "src_dir": pkg["src_dir"]}
                return self._send_json(200, {"task_id": start_bg_task(_run_upd)})
            if self.path == "/api/browse-folder":
                return self._send_json(200, {"path": _pick_dialog("folder")})
            if self.path == "/api/browse-exe":
                return self._send_json(200, {"path": _pick_dialog("exe")})
            if self.path == "/api/browse-image":
                return self._send_json(200, {"path": _pick_dialog("image")})
            if self.path == "/api/browse-file":
                return self._send_json(200, {"path": _pick_dialog("file")})
            if handle_saves_post(self, path, body, load_settings_fn=_load_settings):
                return
            if self.path == "/api/projects/identify":
                raw = (body.get("game_dir") or body.get("path") or "").strip().strip('"')
                gdir = os.path.dirname(os.path.abspath(raw)) if os.path.isfile(raw) else raw
                if not gdir or not os.path.isdir(gdir):
                    return self._send_json(400, {"error": f"目录不存在：{gdir}"})
                forced_eng = (body.get("engine") or "").strip()
                ad = get_adapter(forced_eng) if forced_eng in BY_NAME else detect_adapter(gdir)
                if not ad:
                    return self._send_json(400, {"error": "未识别出支持的游戏引擎"})
                m = match_existing_project(gdir, ad.name, list_project_objects())
                mp = m["project"]
                return self._send_json(200, {
                    "engine": ad.name,
                    "engine_display": ad.display_name,
                    "matched": m["matched"],
                    "match_type": m["match_type"],
                    "confidence": m["confidence"],
                    "reason": m["reason"],
                    "fingerprint": m["fingerprint"],
                    "matched_project": mp.stats() if mp else None,
                })
            if self.path == "/api/projects/scan":
                root_dir = (body.get("root_dir") or body.get("path") or "").strip().strip('"')
                if not root_dir or not os.path.isdir(root_dir):
                    return self._send_json(400, {"error": f"扫描目录不存在：{root_dir}"})
                depth = int(body.get("max_depth") or 3)
                found = scan_games_root(root_dir, list_project_objects(), max_depth=depth)
                return self._send_json(200, {"root_dir": os.path.abspath(root_dir), "count": len(found), "games": found})
            if self.path == "/api/projects/open":
                raw = (body.get("game_dir") or body.get("path") or "").strip().strip('"')
                if not raw:
                    return self._send_json(400, {"error": "请选择游戏目录或主程序文件"})
                exe_path = ""
                if os.path.isfile(raw):
                    exe_path = os.path.abspath(raw)
                    gdir = os.path.dirname(exe_path)
                else:
                    gdir = raw
                if not os.path.isdir(gdir):
                    return self._send_json(400, {"error": f"目录不存在：{gdir}"})
                forced_eng = (body.get("engine") or "").strip()
                ad = get_adapter(forced_eng) if forced_eng in BY_NAME else detect_adapter(gdir)
                if not ad:
                    if exe_path or (body.get("allow_generic", True) and _find_game_exe(gdir)):
                        ad = get_adapter("generic")
                    else:
                        return self._send_json(400, {"error": "未识别出支持的游戏引擎，且目录中未找到 .exe 主程序"})
                reloc_id = (body.get("relocate_project_id") or "").strip()
                if reloc_id:
                    proj = relocate_project(Project(reloc_id), gdir, new_engine=ad.name, exe_path=exe_path)
                    _ensure_auto_cover(proj, gdir)
                    _save_settings({"last_project_id": proj.id})
                    return self._send_json(200, {"project": proj.stats(), "relocated": True})
                if not body.get("force_new") and not find_project_by_dir(gdir):
                    m = match_existing_project(gdir, ad.name, list_project_objects())
                    matched = m["project"] if (m["matched"] and m["match_type"] != "exact_dir") else None
                    if matched:
                        return self._send_json(200, {
                            "need_confirm": True,
                            "fingerprint": m["fingerprint"],
                            "match_type": m["match_type"],
                            "confidence": m["confidence"],
                            "reason": m["reason"],
                            "new_game_dir": os.path.abspath(gdir),
                            "new_exe_path": exe_path,
                            "engine": ad.name,
                            "matched_project": matched.stats(),
                        })
                proj = open_or_create_project(gdir, ad.name, exe_path=exe_path)
                _ensure_auto_cover(proj, gdir)
                _save_settings({"last_project_id": proj.id})
                return self._send_json(200, {"project": proj.stats()})
            parts = [p for p in self.path.split("/") if p]
            if len(parts) == 4 and parts[0] == "api" and parts[1] == "tasks" and parts[3] in ("stop", "cancel"):
                ok = cancel_task(parts[2])
                return self._send_json(200, {"ok": ok})

            if len(parts) == 4 and parts[0] == "api" and parts[1] == "projects":
                proj, action = Project(parts[2]), parts[3]
                ad = get_adapter(proj.meta.get("engine", "renpy"))
                gdir = proj.meta.get("game_dir", "")
                if action == "relocate":
                    raw = (body.get("game_dir") or body.get("path") or "").strip().strip('"')
                    if not raw:
                        return self._send_json(400, {"error": "请选择新版游戏目录或主程序 .exe"})
                    exe_path = ""
                    if os.path.isfile(raw):
                        exe_path = os.path.abspath(raw)
                        new_dir = os.path.dirname(exe_path)
                    else:
                        new_dir = raw
                    if not os.path.isdir(new_dir):
                        return self._send_json(400, {"error": f"目录不存在：{new_dir}"})
                    det = detect_adapter(new_dir)
                    new_eng = det.name if det else proj.meta.get("engine", "renpy")
                    relocate_project(proj, new_dir, new_engine=new_eng, exe_path=exe_path)
                    _ensure_auto_cover(proj, new_dir)
                    _save_settings({"last_project_id": proj.id})
                    return self._send_json(200, {"result": {"relocated_to": new_dir, "engine": new_eng}, "project": proj.stats()})
                if action == "merge-from":
                    src_id = (body.get("source_project_id") or "").strip()
                    if not src_id or src_id == proj.id:
                        return self._send_json(400, {"error": "请选择另一个来源游戏"})
                    res = merge_project_data(proj, Project(src_id), overwrite=bool(body.get("overwrite", False)))
                    return self._send_json(200, {"result": res, "project": proj.stats()})
                if action == "update-meta":
                    upd = {}
                    if "name" in body and str(body["name"]).strip():
                        upd["name"] = str(body["name"]).strip()
                    if "note" in body:
                        upd["note"] = str(body["note"] or "")
                    if "tags" in body and isinstance(body["tags"], list):
                        seen, clean = set(), []
                        for t in body["tags"]:
                            ts = str(t).strip()
                            if ts and ts not in seen:
                                seen.add(ts)
                                clean.append(ts)
                        upd["tags"] = clean
                    if "engine" in body and body["engine"] in BY_NAME:
                        upd["engine"] = body["engine"]
                    if "favorite" in body:
                        upd["favorite"] = bool(body["favorite"])
                    if "translation_mode" in body and body["translation_mode"] in ("auto", "official_zh"):
                        upd["translation_mode"] = body["translation_mode"]
                    if "play_status" in body and body["play_status"] in ("unplayed", "playing", "completed", "dropped"):
                        upd["play_status"] = body["play_status"]
                    if upd:
                        proj.save_meta(**upd)
                    return self._send_json(200, {"result": {"ok": True}, "project": proj.stats()})
                if action == "cover":
                    if body.get("action") == "delete":
                        old = proj.cover_path()
                        if old and os.path.isfile(old):
                            try:
                                os.remove(old)
                            except OSError:
                                pass
                        proj.save_meta(cover="")
                        return self._send_json(200, {"result": {"deleted": True}, "project": proj.stats()})
                    src_img = (body.get("path") or "").strip().strip('"')
                    if not src_img or not os.path.isfile(src_img):
                        return self._send_json(400, {"error": f"图片文件不存在：{src_img}"})
                    ext = os.path.splitext(src_img)[1].lower() or ".png"
                    if ext not in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"):
                        return self._send_json(400, {"error": "不支持的图片格式"})
                    old = proj.cover_path()
                    if old and os.path.isfile(old):
                        try:
                            os.remove(old)
                        except OSError:
                            pass
                    fname = f"cover{ext}"
                    shutil.copy2(src_img, os.path.join(proj.dir, fname))
                    proj.save_meta(cover=fname)
                    return self._send_json(200, {"result": {"cover": fname}, "project": proj.stats()})
                if action == "auto-cover":
                    found = _auto_find_cover_image(gdir, proj.meta.get("engine", ""))
                    if not found:
                        return self._send_json(400, {"error": "未在游戏目录中自动找到合适的标题图或封面，请点击「选择封面图片」手动指定"})
                    ext = os.path.splitext(found)[1].lower() or ".png"
                    old = proj.cover_path()
                    if old and os.path.isfile(old):
                        try:
                            os.remove(old)
                        except OSError:
                            pass
                    fname = f"cover{ext}"
                    shutil.copy2(found, os.path.join(proj.dir, fname))
                    proj.save_meta(cover=fname)
                    return self._send_json(200, {"result": {"cover": fname, "source": found}, "project": proj.stats()})
                if action == "cloud-sync":
                    st = _load_settings()
                    cfg = {**st, **{k: v for k, v in body.items() if v is not None}}
                    res = sync_project_translation(proj, cfg, direction=body.get("direction") or "both")
                    return self._send_json(200, {"result": res, "project": proj.stats()})
                if handle_project_ocr_post(self, proj, gdir, action, body, load_settings_fn=_load_settings):
                    return
                if action == "extract":
                    return self._send_json(200, {"result": ad.extract(proj, gdir), "project": proj.stats()})
                if action == "mount":
                    st = _load_settings()
                    kw = {"capture_missed": bool(body.get("capture_missed", st.get("capture_missed", True)))}
                    if ad.name == "renpy":
                        kw["auto_font"] = bool(body.get("auto_font", st.get("auto_font", True)))
                    return self._send_json(200, {"result": ad.install_hook(proj, gdir, **kw), "project": proj.stats()})
                if action == "unmount":
                    return self._send_json(200, {"result": ad.uninstall_hook(proj, gdir), "project": proj.stats()})
                if action == "launch":
                    st = _load_settings()
                    is_no_tr = (proj.meta.get("translation_mode") == "official_zh") or (ad.name == "generic")
                    auto_mount = False if is_no_tr else body.get("auto_mount", st.get("auto_mount_on_launch", True))
                    mounted_now = False
                    if auto_mount and not proj.meta.get("hook_installed") and proj.load_cache():
                        kw = {"capture_missed": bool(body.get("capture_missed", st.get("capture_missed", True)))}
                        if ad.name == "renpy":
                            kw["auto_font"] = bool(body.get("auto_font", st.get("auto_font", True)))
                        ad.install_hook(proj, gdir, **kw)
                        mounted_now = True
                    if (proj.meta.get("play_status") or "unplayed") == "unplayed":
                        proj.save_meta(play_status="playing")
                    saved_exe = proj.meta.get("exe_path", "")
                    exe = saved_exe if (saved_exe and os.path.isfile(saved_exe)) else _find_game_exe(gdir)
                    if not exe:
                        return self._send_json(400, {"error": "未在游戏目录找到可启动的 .exe"})
                    auto_backed = ""
                    if bool(body.get("auto_backup", st.get("auto_backup_on_launch", False))):
                        try:
                            bk = create_backup(proj, st.get("save_backup_dir"), note="启动前自动备份", auto=True)
                            auto_backed = bk["id"]
                        except Exception:
                            pass
                    def _on_exit(p_obj, elapsed_sec, _st=st):
                        if elapsed_sec >= 10 and bool(_st.get("auto_backup_on_launch", False)):
                            try:
                                create_backup(p_obj, _st.get("save_backup_dir"), note="退出游戏后自动备份", auto=True)
                            except Exception:
                                pass
                    launch_info = GAME_PROCESSES.launch(proj, exe, on_exit=_on_exit)
                    _save_settings({"last_project_id": proj.id})
                    return self._send_json(200, {
                        "result": {
                            "launched": exe,
                            "pid": launch_info["pid"],
                            "auto_mounted": mounted_now,
                            "auto_backup": auto_backed,
                        },
                        "project": proj.stats(),
                    })
                if action == "save-dir":
                    sd = (body.get("save_dir") or "").strip()
                    proj.save_meta(save_dir=os.path.abspath(sd) if sd else "")
                    return self._send_json(200, {"result": detect_save_dirs(proj), "project": proj.stats()})
                if action == "delete":
                    shutil.rmtree(proj.dir, ignore_errors=True)
                    return self._send_json(200, {"result": {"deleted": proj.id}})
                if action == "open-dir":
                    which = body.get("which")
                    if which == "project":
                        target = proj.dir
                    elif which == "save":
                        target = (body.get("path") or "").strip() or detect_save_dirs(proj).get("primary", "")
                    else:
                        target = gdir
                    if target and os.path.isdir(target):
                        os.startfile(target)
                    return self._send_json(200, {"result": {"opened": target}})
                if action == "export-csv":
                    out_csv = os.path.join(proj.dir, "review.csv")
                    src_j = proj.google_path if body.get("source") == "google" else proj.qa_path
                    n = export_review_csv(proj, src_j, out_csv, category=body.get("category") or None)
                    return self._send_json(200, {"result": {"csv": out_csv, "rows": n}})
                if action == "export-patch":
                    res = export_standalone_patch(proj, out_zip=(body.get("out_path") or "").strip() or None)
                    return self._send_json(200, {"result": res})
                if action == "export-renpy-tl":
                    res = export_renpy_tl(proj, lang=(body.get("lang") or "schinese").strip(), out_dir=(body.get("out_dir") or "").strip() or None)
                    return self._send_json(200, {"result": res})
                if action == "export-ntpack":
                    res = export_ntpack(proj, out_path=(body.get("out_path") or "").strip() or None)
                    return self._send_json(200, {"result": res})
                if action == "import-ntpack":
                    res = import_ntpack(proj, (body.get("path") or "").strip(), overwrite=bool(body.get("overwrite", False)))
                    return self._send_json(200, {"result": res, "project": proj.stats()})
                if action == "import-csv":
                    cp = (body.get("path") or "").strip() or os.path.join(proj.dir, "review.csv")
                    if not os.path.exists(cp):
                        return self._send_json(400, {"error": f"CSV 不存在：{cp}"})
                    return self._send_json(200, {"result": import_review_csv(proj, cp), "project": proj.stats()})
                if action == "qa":
                    rep = run_qa(proj)
                    return self._send_json(200, {"counts": rep["counts"], "total_checked": rep["total_checked"]})
                if action == "export-mtool":
                    return self._send_json(200, {"result": ad.export_mtool(proj, template_path=body.get("template_path") or None)})
                if action == "import-dict":
                    sp = (body.get("path") or "").strip()
                    if not sp or not os.path.exists(sp):
                        return self._send_json(400, {"error": f"词库文件不存在：{sp}"})
                    mode = (body.get("mode") or "merge").strip()
                    return self._send_json(200, {"result": _import_any_dict(proj, sp, mode=mode), "project": proj.stats()})
                if action == "glossary":
                    save_json(proj.glossary_path, body.get("glossary") or [])
                    return self._send_json(200, {"result": {"saved": len(body.get("glossary") or [])}})
                if action == "terms":
                    save_json(proj.terms_path, body.get("terms") or {})
                    return self._send_json(200, {"result": {"saved": len(body.get("terms") or {})}})
                if action == "cache-update":
                    src, dst = body.get("src", ""), body.get("dst", "")
                    err = validate(src, dst)
                    if err:
                        return self._send_json(400, {"error": err})
                    cache = proj.load_cache()
                    cache[src] = dst
                    proj.save_cache(cache)
                    return self._send_json(200, {"result": {"ok": True}, "project": proj.stats()})
                if action == "import-missed":
                    mp = os.path.join(gdir, "nexttrans_missed.json")
                    if not os.path.exists(mp):
                        return self._send_json(200, {"result": {"imported": 0, "note": "未发现 nexttrans_missed.json"}})
                    missed = load_json(mp, {})
                    ui = load_json(proj.ui_path, {"count": 0, "items": []})
                    exist = {x["text"] for x in ui["items"]}
                    added = 0
                    for k in missed:
                        if k not in exist:
                            ui["items"].append({"id": f"runtime:{len(ui['items'])}", "file": "runtime_missed", "type": "runtime", "text": k, "dst": ""})
                            exist.add(k)
                            added += 1
                    ui["count"] = len(ui["items"])
                    save_json(proj.ui_path, ui)
                    return self._send_json(200, {"result": {"imported": added}, "project": proj.stats()})
                if action == "rules":
                    saved = save_rules(proj, body.get("rules") if isinstance(body.get("rules"), dict) else body)
                    return self._send_json(200, {"rules": saved})
                if action == "context-cache":
                    op = (body.get("op") or "upsert").strip().lower()
                    if op == "delete":
                        ch = (body.get("context_hash") or "").strip()
                        if not ch:
                            return self._send_json(400, {"error": "missing context_hash"})
                        ok = proj.delete_context_entry(ch)
                        return self._send_json(200, {"ok": ok, "context_hash": ch})
                    items = body.get("items") if isinstance(body.get("items"), list) else [body]
                    locked_flag = bool(body.get("locked", True))
                    st = "locked" if locked_flag else "auto"
                    src_tag = "manual" if locked_flag else "llm"
                    written = proj.update_context_cache(items, source=src_tag, status=st, respect_locked=not locked_flag)
                    return self._send_json(200, {"ok": True, "written": written})
                if action == "live-override":
                    src = body.get("src") or ""
                    dst = (body.get("dst") or "").strip()
                    eng = (proj.meta.get("engine") or "").strip().lower() or None
                    err = validate(src, dst, engine=eng)
                    if err:
                        return self._send_json(400, {"error": err})
                    proj.update_cache({src: dst}, source="manual", status="locked", respect_locked=False)
                    now = time.time()
                    with LIVE_LOCK:
                        ov = LIVE_OVERRIDES.setdefault(proj.id, [])
                        ov.append({"src": src, "dst": dst, "ts": now})
                        if len(ov) > 200:
                            del ov[:-200]
                        recs = LIVE_RECENT.setdefault(proj.id, [])
                        recs[:] = [x for x in recs if x["src"] != src]
                        recs.append({"src": src, "dst": dst, "ts": now})
                    return self._send_json(200, {"ok": True, "src": src, "dst": dst, "locked": True})
                if action == "live-retranslate":
                    src = body.get("src") or ""
                    st = _load_settings()
                    cfg = {
                        "engine": body.get("engine") or st.get("engine", "llm"),
                        "protocol": body.get("protocol") or st.get("protocol", "openai"),
                        "api_base": body.get("api_base") or st["api_base"],
                        "api_key": _resolve_secret(body.get("api_key"), st["api_key"]) if "api_key" in body else st["api_key"],
                        "model": body.get("model") or st["model"],
                        "temperature": float(body.get("temperature") if body.get("temperature") is not None else st.get("temperature", 0.3)),
                        "timeout": int(body.get("timeout") or st.get("timeout", 30)),
                        "custom_prompt": st.get("custom_prompt", ""),
                        "source_lang": body.get("source_lang") or proj.meta.get("source_lang") or "auto",
                        "prompt_preset": body.get("prompt_preset") or st.get("prompt_preset", ""),
                    }
                    res = retranslate_single_line(proj, src, cfg, old_dst=body.get("old_dst") or "", note=body.get("note") or "")
                    now = time.time()
                    with LIVE_LOCK:
                        ov = LIVE_OVERRIDES.setdefault(proj.id, [])
                        ov.append({"src": res["src"], "dst": res["dst"], "ts": now})
                        if len(ov) > 200:
                            del ov[:-200]
                        recs = LIVE_RECENT.setdefault(proj.id, [])
                        recs[:] = [x for x in recs if x["src"] != res["src"]]
                        recs.append({"src": res["src"], "dst": res["dst"], "ts": now})
                    return self._send_json(200, {"ok": True, **res})
                if action in ("translate", "retranslate", "profiles", "extract-terms", "auto-pipeline", "upgrade-version"):
                    st = _load_settings()
                    eng = body.get("engine") or st.get("engine", "llm")
                    proto = body.get("protocol") or st.get("protocol", "openai")
                    cfg = {
                        "engine": eng,
                        "protocol": proto,
                        "api_base": body.get("api_base") or st["api_base"],
                        "api_key": _resolve_secret(body.get("api_key"), st["api_key"]) if "api_key" in body else st["api_key"],
                        "model": body.get("model") or st["model"],
                        "temperature": float(body.get("temperature") if body.get("temperature") is not None else st.get("temperature", 0.3)),
                        "batch_size": int(body.get("batch_size") or st.get("batch_size", 30)),
                        "window": int(body.get("window") or 50),
                        "workers": int(body.get("workers") or st.get("workers", 4)),
                        "timeout": int(body.get("timeout") or st.get("timeout", 90)),
                        "custom_prompt": body.get("custom_prompt") if "custom_prompt" in body else st.get("custom_prompt", ""),
                        "source_lang": body.get("source_lang") or proj.meta.get("source_lang") or "auto",
                        "prompt_preset": body.get("prompt_preset") or st.get("prompt_preset", ""),
                        "output_format": body.get("output_format") or st.get("output_format", "json"),
                        "max_batch_chars": int(body.get("max_batch_chars") or st.get("max_batch_chars", 2200)),
                        "context_mode": body.get("context_mode") or st.get("context_mode", "window"),
                        "polish_all": bool(body.get("polish_all", False)),
                        "reset_polish": bool(body.get("reset_polish", False)),
                        "google_fallback": True,
                    }
                    fb_pid = (body.get("fallback_profile_id") or st.get("fallback_profile_id") or "").strip()
                    if fb_pid:
                        fb_p = next((x for x in (st.get("llm_profiles") or []) if x.get("id") == fb_pid), None)
                        if fb_p:
                            cfg["fallback_cfg"] = dict(fb_p)
                    if eng != "google" and proto != "ollama" and not cfg["api_key"]:
                        return self._send_json(400, {"error": "请先在「AI 配置」中填写 API Key，或切换为本地 Ollama / 免费 Google 模式"})
                    if action == "profiles":
                        tid = start_bg_task(lambda cb, _s: build_profiles(proj, cfg, force=bool(body.get("force")), progress_cb=cb))
                    elif action == "extract-terms":
                        tid = start_bg_task(lambda cb, _s: extract_terms(proj, cfg, progress_cb=cb))
                    elif action == "auto-pipeline":
                        tid = start_bg_task(lambda cb, stop_ev: run_auto_pipeline(
                            proj, cfg, adapter=ad, game_dir=gdir,
                            force_extract=bool(body.get("force_extract", False)),
                            auto_profiles=bool(body.get("auto_profiles", True)),
                            auto_terms=bool(body.get("auto_terms", True)),
                            auto_mount=bool(body.get("auto_mount", True)),
                            auto_font=bool(body.get("auto_font", st.get("auto_font", True))),
                            capture_missed=bool(body.get("capture_missed", st.get("capture_missed", True))),
                            progress_cb=cb, stop_event=stop_ev,
                        ))
                    elif action == "upgrade-version":
                        new_dir = (body.get("new_game_dir") or "").strip().strip('"')
                        if not new_dir or not os.path.isdir(new_dir):
                            return self._send_json(400, {"error": "请先选择新版本游戏目录"})
                        tid = start_bg_task(lambda cb, stop_ev: upgrade_project_version(
                            proj, new_dir, cfg,
                            vault_dir=st.get("save_backup_dir", ""),
                            migrate_saves=bool(body.get("migrate_saves", True)),
                            auto_translate=bool(body.get("auto_translate", True)),
                            auto_mount=bool(body.get("auto_mount", True)),
                            auto_font=bool(body.get("auto_font", st.get("auto_font", True))),
                            capture_missed=bool(body.get("capture_missed", st.get("capture_missed", True))),
                            progress_cb=cb, stop_event=stop_ev,
                        ))
                    else:
                        if action == "retranslate":
                            src_kind = body.get("source") or "qa"
                            cfg["retranslate"] = proj.failed_path if src_kind == "failed" else (proj.google_path if src_kind == "google" else proj.qa_path)
                            cfg["category"] = body.get("category", "")
                        tid = start_bg_task(lambda cb, stop_ev: translate_project(proj, cfg, progress_cb=cb, stop_event=stop_ev))
                    return self._send_json(200, {"task_id": tid})
            self._send_json(404, {"error": "unknown endpoint"})
        except PayloadTooLargeError as e:
            self._send_json(413, {"error": str(e)})
        except ValueError as e:
            self._send_json(400, {"error": str(e)})
        except Exception as e:
            self._send_json(500, {"error": str(e)})


def run_server(host="127.0.0.1", port=8765):
    load_dotenv()
    connect_host = "127.0.0.1" if host in ("0.0.0.0", "", "::") else host
    os.environ["NEXTTRANS_SERVER_URL"] = f"http://{connect_host}:{port}"
    srv = http.server.ThreadingHTTPServer((host, port), Handler)
    print(f"NextTrans 服务已启动：http://{host}:{port} （按 Ctrl+C 停止）")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n服务已停止。")
    finally:
        srv.server_close()
