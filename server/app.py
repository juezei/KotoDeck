"""本地纯 HTTP/SSE API 服务（供 Tauri 2 + Vue 3 桌面端及游戏运行期 Hook 统一调用）。"""
import http.server
import json
import logging
import mimetypes
import os
import secrets
import threading
import time
import urllib.error
import urllib.parse

_LOG = logging.getLogger("kotodeck")


def _humanize_server_error(exc: Exception) -> str:
    """将未捕获异常转换为中文可读提示，完整堆栈只写入日志文件。"""
    if isinstance(exc, urllib.error.HTTPError):
        return f"远端服务返回异常（HTTP {exc.code}），请检查网络、仓库配置或稍后重试"
    if isinstance(exc, (urllib.error.URLError, ConnectionError)):
        return "网络连接失败，请检查网络连接或代理设置后重试"
    if isinstance(exc, TimeoutError):
        return "请求超时，请检查网络连接或稍后重试"
    if isinstance(exc, PermissionError):
        return "文件或目录无访问权限，请确认未被其他程序占用或以管理员权限重试"
    if isinstance(exc, FileNotFoundError):
        return "找不到指定的文件或目录，请确认路径是否有效"
    msg = str(exc).strip()
    if msg and any("\u4e00" <= ch <= "\u9fff" for ch in msg) and "Traceback" not in msg:
        return msg[:240]
    return "服务内部处理异常，详细信息已记录到日志，请稍后重试"

from core.common import APP_VERSION, load_dotenv
from server.settings_store import (
    SETTINGS_PATH,
    load_settings as _store_load_settings,
    save_settings as _store_save_settings,
)

_ROUTES_LOCK = threading.Lock()
_ROUTES_CACHE = None


def _import_routes():
    """线程安全地延迟导入并缓存路由与适配器，使 HTTP 端口可先响应握手。"""
    global _ROUTES_CACHE
    if _ROUTES_CACHE is not None:
        return _ROUTES_CACHE
    with _ROUTES_LOCK:
        if _ROUTES_CACHE is not None:
            return _ROUTES_CACHE
        from adapters import get_adapter
        from core.project import Project, project_dir_exists
        from server.routes_health import handle_project_health_get, handle_project_health_post
        from server.routes_library import handle_library_get, handle_library_post
        from server.routes_live_ocr import handle_project_live_ocr_get, handle_project_live_ocr_post
        from server.routes_llm import handle_llm_get, handle_llm_post
        from server.routes_memory import handle_project_memory_get, handle_project_memory_post
        from server.routes_name_locks import handle_project_name_locks_get, handle_project_name_locks_post
        from server.routes_ocr import handle_ocr_post, handle_project_ocr_get, handle_project_ocr_post
        from server.routes_packs import handle_project_packs_get, handle_project_packs_post
        from server.routes_projects import (
            handle_project_meta_get, handle_project_meta_post, handle_projects_collection_post, handle_projects_get,
        )
        from server.routes_quality import handle_project_quality_get, handle_project_quality_post, handle_quality_get
        from server.routes_queue import handle_queue_get, handle_queue_post
        from server.routes_runtime import handle_runtime_get, handle_runtime_post
        from server.routes_saves import handle_saves_get, handle_saves_post
        from server.routes_system import handle_system_get, handle_system_post
        from server.routes_translate import handle_project_translate_get, handle_project_translate_post
        _ROUTES_CACHE = {
            "get_adapter": get_adapter,
            "Project": Project,
            "project_dir_exists": project_dir_exists,
            "handle_project_health_get": handle_project_health_get,
            "handle_project_health_post": handle_project_health_post,
            "handle_library_get": handle_library_get,
            "handle_library_post": handle_library_post,
            "handle_project_live_ocr_get": handle_project_live_ocr_get,
            "handle_project_live_ocr_post": handle_project_live_ocr_post,
            "handle_llm_get": handle_llm_get,
            "handle_llm_post": handle_llm_post,
            "handle_project_memory_get": handle_project_memory_get,
            "handle_project_memory_post": handle_project_memory_post,
            "handle_project_name_locks_get": handle_project_name_locks_get,
            "handle_project_name_locks_post": handle_project_name_locks_post,
            "handle_ocr_post": handle_ocr_post,
            "handle_project_ocr_get": handle_project_ocr_get,
            "handle_project_ocr_post": handle_project_ocr_post,
            "handle_project_packs_get": handle_project_packs_get,
            "handle_project_packs_post": handle_project_packs_post,
            "handle_project_meta_get": handle_project_meta_get,
            "handle_project_meta_post": handle_project_meta_post,
            "handle_projects_collection_post": handle_projects_collection_post,
            "handle_projects_get": handle_projects_get,
            "handle_project_quality_get": handle_project_quality_get,
            "handle_project_quality_post": handle_project_quality_post,
            "handle_quality_get": handle_quality_get,
            "handle_queue_get": handle_queue_get,
            "handle_queue_post": handle_queue_post,
            "handle_runtime_get": handle_runtime_get,
            "handle_runtime_post": handle_runtime_post,
            "handle_saves_get": handle_saves_get,
            "handle_saves_post": handle_saves_post,
            "handle_system_get": handle_system_get,
            "handle_system_post": handle_system_post,
            "handle_project_translate_get": handle_project_translate_get,
            "handle_project_translate_post": handle_project_translate_post,
        }
        return _ROUTES_CACHE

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

# 仅对受信任的本机前端/Tauri 2 WebView 来源主机放行跨域
TRUSTED_ORIGIN_HOSTS = {"localhost", "127.0.0.1", "tauri.localhost"}


class PayloadTooLargeError(Exception):
    pass


def _is_trusted_origin(origin: str) -> bool:
    if not origin:
        return False
    try:
        parsed = urllib.parse.urlparse(origin)
        return parsed.scheme in ("http", "https", "tauri") and parsed.hostname in TRUSTED_ORIGIN_HOSTS
    except Exception:
        return False


def _is_allowed_runtime_origin(origin: str) -> bool:
    """允许游戏本地运行环境（无 Origin / null / file:// / chrome-extension:// / 本机可信来源），拒绝外部 http(s) 网页。"""
    if not origin or origin == "null":
        return True
    if _is_trusted_origin(origin):
        return True
    try:
        parsed = urllib.parse.urlparse(origin)
        return parsed.scheme in ("file", "chrome-extension", "app")
    except Exception:
        return False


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


def _touch_ping():
    global LAST_PING
    LAST_PING = time.time()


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
            sub = urllib.parse.unquote(parts[3])
            if sub == "cover" or (sub == "images" and len(parts) >= 5):
                return True
        return False

    def _send_cors_headers(self):
        origin = (self.headers.get("Origin") or "").strip()
        if self._is_runtime_path():
            if not _is_allowed_runtime_origin(origin):
                return
            if _is_trusted_origin(origin):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
            else:
                self.send_header("Access-Control-Allow-Origin", "*")
            return
        if _is_trusted_origin(origin):
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")

    def _extract_token(self):
        tok = (self.headers.get("X-NT-Token") or "").strip()
        if tok:
            return tok
        _, _, qs = self.path.partition("?")
        if qs:
            params = urllib.parse.parse_qs(qs)
            return (params.get("token") or [""])[0].strip()
        return ""

    def _extract_runtime_token(self, body=None):
        tok = (self.headers.get("X-NT-Runtime-Token") or "").strip()
        if tok:
            return tok
        _, _, qs = self.path.partition("?")
        if qs:
            params = urllib.parse.parse_qs(qs)
            qtok = (params.get("rt_token") or params.get("runtime_token") or [""])[0].strip()
            if qtok:
                return qtok
        if isinstance(body, dict):
            btok = str(body.get("runtime_token") or "").strip()
            if btok:
                return btok
        return ""

    def _has_admin_token(self) -> bool:
        tok = self._extract_token()
        return bool(tok and secrets.compare_digest(tok, API_TOKEN))

    def _check_auth(self, path, is_post=False):
        if not path.startswith("/api/"):
            return True
        if self._is_runtime_path(path):
            origin = (self.headers.get("Origin") or "").strip()
            if origin and not _is_allowed_runtime_origin(origin):
                self._send_json(403, {"error": "forbidden origin"})
                return False
            # 非本机（LAN）必须携带管理端 API_TOKEN 或单游戏 runtime_token（后者在路由层按 project_id 校验）
            if not self._is_loopback_client():
                if not self._has_admin_token() and not self._extract_runtime_token():
                    self._send_json(401, {"error": "unauthorized"})
                    return False
            ip = (self.client_address[0] if self.client_address else "unknown")
            if not _check_runtime_rate_limit(ip):
                self._send_json(429, {"error": "rate limit exceeded"})
                return False
            return True
        if not is_post and self._is_public_get(path):
            return True
        if not self._has_admin_token():
            self._send_json(401, {"error": "unauthorized"})
            return False
        return True

    def _send_json(self, code, data):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self._send_cors_headers()
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return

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
        self._send_cors_headers()
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-NT-Token, X-NT-Runtime-Token")
        self.end_headers()

    def _send_file(self, fpath, ctype=None):
        with open(fpath, "rb") as f:
            body = f.read()
        if not ctype:
            ctype = mimetypes.guess_type(fpath)[0] or "application/octet-stream"
        try:
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            self._send_cors_headers()
            self.end_headers()
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return

    def _send_handshake(self):
        """纯 API 握手端点：仅对本机回环客户端返回 API Token，LAN 访问绝不暴露 Token。"""
        payload = {"service": "KotoDeck API", "version": APP_VERSION, "ok": True}
        if self._is_loopback_client():
            payload["token"] = API_TOKEN
        self._send_json(200, payload)

    def do_GET(self):
        path, _, qs = self.path.partition("?")
        if path in ("/", "/api/auth/handshake"):
            return self._send_handshake()
        if not self._check_auth(path, is_post=False):
            return
        rt = _import_routes()
        if rt["handle_projects_get"](self, path, qs):
            return
        if rt["handle_library_get"](self, path, qs):
            return
        if rt["handle_queue_get"](self, path, qs):
            return
        if rt["handle_system_get"](self, path, qs, on_ping_fn=_touch_ping, load_settings_fn=_load_settings):
            return
        if rt["handle_runtime_get"](self, path, qs, load_settings_fn=_load_settings, live_lock=LIVE_LOCK, live_overrides=LIVE_OVERRIDES):
            return
        if rt["handle_llm_get"](self, path, qs, load_settings_fn=_load_settings):
            return
        if rt["handle_quality_get"](self, path, qs):
            return
        if rt["handle_saves_get"](self, path, qs, load_settings_fn=_load_settings):
            return

        parts = [p for p in path.split("/") if p]
        if len(parts) == 4 and parts[0] == "api" and parts[1] == "projects":
            pid = urllib.parse.unquote(parts[2])
            try:
                if not rt["project_dir_exists"](pid):
                    return self._send_json(404, {"error": f"项目不存在：{pid}"})
                proj = rt["Project"](pid)
            except ValueError as e:
                return self._send_json(400, {"error": str(e)})
            sub = urllib.parse.unquote(parts[3])
            if rt["handle_project_meta_get"](self, proj, sub, qs):
                return
            if rt["handle_project_name_locks_get"](self, proj, sub, qs):
                return
            if rt["handle_project_packs_get"](self, proj, sub, qs):
                return
            if rt["handle_project_quality_get"](self, proj, sub, qs):
                return
            if rt["handle_project_memory_get"](self, proj, sub, qs):
                return
            if rt["handle_project_health_get"](self, proj, sub, qs, load_settings_fn=_load_settings):
                return
            if rt["handle_project_translate_get"](
                self, proj, sub, qs,
                load_settings_fn=_load_settings,
                live_lock=LIVE_LOCK,
                live_recent=LIVE_RECENT,
            ):
                return
            if rt["handle_project_ocr_get"](self, proj, sub, qs):
                return
            if rt["handle_project_live_ocr_get"](self, proj, sub, qs):
                return

        self._send_json(404, {"error": "not found"})

    def do_POST(self):
        path = self.path.partition("?")[0]
        if not self._check_auth(path, is_post=True):
            return
        try:
            body = self._read_json()
            rt = _import_routes()
            if rt["handle_ocr_post"](self, path, body, load_settings_fn=_load_settings):
                return
            if rt["handle_runtime_post"](self, path, body, load_settings_fn=_load_settings, live_lock=LIVE_LOCK, live_recent=LIVE_RECENT):
                return
            if rt["handle_llm_post"](self, path, body, load_settings_fn=_load_settings, save_settings_fn=_save_settings):
                return
            if rt["handle_system_post"](self, path, body, load_settings_fn=_load_settings):
                return
            if rt["handle_saves_post"](self, path, body, load_settings_fn=_load_settings):
                return
            if rt["handle_projects_collection_post"](self, path, body, save_settings_fn=_save_settings):
                return
            if rt["handle_library_post"](self, path, body, load_settings_fn=_load_settings, save_settings_fn=_save_settings):
                return
            if rt["handle_queue_post"](self, path, body, load_settings_fn=_load_settings):
                return

            parts = [p for p in path.split("/") if p]
            if len(parts) == 4 and parts[0] == "api" and parts[1] == "projects":
                pid = urllib.parse.unquote(parts[2])
                if not rt["project_dir_exists"](pid):
                    return self._send_json(404, {"error": f"项目不存在：{pid}"})
                proj, action = rt["Project"](pid), urllib.parse.unquote(parts[3])
                ad = rt["get_adapter"](proj.meta.get("engine", "renpy"))
                gdir = proj.meta.get("game_dir", "")
                if rt["handle_project_meta_post"](
                    self, proj, ad, gdir, action, body,
                    load_settings_fn=_load_settings,
                    save_settings_fn=_save_settings,
                ):
                    return
                if rt["handle_project_ocr_post"](self, proj, gdir, action, body, load_settings_fn=_load_settings):
                    return
                if rt["handle_project_live_ocr_post"](self, proj, action, body, load_settings_fn=_load_settings):
                    return
                if rt["handle_project_name_locks_post"](self, proj, action, body, load_settings_fn=_load_settings):
                    return
                if rt["handle_project_packs_post"](self, proj, action, body):
                    return
                if rt["handle_project_quality_post"](self, proj, action, body, load_settings_fn=_load_settings):
                    return
                if rt["handle_project_memory_post"](self, proj, action, body):
                    return
                if rt["handle_project_health_post"](
                    self, proj, action, body,
                    load_settings_fn=_load_settings,
                    save_settings_fn=_save_settings,
                ):
                    return
                if rt["handle_project_translate_post"](
                    self, proj, ad, gdir, action, body,
                    load_settings_fn=_load_settings,
                    live_lock=LIVE_LOCK,
                    live_recent=LIVE_RECENT,
                    live_overrides=LIVE_OVERRIDES,
                ):
                    return

            self._send_json(404, {"error": "unknown endpoint"})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            return
        except PayloadTooLargeError as e:
            self._send_json(413, {"error": str(e)})
        except ValueError as e:
            self._send_json(400, {"error": str(e)})
        except Exception as e:
            _LOG.exception("Unhandled API error on %s", path)
            self._send_json(500, {"error": _humanize_server_error(e)})


def _warmup_background():
    try:
        from core.runtime.diagnostics import configure_rotating_logging
        configure_rotating_logging()
        _LOG.info("KotoDeck API server ready (version=%s)", APP_VERSION)
    except Exception:
        pass
    _import_routes()


def run_server(host="127.0.0.1", port=8765):
    load_dotenv()
    connect_host = "127.0.0.1" if host in ("0.0.0.0", "", "::") else host
    os.environ["NEXTTRANS_SERVER_URL"] = f"http://{connect_host}:{port}"
    srv = http.server.ThreadingHTTPServer((host, port), Handler)
    threading.Thread(target=_warmup_background, daemon=True).start()
    print(f"KotoDeck API 服务已启动：http://{host}:{port} （按 Ctrl+C 停止）")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n服务已停止。")
    finally:
        srv.server_close()
