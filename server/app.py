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
WEB_DIR = os.path.join(RESOURCE_DIR, "web")
SETTINGS_PATH = os.path.join(PROJECTS_DIR, "_settings.json")
TASKS = {}
TASKS_LOCK = threading.Lock()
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


def _mask_secret(val):
    s = str(val or "").strip()
    if not s:
        return ""
    if len(s) <= 8:
        return "****"
    return f"{s[:3]}****{s[-4:]}"


def _is_masked(val):
    return isinstance(val, str) and "****" in val


def _public_settings(st):
    pub = dict(st)
    pub["api_key"] = _mask_secret(st.get("api_key", ""))
    pub["webdav_pass"] = _mask_secret(st.get("webdav_pass", ""))
    profs = []
    for p in st.get("llm_profiles") or []:
        cp = dict(p)
        cp["api_key"] = _mask_secret(p.get("api_key", ""))
        profs.append(cp)
    pub["llm_profiles"] = profs
    return pub


def _resolve_secret(val, fallback):
    if val is None or _is_masked(val):
        return fallback
    return val
def _normalize_profile(p):
    return {
        "id": str(p.get("id") or uuid.uuid4().hex[:8]),
        "name": (p.get("name") or "默认接口").strip(),
        "protocol": (p.get("protocol") or "openai").strip().lower(),
        "api_base": (p.get("api_base") or "https://api.openai.com/v1").strip(),
        "api_key": (p.get("api_key") or "").strip(),
        "model": (p.get("model") or "gpt-4o-mini").strip(),
        "temperature": float(p.get("temperature") if p.get("temperature") is not None else 0.3),
        "batch_size": max(1, int(p.get("batch_size") or 30)),
        "workers": max(1, int(p.get("workers") or 4)),
        "timeout": max(10, int(p.get("timeout") or 90)),
        "custom_prompt": str(p.get("custom_prompt") or ""),
    }


def _load_settings():
    load_dotenv()
    s = load_json(SETTINGS_PATH, {})
    base_api = s.get("api_base") or os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1")
    base_key = s.get("api_key") or os.getenv("OPENAI_API_KEY", "")
    base_model = s.get("model") or os.getenv("OPENAI_MODEL", "gpt-4o-mini")
    raw_profiles = s.get("llm_profiles")
    if isinstance(raw_profiles, list) and raw_profiles:
        profiles = [_normalize_profile(x) for x in raw_profiles if isinstance(x, dict)]
    else:
        profiles = [_normalize_profile({
            "id": "default",
            "name": "默认大模型接口",
            "protocol": s.get("protocol", "openai"),
            "api_base": base_api,
            "api_key": base_key,
            "model": base_model,
            "temperature": s.get("temperature", 0.3),
            "batch_size": s.get("batch_size", 30),
            "workers": s.get("workers", 4),
            "timeout": s.get("timeout", 90),
            "custom_prompt": s.get("custom_prompt", ""),
        })]
    active_id = s.get("active_profile_id") or profiles[0]["id"]
    active = next((x for x in profiles if x["id"] == active_id), profiles[0])
    active_id = active["id"]
    return {
        "engine": s.get("engine", "llm"),
        "protocol": active["protocol"],
        "api_base": active["api_base"],
        "api_key": active["api_key"],
        "model": active["model"],
        "temperature": active["temperature"],
        "batch_size": active["batch_size"],
        "workers": active["workers"],
        "timeout": active["timeout"],
        "custom_prompt": active["custom_prompt"],
        "llm_profiles": profiles,
        "active_profile_id": active_id,
        "auto_font": bool(s.get("auto_font", True)),
        "auto_mount_on_launch": bool(s.get("auto_mount_on_launch", True)),
        "capture_missed": bool(s.get("capture_missed", True)),
        "font_family": s.get("font_family") or "Microsoft YaHei",
        "font_size": int(s.get("font_size") or 0),
        "last_project_id": s.get("last_project_id") or "",
        "save_backup_dir": s.get("save_backup_dir") or "",
        "auto_backup_on_launch": bool(s.get("auto_backup_on_launch", False)),
        "cloud_provider": s.get("cloud_provider") or "webdav",
        "webdav_url": s.get("webdav_url") or "",
        "webdav_user": s.get("webdav_user") or "",
        "webdav_pass": s.get("webdav_pass") or "",
        "webdav_dir": s.get("webdav_dir") or "NextTrans_Saves",
        "update_source": s.get("update_source") or "github",
        "update_repo": s.get("update_repo") or DEFAULT_UPDATE_REPO,
        "update_manifest_url": s.get("update_manifest_url") or "",
        "update_channel": s.get("update_channel") or "stable",
        "auto_check_update": bool(s.get("auto_check_update", True)),
        "update_proxy_prefix": s.get("update_proxy_prefix") or "",
    }


def _save_settings(patch):
    cur = _load_settings()
    old_prof_keys = {p["id"]: p.get("api_key", "") for p in cur.get("llm_profiles") or []}
    keys = (
        "engine", "protocol", "api_base", "api_key", "model",
        "temperature", "batch_size", "workers", "timeout", "custom_prompt",
        "llm_profiles", "active_profile_id",
        "auto_font", "auto_mount_on_launch", "capture_missed",
        "font_family", "font_size", "last_project_id",
        "save_backup_dir", "auto_backup_on_launch",
        "cloud_provider", "webdav_url", "webdav_user", "webdav_pass", "webdav_dir",
        "update_source", "update_repo", "update_manifest_url",
        "update_channel", "auto_check_update", "update_proxy_prefix",
    )
    for k in keys:
        if k in patch and patch[k] is not None:
            if k in ("api_key", "webdav_pass") and _is_masked(patch[k]):
                continue
            if k == "llm_profiles" and isinstance(patch[k], list):
                merged_profs = []
                for item in patch[k]:
                    if not isinstance(item, dict):
                        continue
                    np = _normalize_profile(item)
                    if _is_masked(np["api_key"]):
                        np["api_key"] = old_prof_keys.get(np["id"], "")
                    merged_profs.append(np)
                if merged_profs:
                    cur[k] = merged_profs
                continue
            cur[k] = patch[k]
    # 若直接修改了顶层 api 字段（兼容旧接口），同步写回当前激活方案
    if "llm_profiles" not in patch and any(k in patch for k in ("protocol", "api_base", "api_key", "model", "temperature", "batch_size", "workers", "timeout", "custom_prompt")):
        for p in cur["llm_profiles"]:
            if p["id"] == cur["active_profile_id"]:
                for k in ("protocol", "api_base", "api_key", "model", "temperature", "batch_size", "workers", "timeout", "custom_prompt"):
                    if k in patch and patch[k] is not None:
                        if k == "api_key" and _is_masked(patch[k]):
                            continue
                        p[k] = patch[k]
                break
    save_json(SETTINGS_PATH, cur)
    return _load_settings()
def _search_entries(proj, q, flt, page, size):
    dc, ui = load_json(proj.contexts_path, {"scenes": []}), load_json(proj.ui_path, {"items": []})
    srcs = unique_source_texts(dc, ui)
    cache = proj.load_cache()
    gf = load_json(proj.google_path, {})
    fl = load_json(proj.failed_path, {})
    qa_map = {x["src"]: x["detail"] for x in load_json(proj.qa_path, {}).get("issues", [])}
    matched = []
    for s in srcs:
        d = cache.get(s, "")
        if flt == "untranslated" and d: continue
        if flt == "translated" and not d: continue
        if flt == "google" and s not in gf: continue
        if flt == "failed" and s not in fl: continue
        if flt == "qa" and s not in qa_map: continue
        if q and q not in s.lower() and q not in d.lower(): continue
        tag = "failed" if s in fl else ("qa" if s in qa_map else ("google" if s in gf else ("ok" if d else "todo")))
        note = str(fl.get(s) or qa_map.get(s) or "")
        matched.append({"src": s, "dst": d, "tag": tag, "note": note})
    start = (page - 1) * size
    return {"total": len(matched), "page": page, "size": size, "items": matched[start:start + size]}
def start_bg_task(fn):
    tid = uuid.uuid4().hex[:10]
    stop_ev = threading.Event()
    with TASKS_LOCK:
        TASKS[tid] = {"id": tid, "status": "running", "progress": {}, "result": None, "error": None, "_stop": stop_ev}

    def _run():
        def _cb(ev):
            with TASKS_LOCK:
                TASKS[tid]["progress"] = ev
        try:
            res = fn(_cb, stop_ev)
            with TASKS_LOCK:
                TASKS[tid].update({"status": "stopped" if stop_ev.is_set() else "done", "result": res})
        except Exception as e:
            with TASKS_LOCK:
                TASKS[tid].update({"status": "error", "error": str(e)})

    threading.Thread(target=_run, daemon=True).start()
    return tid


def _pick_dialog(kind="folder"):
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        if kind == "folder":
            return filedialog.askdirectory(title="选择游戏目录") or ""
        if kind == "exe":
            return filedialog.askopenfilename(
                title="选择游戏主程序文件（例如 Game.exe）",
                filetypes=[("游戏主程序", "*.exe"), ("所有文件", "*.*")],
            ) or ""
        if kind == "image":
            return filedialog.askopenfilename(
                title="选择游戏封面图片",
                filetypes=[("图片文件", "*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.gif"), ("所有文件", "*.*")],
            ) or ""
        return filedialog.askopenfilename(title="选择词库或 MTool 模板文件", filetypes=[("JSON / 词库", "*.json;*.mp3;*.*")]) or ""
    finally:
        root.destroy()
def _find_game_exe(game_dir):
    root = os.path.abspath(game_dir)
    if os.path.basename(root).lower() == "game":
        root = os.path.dirname(root)
    if not os.path.isdir(root):
        return None
    skip = ("unins", "crash", "python", "unitycrash", "dxsetup", "vcredist", "nwjc")
    cands = [fn for fn in sorted(os.listdir(root))
             if fn.lower().endswith(".exe") and not any(s in fn.lower() for s in skip)]
    return os.path.join(root, cands[0]) if cands else None


def _sync_names_from_dict(proj, data):
    """从旧 JSON 词库中自动识别并回填角色固定中文名（glossary.json）与术语表（terms.json）。"""
    # 建立原文 -> 译文索引（含忽略大小写与去首尾空白）
    exact, lower_map = {}, {}
    for k, v in data.items():
        if not isinstance(k, str) or not isinstance(v, str) or k.startswith("MTool_Meta_DO_NOT_REMOVE"):
            continue
        ks, vs = k.strip(), v.strip()
        if not ks or not vs or len(ks) > 40 or len(vs) > 30:
            continue
        exact[ks] = vs
        lower_map.setdefault(ks.lower(), vs)

    glossary = load_json(proj.glossary_path, [])
    terms = load_json(proj.terms_path, {})
    synced_chars = synced_terms = 0

    for ch in glossary:
        if not isinstance(ch, dict):
            continue
        name = (ch.get("name") or "").strip()
        if not name:
            continue
        zh = exact.get(name) or lower_map.get(name.lower()) or ""
        if zh and zh != name:
            if not (ch.get("zh") or "").strip():
                ch["zh"] = zh
                synced_chars += 1
            if name not in terms:
                terms[name] = zh
                synced_terms += 1

    if synced_chars:
        save_json(proj.glossary_path, glossary)
    if synced_terms:
        save_json(proj.terms_path, terms)
    return synced_chars, synced_terms


def _import_any_dict(proj, src_path, mode="merge"):
    raw = open(src_path, "rb").read()
    data = None
    for dec in (lambda b: b, lambda b: zlib.decompress(zlib.decompress(b)), zlib.decompress):
        try:
            obj = json.loads(dec(raw).decode("utf-8-sig"))
            if isinstance(obj, dict):
                data = obj
                break
        except Exception:
            continue
    if data is None:
        raise ValueError("无法识别的词库格式（支持普通 JSON 与 zlib 压缩词库）")

    synced_chars, synced_terms = _sync_names_from_dict(proj, data)
    cache = proj.load_cache()
    imported = skipped = 0

    if mode != "names_only":
        dc, ui = load_json(proj.contexts_path, {"scenes": []}), load_json(proj.ui_path, {"items": []})
        srcs = set(unique_source_texts(dc, ui))
        overwrite = (mode == "polish_base")
        for k, v in data.items():
            if not isinstance(v, str) or k.startswith("MTool_Meta_DO_NOT_REMOVE"):
                continue
            target_k = k if (not srcs or k in srcs) else (k.replace("\\n", "\n") if k.replace("\\n", "\n") in srcs else None)
            if not target_k:
                continue
            dst = v.replace("\\n", "\n") if ("\n" in target_k and "\\n" in v) else v
            if validate(target_k, dst):
                skipped += 1
                continue
            if overwrite or target_k not in cache:
                cache[target_k] = dst
                imported += 1
        proj.save_cache(cache)

    if mode == "polish_base":
        pp = os.path.join(proj.dir, "polished_keys.json")
        if os.path.exists(pp):
            os.remove(pp)

    return {
        "mode": mode,
        "imported": imported,
        "skipped": skipped,
        "synced_chars": synced_chars,
        "synced_terms": synced_terms,
        "cache_size": len(cache),
    }

def _auto_find_cover_image(gdir, engine):
    """从游戏目录自动寻找标题图/封面图（优先高清标题图，其次图标/根目录图片）。"""
    if not gdir or not os.path.isdir(gdir):
        return ""
    img_exts = (".png", ".jpg", ".jpeg", ".webp")
    cands = []

    def add(p, prio):
        if p and os.path.isfile(p) and p.lower().endswith(img_exts):
            try:
                sz = os.path.getsize(p)
                if sz >= 1024:
                    cands.append((prio, -sz, p))
            except OSError:
                pass

    if engine == "renpy":
        for rel in (
            os.path.join("game", "gui", "main_menu.png"),
            os.path.join("game", "gui", "main_menu.jpg"),
            os.path.join("game", "gui", "main_menu.webp"),
            os.path.join("game", "gui", "overlay", "main_menu.png"),
            os.path.join("game", "gui", "window_icon.png"),
        ):
            add(os.path.join(gdir, rel), 1)
        img_dir = os.path.join(gdir, "game", "images")
        if os.path.isdir(img_dir):
            for fn in os.listdir(img_dir):
                low = fn.lower()
                if any(k in low for k in ("title", "cover", "menu", "logo", "banner")):
                    add(os.path.join(img_dir, fn), 2)
    elif engine == "rpgmaker":
        for tdir in (os.path.join(gdir, "www", "img", "titles1"), os.path.join(gdir, "img", "titles1")):
            if os.path.isdir(tdir):
                for fn in sorted(os.listdir(tdir)):
                    add(os.path.join(tdir, fn), 1)
        for rel in (os.path.join("www", "icon", "icon.png"), os.path.join("icon", "icon.png")):
            add(os.path.join(gdir, rel), 3)

    # 通用根目录/常见封面名兜底
    for fn in os.listdir(gdir):
        low = fn.lower()
        if any(k in low for k in ("cover", "title", "banner", "header", "capsule", "poster", "icon")):
            add(os.path.join(gdir, fn), 2 if "icon" not in low else 4)
    if not cands:
        return ""
    cands.sort()
    return cands[0][2]


def _ensure_auto_cover(proj, gdir):
    """若项目尚无封面，静默从游戏目录自动抓取并保存，失败不报错。"""
    try:
        if proj.cover_path():
            return
        found = _auto_find_cover_image(gdir, proj.meta.get("engine", ""))
        if not found:
            return
        ext = os.path.splitext(found)[1].lower() or ".png"
        fname = f"cover{ext}"
        shutil.copy2(found, os.path.join(proj.dir, fname))
        proj.save_meta(cover=fname)
    except Exception:
        pass

def _estimate_translation(proj, st):
    dc, ui = load_json(proj.contexts_path, {"scenes": []}), load_json(proj.ui_path, {"items": []})
    srcs = unique_source_texts(dc, ui)
    cache = proj.load_cache()
    missing = [s for s in srcs if s not in cache]
    chars = sum(len(s) for s in missing)
    # 粗略估算：英文约 4 字符 ≈ 1 token，加上上下文窗口与 system prompt 约 1.85x；输出中文约 1.05x
    base_tok = max(0, int(chars / 3.8))
    in_tok = int(base_tok * 1.85) + (len(missing) * 14)
    out_tok = int(base_tok * 1.1) + (len(missing) * 6)
    bs = max(1, int(st.get("batch_size") or 30))
    batches = (len(missing) + bs - 1) // bs if missing else 0

    eng = st.get("engine", "llm")
    proto = (st.get("protocol") or "openai").lower()
    model = (st.get("model") or "").lower()
    # 每百万 Token 参考单价（人民币 CNY，输入 / 输出）
    if eng == "google" or proto == "ollama":
        cny_in, cny_out, label = 0.0, 0.0, ("免费 Google" if eng == "google" else "本地 Ollama 免费")
    elif "deepseek" in model:
        cny_in, cny_out, label = 2.0, 8.0, "DeepSeek 参考价"
    elif "4o-mini" in model or "mini" in model:
        cny_in, cny_out, label = 1.1, 4.4, "GPT-4o-mini 参考价"
    elif "gemini" in model and "flash" in model:
        cny_in, cny_out, label = 0.75, 3.0, "Gemini Flash 参考价"
    elif "claude" in model and "sonnet" in model:
        cny_in, cny_out, label = 22.0, 110.0, "Claude Sonnet 参考价"
    elif "gpt-4o" in model:
        cny_in, cny_out, label = 18.0, 72.0, "GPT-4o 参考价"
    else:
        cny_in, cny_out, label = 2.0, 8.0, "通用模型参考价"

    cost_cny = round((in_tok / 1_000_000) * cny_in + (out_tok / 1_000_000) * cny_out, 3)
    return {
        "missing_lines": len(missing),
        "total_chars": chars,
        "est_input_tokens": in_tok,
        "est_output_tokens": out_tok,
        "est_total_tokens": in_tok + out_tok,
        "est_batches": batches,
        "est_cost_cny": cost_cny,
        "price_label": label,
        "model": st.get("model", ""),
        "engine": eng,
        "protocol": proto,
    }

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
        if path == "/api/xunity/translate":
            params = urllib.parse.parse_qs(qs)
            text = (params.get("text") or [""])[0]
            pid = (params.get("project_id") or [""])[0].strip()
            src_lang = (params.get("from") or ["auto"])[0].strip().lower()
            if not text:
                body = b""
            else:
                if not pid:
                    st = _load_settings()
                    pid = st.get("last_project_id") or "_xunity_default"
                try:
                    proj = Project(pid)
                except ValueError as e:
                    return self._send_json(400, {"error": str(e)})
                cfg = _load_settings()
                res = translate_runtime_texts(proj, [text], cfg, source="xunity", source_lang=src_lang)
                translated = (res.get("translations") or {}).get(text) or text
                body = translated.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/runtime/updates":
            params = urllib.parse.parse_qs(qs)
            pid = (params.get("project_id") or [""])[0].strip()
            try:
                since = float((params.get("since") or ["0"])[0] or 0)
            except ValueError:
                since = 0.0
            with LIVE_LOCK:
                all_u = LIVE_OVERRIDES.get(pid) or []
                ups = [x for x in all_u if x["ts"] > since]
                latest_ts = max((x["ts"] for x in ups), default=since)
            return self._send_json(200, {"ok": True, "updates": ups, "latest_ts": latest_ts})
        if path == "/api/runtime/dict":
            params = urllib.parse.parse_qs(qs)
            pid = (params.get("project_id") or [""])[0].strip()
            if not pid:
                return self._send_json(400, {"error": "missing project_id"})
            try:
                proj = Project(pid)
            except ValueError as e:
                return self._send_json(400, {"error": str(e)})
            merged = {s: d for s, d in proj.load_cache().items() if not validate(s, d)}
            for ch in load_json(proj.glossary_path, []):
                nm, zh = ch.get("name", ""), (ch.get("zh") or "").strip()
                if nm and zh and nm not in merged:
                    merged[nm] = zh
            return self._send_json(200, {"ok": True, "count": len(merged), "dict": merged})
        if path == "/api/settings":
            return self._send_json(200, {"settings": _public_settings(_load_settings())})
        if path == "/api/llm/presets":
            return self._send_json(200, {"presets": PROVIDER_PRESETS})
        if path == "/api/update/info":
            import sys
            return self._send_json(200, {"version": APP_VERSION, "is_frozen": bool(getattr(sys, "frozen", False))})
        if path == "/api/saves":
            params = urllib.parse.parse_qs(qs)
            pid = (params.get("project_id") or [""])[0].strip()
            st = _load_settings()
            vdir = get_vault_dir(st.get("save_backup_dir"))
            return self._send_json(200, {"vault_dir": vdir, "backups": list_backups(vdir, project_id=pid)})
        if path.startswith("/api/tasks/"):
            tid = path.split("/")[-1]
            with TASKS_LOCK:
                t = TASKS.get(tid)
                view = {k: v for k, v in t.items() if k != "_stop"} if t else None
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
            if sub == "images":
                return self._send_json(200, load_images_manifest(proj))
            if sub == "image-file":
                params = urllib.parse.parse_qs(qs)
                iid = (params.get("id") or [""])[0].strip()
                kind = (params.get("kind") or ["orig"])[0].strip()
                man = load_images_manifest(proj)
                it = next((x for x in man.get("items", []) if x.get("id") == iid), None)
                if not it:
                    return self._send_json(404, {"error": "image not found"})
                if kind == "preview":
                    pp = os.path.join(_previews_dir(proj), f"{iid}.png")
                    if os.path.isfile(pp):
                        return self._send_file(pp, "image/png")
                    return self._send_json(404, {"error": "preview not generated"})
                raw = read_original_image_bytes(proj, proj.meta.get("game_dir", ""), it)
                if not raw:
                    return self._send_json(404, {"error": "original image unreadable"})
                ct = mimetypes.guess_type(it["rel_path"])[0] or "image/png"
                self.send_response(200)
                self.send_header("Content-Type", ct)
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                self.wfile.write(raw)
                return
        self._send_json(404, {"error": "not found"})

    def do_POST(self):
        path = self.path.partition("?")[0]
        if not self._check_auth(path, is_post=True):
            return
        try:
            body = self._read_json()
            if self.path == "/api/ocr/screen":
                raw = capture_screen_region()
                if not raw:
                    return self._send_json(200, {"ok": True, "cancelled": True})
                pid = (body.get("project_id") or "").strip()
                proj = Project(pid) if pid else None
                cfg = _load_settings()
                res = ocr_and_translate_image(
                    raw, cfg, proj=proj,
                    engine=body.get("engine") or "auto",
                    redraw_mode=body.get("redraw_mode") or "erase",
                )
                return self._send_json(200, res)
            if self.path == "/api/ocr/image":
                import base64
                b64 = (body.get("image_b64") or "").strip()
                if "," in b64:
                    b64 = b64.split(",", 1)[1]
                if not b64:
                    return self._send_json(400, {"error": "缺少图片数据"})
                raw = base64.b64decode(b64)
                pid = (body.get("project_id") or "").strip()
                proj = Project(pid) if pid else None
                cfg = _load_settings()
                res = ocr_and_translate_image(
                    raw, cfg, proj=proj,
                    engine=body.get("engine") or "auto",
                    redraw_mode=body.get("redraw_mode") or "erase",
                )
                return self._send_json(200, res)
            if self.path == "/api/runtime/trace":
                pid = (body.get("project_id") or "").strip()
                items = body.get("items") or []
                if pid and isinstance(items, list):
                    now = time.time()
                    with LIVE_LOCK:
                        lst = LIVE_RECENT.setdefault(pid, [])
                        for it in items:
                            if isinstance(it, dict) and isinstance(it.get("src"), str) and it["src"].strip():
                                s = it["src"]
                                lst[:] = [x for x in lst if x["src"] != s]
                                lst.append({"src": s, "dst": str(it.get("dst") or ""), "ts": now})
                        if len(lst) > 60:
                            del lst[:-60]
                return self._send_json(200, {"ok": True})
            if self.path == "/api/runtime/translate":
                pid = (body.get("project_id") or "").strip()
                texts = body.get("texts")
                if texts is None and isinstance(body.get("text"), str):
                    texts = [body["text"]]
                if not pid or not isinstance(texts, list):
                    return self._send_json(400, {"error": "missing project_id or texts"})
                proj = Project(pid)
                cfg = _load_settings()
                res = translate_runtime_texts(proj, texts, cfg)
                return self._send_json(200, {"ok": True, **res})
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
            if self.path == "/api/saves/backup":
                pid = (body.get("project_id") or "").strip()
                if not pid:
                    return self._send_json(400, {"error": "请先选择要备份的游戏"})
                st = _load_settings()
                meta = create_backup(
                    Project(pid),
                    st.get("save_backup_dir"),
                    save_dir=body.get("save_dir", ""),
                    note=body.get("note", ""),
                    game_version=body.get("game_version", ""),
                )
                return self._send_json(200, {"backup": meta})
            if self.path == "/api/saves/restore":
                snap_id = (body.get("snap_id") or "").strip()
                tpid = (body.get("target_project_id") or "").strip()
                if not snap_id or not tpid:
                    return self._send_json(400, {"error": "缺少快照 ID 或目标游戏"})
                st = _load_settings()
                res = restore_backup(
                    st.get("save_backup_dir"),
                    snap_id,
                    Project(tpid),
                    target_dir=body.get("target_dir", ""),
                    safety_backup=bool(body.get("safety_backup", True)),
                )
                return self._send_json(200, {"result": res})
            if self.path == "/api/saves/delete":
                snap_id = (body.get("snap_id") or "").strip()
                st = _load_settings()
                return self._send_json(200, {"result": delete_backup(st.get("save_backup_dir"), snap_id)})
            if self.path == "/api/saves/open-vault":
                st = _load_settings()
                vdir = get_vault_dir(st.get("save_backup_dir"))
                if os.path.isdir(vdir):
                    os.startfile(vdir)
                return self._send_json(200, {"result": {"opened": vdir}})
            if self.path == "/api/saves/cloud/test":
                st = _load_settings()
                cfg = {**st, **{k: v for k, v in body.items() if v is not None and not (k == "webdav_pass" and _is_masked(v))}}
                res = make_cloud_backend(cfg).test()
                return self._send_json(200, res)
            if self.path == "/api/saves/cloud/sync":
                st = _load_settings()
                cfg = {**st, **{k: v for k, v in body.items() if v is not None and not (k == "webdav_pass" and _is_masked(v))}}
                res = sync_cloud(cfg.get("save_backup_dir"), cfg, direction=body.get("direction") or "both",
                                 project_id=(body.get("project_id") or "").strip())
                return self._send_json(200, {"result": res})
            if self.path == "/api/saves/cloud/list":
                st = _load_settings()
                cfg = {**st, **{k: v for k, v in body.items() if v is not None and not (k == "webdav_pass" and _is_masked(v))}}
                return self._send_json(200, {"files": make_cloud_backend(cfg).list_files()})
            if self.path == "/api/saves/cloud/delete":
                st = _load_settings()
                fn = (body.get("filename") or "").strip()
                if not fn:
                    return self._send_json(400, {"error": "缺少云端文件名"})
                make_cloud_backend(st).delete(fn)
                return self._send_json(200, {"result": {"deleted": fn}})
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
                    return self._send_json(400, {"error": "未识别出支持的游戏引擎（当前支持：Ren'Py / RPG Maker MV-MZ / Unity）"})
                reloc_id = (body.get("relocate_project_id") or "").strip()
                if reloc_id:
                    proj = relocate_project(Project(reloc_id), gdir, new_engine=ad.name, exe_path=exe_path)
                    _ensure_auto_cover(proj, gdir)
                    _save_settings({"last_project_id": proj.id})
                    return self._send_json(200, {"project": proj.stats(), "relocated": True})
                if not body.get("force_new") and not find_project_by_dir(gdir):
                    fp = compute_game_fingerprint(gdir, ad.name)
                    matched = find_project_by_fingerprint(fp, exclude_dir=gdir) if fp else None
                    if matched:
                        return self._send_json(200, {
                            "need_confirm": True,
                            "fingerprint": fp,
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
            if len(parts) == 4 and parts[0] == "api" and parts[1] == "tasks" and parts[3] == "stop":
                with TASKS_LOCK:
                    t = TASKS.get(parts[2])
                    if t:
                        t["_stop"].set()
                return self._send_json(200, {"ok": bool(t)})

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
                if action == "images-scan":
                    scope = (body.get("scope") or "ui").strip()
                    max_imgs = min(500, max(20, int(body.get("max_images") or 220)))
                    tid = start_bg_task(lambda cb, _s: scan_game_images(proj, gdir, scope=scope, max_images=max_imgs, progress_cb=cb))
                    return self._send_json(200, {"task_id": tid})
                if action == "images-translate":
                    st = _load_settings()
                    ids = body.get("ids") if isinstance(body.get("ids"), list) else None
                    tid = start_bg_task(lambda cb, _s: translate_and_render_images(proj, gdir, st, img_ids=ids, progress_cb=cb))
                    return self._send_json(200, {"task_id": tid})
                if action == "image-update":
                    iid = (body.get("id") or "").strip()
                    it = update_single_image(
                        proj, gdir, iid,
                        lines=body.get("lines"),
                        mode=body.get("mode"),
                        font_scale=body.get("font_scale"),
                    )
                    return self._send_json(200, {"item": it})
                if action == "image-toggle":
                    applied = bool(body.get("applied"))
                    if body.get("all"):
                        man = load_images_manifest(proj)
                        changed, skipped = 0, 0
                        for x in man.get("items", []):
                            if applied and not x.get("has_preview"):
                                skipped += 1
                                continue
                            if bool(x.get("applied")) != applied:
                                set_image_applied(proj, gdir, x["id"], applied)
                                changed += 1
                        return self._send_json(200, {"changed": changed, "skipped": skipped, "manifest": load_images_manifest(proj)})
                    iid = (body.get("id") or "").strip()
                    it = set_image_applied(proj, gdir, iid, applied)
                    return self._send_json(200, {"item": it})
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
                    auto_mount = body.get("auto_mount", st.get("auto_mount_on_launch", True))
                    mounted_now = False
                    if auto_mount and not proj.meta.get("hook_installed") and proj.load_cache():
                        kw = {"capture_missed": bool(body.get("capture_missed", st.get("capture_missed", True)))}
                        if ad.name == "renpy":
                            kw["auto_font"] = bool(body.get("auto_font", st.get("auto_font", True)))
                        ad.install_hook(proj, gdir, **kw)
                        mounted_now = True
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
                    subprocess.Popen([exe], cwd=os.path.dirname(exe))
                    now = int(time.time())
                    upd = {"last_launched_at": now}
                    if not proj.meta.get("first_launched_at"):
                        upd["first_launched_at"] = now
                    proj.save_meta(**upd)
                    _save_settings({"last_project_id": proj.id})
                    return self._send_json(200, {"result": {"launched": exe, "auto_mounted": mounted_now, "auto_backup": auto_backed}, "project": proj.stats()})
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
