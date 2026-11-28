"""本地 HTTP API 服务（供桌面端/浏览器/移动端 WebView 统一调用）。"""
import http.server
import json
import os
import subprocess
import threading
import urllib.parse
import uuid
import zlib

from adapters import detect_adapter, get_adapter
from core.common import ROOT_DIR, load_dotenv, load_json, save_json, unique_source_texts, validate
from core.profiler import build_profiles
from core.project import Project, list_projects, open_or_create_project
from core.qa import run_qa
from core.translator import translate_project

WEB_DIR = os.path.join(ROOT_DIR, "web")
TASKS = {}
TASKS_LOCK = threading.Lock()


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


def _import_any_dict(proj, src_path):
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
    dc, ui = load_json(proj.contexts_path, {"scenes": []}), load_json(proj.ui_path, {"items": []})
    srcs = set(unique_source_texts(dc, ui))
    cache = proj.load_cache()
    imported = skipped = 0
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
        if target_k not in cache:
            cache[target_k] = dst
            imported += 1
    proj.save_cache(cache)
    return {"imported": imported, "skipped": skipped, "cache_size": len(cache)}


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def _send_json(self, code, data):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n).decode("utf-8")) if n else {}

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        path, _, qs = self.path.partition("?")
        if path in ("/", "/index.html"):
            body = open(os.path.join(WEB_DIR, "index.html"), "rb").read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if path == "/api/projects":
            return self._send_json(200, {"projects": list_projects()})
        if path.startswith("/api/tasks/"):
            tid = path.split("/")[-1]
            with TASKS_LOCK:
                t = TASKS.get(tid)
                view = {k: v for k, v in t.items() if k != "_stop"} if t else None
            return self._send_json(200, view) if view else self._send_json(404, {"error": "task not found"})
        parts = [p for p in path.split("/") if p]
        if len(parts) == 4 and parts[0] == "api" and parts[1] == "projects":
            proj, sub = Project(parts[2]), parts[3]
            if sub == "glossary":
                return self._send_json(200, {"glossary": load_json(proj.glossary_path, [])})
            if sub == "terms":
                return self._send_json(200, {"terms": load_json(proj.terms_path, {})})
            if sub == "qa-issues":
                params = urllib.parse.parse_qs(qs)
                cat = (params.get("category") or [""])[0]
                lim = int((params.get("limit") or ["100"])[0])
                rep = load_json(proj.qa_path, {"counts": {}, "issues": []})
                issues = [x for x in rep.get("issues", []) if not cat or x.get("category") == cat][:lim]
                return self._send_json(200, {"counts": rep.get("counts", {}), "issues": issues})
        self._send_json(404, {"error": "not found"})

    def do_POST(self):
        try:
            body = self._read_json()
            if self.path == "/api/browse-folder":
                return self._send_json(200, {"path": _pick_dialog("folder")})
            if self.path == "/api/browse-file":
                return self._send_json(200, {"path": _pick_dialog("file")})
            if self.path == "/api/projects/open":
                gdir = (body.get("game_dir") or "").strip()
                if not gdir or not os.path.isdir(gdir):
                    return self._send_json(400, {"error": f"目录不存在：{gdir}"})
                ad = detect_adapter(gdir)
                if not ad:
                    return self._send_json(400, {"error": "未识别出支持的游戏引擎（当前支持：Ren'Py / RPG Maker MV-MZ / Unity）"})
                proj = open_or_create_project(gdir, ad.name)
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
                if action == "extract":
                    return self._send_json(200, {"result": ad.extract(proj, gdir), "project": proj.stats()})
                if action == "mount":
                    return self._send_json(200, {"result": ad.install_hook(proj, gdir, capture_missed=body.get("capture_missed", True)), "project": proj.stats()})
                if action == "unmount":
                    return self._send_json(200, {"result": ad.uninstall_hook(proj, gdir), "project": proj.stats()})
                if action == "launch":
                    exe = _find_game_exe(gdir)
                    if not exe:
                        return self._send_json(400, {"error": "未在游戏目录找到可启动的 .exe"})
                    subprocess.Popen([exe], cwd=os.path.dirname(exe))
                    return self._send_json(200, {"result": {"launched": exe}})
                if action == "qa":
                    rep = run_qa(proj)
                    return self._send_json(200, {"counts": rep["counts"], "total_checked": rep["total_checked"]})
                if action == "export-mtool":
                    return self._send_json(200, {"result": ad.export_mtool(proj, template_path=body.get("template_path") or None)})
                if action == "import-dict":
                    sp = (body.get("path") or "").strip()
                    if not sp or not os.path.exists(sp):
                        return self._send_json(400, {"error": f"词库文件不存在：{sp}"})
                    return self._send_json(200, {"result": _import_any_dict(proj, sp), "project": proj.stats()})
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
                if action in ("translate", "retranslate", "profiles"):
                    load_dotenv()
                    eng = body.get("engine") or "llm"
                    cfg = {
                        "engine": eng,
                        "api_base": body.get("api_base") or os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"),
                        "api_key": body.get("api_key") or os.getenv("OPENAI_API_KEY", ""),
                        "model": body.get("model") or os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                        "batch_size": int(body.get("batch_size") or 30),
                        "window": int(body.get("window") or 50),
                        "workers": int(body.get("workers") or 4),
                        "google_fallback": True,
                    }
                    if eng != "google" and not cfg["api_key"]:
                        return self._send_json(400, {"error": "请填写 API Key / .env，或切换为免费 Google 翻译模式"})
                    if action == "profiles":
                        tid = start_bg_task(lambda cb, _s: build_profiles(proj, cfg, force=bool(body.get("force")), progress_cb=cb))
                    else:
                        if action == "retranslate":
                            cfg["retranslate"] = proj.google_path if body.get("source") == "google" else proj.qa_path
                            cfg["category"] = body.get("category", "")
                        tid = start_bg_task(lambda cb, stop_ev: translate_project(proj, cfg, progress_cb=cb, stop_event=stop_ev))
                    return self._send_json(200, {"task_id": tid})
            self._send_json(404, {"error": "unknown endpoint"})
        except Exception as e:
            self._send_json(500, {"error": str(e)})


def run_server(host="127.0.0.1", port=8765):
    load_dotenv()
    srv = http.server.ThreadingHTTPServer((host, port), Handler)
    print(f"NextTrans 服务已启动：http://{host}:{port} （按 Ctrl+C 停止）")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n服务已停止。")
    finally:
        srv.server_close()
