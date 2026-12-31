"""HTTP 路由懒加载注册表、异常友好化与 GET/POST 分发链（从 server/app.py 解耦）。"""
from contextlib import nullcontext
import threading
import urllib.error
import urllib.parse

from core.library.project_lifecycle import project_write_activity
from server.routes_trash import handle_trash_batch_post, handle_trash_get, handle_trash_post

_ROUTES_LOCK = threading.Lock()
_ROUTES_CACHE = None
_IMPORT_LOCK = threading.Lock()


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
        from server.routes_runtime_records import handle_project_runtime_records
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
            "handle_project_runtime_records": handle_project_runtime_records,
            "handle_saves_get": handle_saves_get,
            "handle_saves_post": handle_saves_post,
            "handle_system_get": handle_system_get,
            "handle_system_post": handle_system_post,
            "handle_project_translate_get": handle_project_translate_get,
            "handle_project_translate_post": handle_project_translate_post,
        }
        return _ROUTES_CACHE


def dispatch_get(
    handler,
    path: str,
    qs: str,
    *,
    on_ping_fn,
    load_settings_fn,
    live_lock,
    live_recent,
    live_overrides,
) -> bool:
    rt = _import_routes()
    if handle_trash_get(handler, path, qs):
        return True
    if rt["handle_projects_get"](handler, path, qs):
        return True
    if rt["handle_library_get"](handler, path, qs):
        return True
    if rt["handle_queue_get"](handler, path, qs):
        return True
    if rt["handle_system_get"](handler, path, qs, on_ping_fn=on_ping_fn, load_settings_fn=load_settings_fn):
        return True
    if rt["handle_runtime_get"](handler, path, qs, load_settings_fn=load_settings_fn, live_lock=live_lock, live_overrides=live_overrides):
        return True
    if rt["handle_llm_get"](handler, path, qs, load_settings_fn=load_settings_fn):
        return True
    if rt["handle_quality_get"](handler, path, qs):
        return True
    if rt["handle_saves_get"](handler, path, qs, load_settings_fn=load_settings_fn):
        return True

    parts = [p for p in path.split("/") if p]
    if len(parts) == 4 and parts[0] == "api" and parts[1] == "projects":
        pid = urllib.parse.unquote(parts[2])
        try:
            if not rt["project_dir_exists"](pid):
                handler._send_json(404, {"error": f"项目不存在：{pid}"})
                return True
            proj = rt["Project"](pid, must_exist=True)
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
            return True
        sub = urllib.parse.unquote(parts[3])
        if rt["handle_project_meta_get"](handler, proj, sub, qs):
            return True
        if rt["handle_project_name_locks_get"](handler, proj, sub, qs):
            return True
        if rt["handle_project_packs_get"](handler, proj, sub, qs):
            return True
        if rt["handle_project_quality_get"](handler, proj, sub, qs):
            return True
        if rt["handle_project_memory_get"](handler, proj, sub, qs):
            return True
        if rt["handle_project_health_get"](handler, proj, sub, qs, load_settings_fn=load_settings_fn):
            return True
        if rt["handle_project_translate_get"](
            handler, proj, sub, qs,
            load_settings_fn=load_settings_fn,
            live_lock=live_lock,
            live_recent=live_recent,
        ):
            return True
        if rt["handle_project_ocr_get"](handler, proj, sub, qs):
            return True
        if rt["handle_project_live_ocr_get"](handler, proj, sub, qs):
            return True
    return False


def dispatch_post(
    handler,
    path: str,
    body: dict,
    *,
    load_settings_fn,
    save_settings_fn,
    settings_path,
    live_lock,
    live_recent,
    live_overrides,
) -> bool:
    rt = _import_routes()
    if handle_trash_batch_post(handler, path, body, load_settings_fn=load_settings_fn, settings_path=settings_path, live_lock=live_lock,
                               live_recent=live_recent, live_overrides=live_overrides):
        return True
    if rt["handle_ocr_post"](handler, path, body, load_settings_fn=load_settings_fn):
        return True
    if rt["handle_runtime_post"](handler, path, body, load_settings_fn=load_settings_fn, live_lock=live_lock, live_recent=live_recent):
        return True
    if rt["handle_llm_post"](handler, path, body, load_settings_fn=load_settings_fn, save_settings_fn=save_settings_fn):
        return True
    if rt["handle_system_post"](handler, path, body, load_settings_fn=load_settings_fn):
        return True
    if rt["handle_saves_post"](handler, path, body, load_settings_fn=load_settings_fn):
        return True
    # A concurrent import must see the complete preceding batch when matching candidates.
    with _IMPORT_LOCK if path in ('/api/projects/open', '/api/library/batch-open') else nullcontext():
        if rt["handle_projects_collection_post"](handler, path, body, save_settings_fn=save_settings_fn):
            return True
        if rt["handle_library_post"](handler, path, body, load_settings_fn=load_settings_fn, save_settings_fn=save_settings_fn):
            return True
    if rt["handle_queue_post"](handler, path, body, load_settings_fn=load_settings_fn):
        return True

    parts = [p for p in path.split("/") if p]
    if len(parts) == 4 and parts[0] == "api" and parts[1] == "projects":
        pid = urllib.parse.unquote(parts[2])
        action = urllib.parse.unquote(parts[3])
        if handle_trash_post(handler, pid, action, body):
            return True
        if not rt["project_dir_exists"](pid):
            handler._send_json(404, {"error": f"项目不存在：{pid}"})
            return True
        proj = rt["Project"](pid, must_exist=True)
        with project_write_activity(proj):
            return _dispatch_project_post(handler, rt, proj, action, body, load_settings_fn=load_settings_fn,
                                          save_settings_fn=save_settings_fn, live_lock=live_lock,
                                          live_recent=live_recent, live_overrides=live_overrides)
    return False


def _dispatch_project_post(handler, rt, proj, action, body, *, load_settings_fn, save_settings_fn,
                           live_lock, live_recent, live_overrides):
    # 队列可在缺少引擎插件时校对已有原文，先于强制适配器解析分发。
    if action == "quality-queue":
        return rt["handle_project_memory_post"](handler, proj, action, body)
    if rt["handle_project_runtime_records"](handler, proj, action, body, load_settings_fn=load_settings_fn):
        return True
    ad = rt["get_adapter"](proj.meta.get("engine", "renpy"))
    gdir = proj.meta.get("game_dir", "")
    if rt["handle_project_meta_post"](
        handler, proj, ad, gdir, action, body,
        load_settings_fn=load_settings_fn,
        save_settings_fn=save_settings_fn,
    ):
        return True
    if rt["handle_project_ocr_post"](handler, proj, gdir, action, body, load_settings_fn=load_settings_fn):
        return True
    if rt["handle_project_live_ocr_post"](handler, proj, action, body, load_settings_fn=load_settings_fn):
        return True
    if rt["handle_project_name_locks_post"](handler, proj, action, body, load_settings_fn=load_settings_fn):
        return True
    if rt["handle_project_packs_post"](handler, proj, action, body, load_settings_fn=load_settings_fn):
        return True
    if rt["handle_project_quality_post"](handler, proj, action, body, load_settings_fn=load_settings_fn):
        return True
    if rt["handle_project_memory_post"](handler, proj, action, body):
        return True
    if rt["handle_project_health_post"](
        handler, proj, action, body,
        load_settings_fn=load_settings_fn,
        save_settings_fn=save_settings_fn,
    ):
        return True
    if rt["handle_project_translate_post"](
        handler, proj, ad, gdir, action, body,
        load_settings_fn=load_settings_fn,
        live_lock=live_lock,
        live_recent=live_recent,
        live_overrides=live_overrides,
    ):
        return True
    return False
