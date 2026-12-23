"""系统、任务、更新与文件对话框路由模块（从 server/app.py 解耦）。"""
import json
import logging
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse

from core.common import APP_VERSION
from core.process_manager import GAME_PROCESSES
from core.runtime.diagnostics import (
    compute_storage_stats,
    export_sanitized_diagnostic_bundle,
    get_logs_dir,
    preview_backup_retention_cleanup,
    run_recovery_drill,
)
from core.updater import (
    check_update,
    download_update,
    format_github_http_error,
    schedule_frozen_replace,
    schedule_nsis_upgrade,
)
from server.project_helpers import pick_dialog as _pick_dialog
from server.tasks import TERMINAL_STATUSES, TaskConflictError, cancel_task, get_task, list_tasks, start_bg_task


def _stream_task_sse(handler, tid: str):
    """通过 Server-Sent Events 持续推送指定后台任务进度，直到结束或客户端断开。"""
    view = get_task(tid)
    if not view:
        handler._send_json(404, {"error": "task not found"})
        return
    handler.send_response(200)
    handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
    handler.send_header("Cache-Control", "no-cache")
    handler.send_header("Connection", "close")
    handler._send_cors_headers()
    handler.end_headers()
    handler.close_connection = True

    last_payload = None
    try:
        while True:
            cur = get_task(tid)
            if not cur:
                break
            payload = json.dumps(cur, ensure_ascii=False)
            if payload != last_payload:
                handler.wfile.write(f"data: {payload}\n\n".encode("utf-8"))
                handler.wfile.flush()
                last_payload = payload
            if cur.get("status") in TERMINAL_STATUSES:
                break
            time.sleep(0.35)
    except (BrokenPipeError, ConnectionResetError, OSError):
        pass


def handle_system_get(handler, path, qs, *, on_ping_fn, load_settings_fn) -> bool:
    if path == "/api/ping":
        on_ping_fn()
        handler._send_json(200, {"ok": True, "version": APP_VERSION})
        return True

    if path == "/api/update/info":
        handler._send_json(200, {"version": APP_VERSION, "is_frozen": bool(getattr(sys, "frozen", False))})
        return True

    if path == "/api/games/running":
        handler._send_json(200, {
            "running": GAME_PROCESSES.list_running(),
            "recent_failures": GAME_PROCESSES.list_recent_failures(),
        })
        return True

    if path == "/api/diagnostics/storage":
        handler._send_json(200, compute_storage_stats(vault_dir=load_settings_fn().get("save_backup_dir")))
        return True

    if path == "/api/diagnostics/retention-preview":
        params = urllib.parse.parse_qs(qs)
        keep_n = int((params.get("keep_per_project") or ["5"])[0])
        max_days = int((params.get("max_age_days") or ["0"])[0])
        handler._send_json(200, preview_backup_retention_cleanup(load_settings_fn().get("save_backup_dir"), keep_per_project=keep_n, max_age_days=max_days))
        return True

    if path == "/api/tasks":
        params = urllib.parse.parse_qs(qs)
        pid = (params.get("project_id") or [""])[0].strip()
        lim = min(200, max(1, int((params.get("limit") or ["50"])[0])))
        handler._send_json(200, {"tasks": list_tasks(project_id=pid, limit=lim)})
        return True

    if path.startswith("/api/tasks/"):
        parts = [p for p in path.split("/") if p]
        if len(parts) == 4 and urllib.parse.unquote(parts[3]) == "stream":
            _stream_task_sse(handler, urllib.parse.unquote(parts[2]))
            return True
        if len(parts) == 3:
            view = get_task(urllib.parse.unquote(parts[2]))
            if view:
                handler._send_json(200, view)
            else:
                handler._send_json(404, {"error": "task not found"})
            return True

    return False


def handle_system_post(handler, path, body, *, load_settings_fn) -> bool:
    if path == "/api/update/check":
        st = load_settings_fn()
        cfg = {**st, **{k: v for k, v in body.items() if v is not None}}
        local_v = str(cfg.get("current_version") or "").strip().lstrip("vV")
        try:
            handler._send_json(200, check_update(cfg))
        except Exception as exc:
            logging.getLogger("kotodeck").warning("Update check failed: %s", exc)
            if isinstance(exc, urllib.error.HTTPError):
                msg = format_github_http_error(exc)
            elif isinstance(exc, (urllib.error.URLError, ConnectionError)):
                msg = "检查更新失败：无法连接更新服务器，请检查网络连接或代理设置"
            elif isinstance(exc, TimeoutError):
                msg = "检查更新失败：请求超时，请检查网络连接后重试"
            else:
                raw = str(exc).strip()
                msg = raw if (raw and any("\u4e00" <= ch <= "\u9fff" for ch in raw) and "Traceback" not in raw) else "检查更新失败，请稍后重试（详情见日志）"
            handler._send_json(200, {
                "current_version": local_v,
                "latest_version": local_v,
                "has_update": False,
                "error": msg,
            })
        return True

    if path == "/api/update/apply":
        dl = (body.get("download_url") or "").strip()
        if not dl:
            handler._send_json(400, {"error": "缺少更新包下载地址"})
            return True

        def _run_upd(cb, stop_ev):
            pkg = download_update(
                dl,
                progress_cb=cb,
                stop_event=stop_ev,
                expected_sha256=(body.get("sha256") or "").strip(),
            )
            if pkg.get("kind") == "nsis_installer":
                if getattr(sys, "frozen", False):
                    return schedule_nsis_upgrade(pkg["installer_path"], pkg["tmp_root"])
                return {
                    "applying": False,
                    "mode": "installer_downloaded",
                    "installer_path": pkg["installer_path"],
                }
            if getattr(sys, "frozen", False):
                res = schedule_frozen_replace(pkg["src_dir"], pkg["tmp_root"])
                return {**res, "mode": "frozen_auto_restart"}
            return {"applying": False, "mode": "source_downloaded", "src_dir": pkg["src_dir"]}

        try:
            tid = start_bg_task(
                _run_upd,
                task_type="update",
                project_id="_system",
                title="下载并安装应用更新",
                exclusive=True,
            )
        except TaskConflictError as e:
            handler._send_json(409, {"error": str(e)})
            return True
        handler._send_json(200, {"task_id": tid})
        return True

    browse_map = {
        "/api/browse-folder": "folder",
        "/api/browse-exe": "exe",
        "/api/browse-image": "image",
        "/api/browse-file": "file",
    }
    if path in browse_map:
        handler._send_json(200, {"path": _pick_dialog(browse_map[path])})
        return True

    if path == "/api/diagnostics/export":
        st = load_settings_fn()
        res = export_sanitized_diagnostic_bundle(
            out_zip_path=(body.get("out_path") or "").strip() or None,
            vault_dir=st.get("save_backup_dir") or None, settings_data=st,
        )
        handler._send_json(200, res)
        return True

    if path == "/api/diagnostics/open-logs":
        logs_dir = get_logs_dir()
        req_file = str(body.get("log_path") or "").strip()
        target = logs_dir
        selected_file = ""
        if req_file and os.path.isfile(req_file):
            abs_file = os.path.abspath(req_file)
            try:
                if os.path.commonpath([os.path.normcase(logs_dir), os.path.normcase(abs_file)]) == os.path.normcase(logs_dir):
                    selected_file = abs_file
            except ValueError:
                pass
        if os.name == "nt":
            try:
                if selected_file:
                    subprocess.Popen(["explorer", f"/select,{selected_file}"])
                    target = selected_file
                elif os.path.isdir(logs_dir):
                    os.startfile(logs_dir)
            except OSError:
                pass
        handler._send_json(200, {"ok": True, "opened": target, "logs_dir": logs_dir})
        return True

    if path == "/api/diagnostics/recovery-drill":
        handler._send_json(200, run_recovery_drill())
        return True

    parts = [p for p in path.split("/") if p]
    if len(parts) == 4 and parts[0] == "api" and parts[1] == "tasks" and urllib.parse.unquote(parts[3]) in ("stop", "cancel"):
        ok = cancel_task(urllib.parse.unquote(parts[2]))
        handler._send_json(200, {"ok": ok})
        return True

    return False
