"""零依赖本地 HTTP API 服务（供桌面端/浏览器/移动端 WebView 统一调用）。"""
import http.server
import json
import os
import threading
import urllib.parse
import uuid

from adapters import detect_adapter, get_adapter
from core.common import ROOT_DIR, load_dotenv, load_json, save_json, validate
from core.profiler import build_profiles
from core.project import Project, list_projects, open_or_create_project
from core.qa import run_qa
from core.translator import translate_project
TASKS = {}

WEB_DIR = os.path.join(ROOT_DIR, "web")
TASKS_LOCK = threading.Lock()


def start_bg_task(fn):
    tid = uuid.uuid4().hex[:10]
    with TASKS_LOCK:
        TASKS[tid] = {"id": tid, "status": "running", "progress": {}, "result": None, "error": None}

    def _run():
        def _cb(ev):
            with TASKS_LOCK:
                TASKS[tid]["progress"] = ev
        try:
            res = fn(_cb)
            with TASKS_LOCK:
                TASKS[tid].update({"status": "done", "result": res})
        except Exception as e:
            with TASKS_LOCK:
                TASKS[tid].update({"status": "error", "error": str(e)})

    threading.Thread(target=_run, daemon=True).start()
    return tid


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
            return self._send_json(200, t) if t else self._send_json(404, {"error": "task not found"})
        parts = [p for p in path.split("/") if p]
        if len(parts) == 4 and parts[0] == "api" and parts[1] == "projects":
            proj, sub = Project(parts[2]), parts[3]
            if sub == "glossary":
                return self._send_json(200, {"glossary": load_json(proj.glossary_path, [])})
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
            if self.path == "/api/projects/open":
                gdir = (body.get("game_dir") or "").strip()
                if not gdir or not os.path.isdir(gdir):
                    return self._send_json(400, {"error": f"目录不存在：{gdir}"})
                ad = detect_adapter(gdir)
                if not ad:
                    return self._send_json(400, {"error": "未识别出支持的游戏引擎（当前支持：Ren'Py / RPG Maker MV-MZ）"})
                proj = open_or_create_project(gdir, ad.name)
                return self._send_json(200, {"project": proj.stats()})
            parts = [p for p in self.path.split("/") if p]
            if len(parts) == 4 and parts[0] == "api" and parts[1] == "projects":
                proj = Project(parts[2])
                action = parts[3]
                ad = get_adapter(proj.meta.get("engine", "renpy"))
                gdir = proj.meta.get("game_dir", "")
                if action == "extract":
                    res = ad.extract(proj, gdir)
                    return self._send_json(200, {"result": res, "project": proj.stats()})
                if action == "mount":
                    res = ad.install_hook(proj, gdir, capture_missed=body.get("capture_missed", True))
                    return self._send_json(200, {"result": res, "project": proj.stats()})
                if action == "unmount":
                    res = ad.uninstall_hook(proj, gdir)
                    return self._send_json(200, {"result": res, "project": proj.stats()})
                if action == "qa":
                    rep = run_qa(proj)
                    return self._send_json(200, {"counts": rep["counts"], "total_checked": rep["total_checked"]})
                if action == "export-mtool":
                    res = ad.export_mtool(proj, template_path=body.get("template_path") or None)
                    return self._send_json(200, {"result": res})
                if action == "glossary":
                    save_json(proj.glossary_path, body.get("glossary") or [])
                    return self._send_json(200, {"result": {"saved": len(body.get("glossary") or [])}})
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
                        return self._send_json(200, {"result": {"imported": 0, "note": "未发现运行期漏句文件 nexttrans_missed.json"}})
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
                    cfg = {
                        "api_base": body.get("api_base") or os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"),
                        "api_key": body.get("api_key") or os.getenv("OPENAI_API_KEY", ""),
                        "model": body.get("model") or os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                        "batch_size": int(body.get("batch_size") or 30),
                        "window": int(body.get("window") or 50),
                        "workers": int(body.get("workers") or 4),
                        "google_fallback": bool(body.get("google_fallback", True)),
                    }
                    if not cfg["api_key"]:
                        return self._send_json(400, {"error": "请填写 API Key 或在 .env 中配置 OPENAI_API_KEY"})
                    if action == "profiles":
                        tid = start_bg_task(lambda cb: build_profiles(proj, cfg, force=bool(body.get("force")), progress_cb=cb))
                    else:
                        if action == "retranslate":
                            src_kind = body.get("source", "qa")
                            cfg["retranslate"] = proj.google_path if src_kind == "google" else proj.qa_path
                            cfg["category"] = body.get("category", "")
                        tid = start_bg_task(lambda cb: translate_project(proj, cfg, progress_cb=cb))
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
