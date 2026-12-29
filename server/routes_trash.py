"""Endpoints for projects retained in the recycle bin."""
import urllib.parse

from core.library.project_lifecycle import list_trash, read_project_record, restore_project, trash_project
from core.process_manager import GAME_PROCESSES, has_running_installation
from server.tasks import has_running_project_task


def _is_running(pid, meta):
    return GAME_PROCESSES.is_running(pid) or has_running_installation(meta)


def handle_trash_get(handler, path, qs):
    from core.project import PROJECTS_DIR

    if path == "/api/projects/trash":
        query = (urllib.parse.parse_qs(qs).get("q") or [""])[0]
        handler._send_json(200, {"projects": list_trash(query)})
        return True
    parts = path.split("/")
    if len(parts) == 5 and parts[1:3] == ["api", "projects"] and parts[4] == "trash-cover":
        record = read_project_record(urllib.parse.unquote(parts[3]), PROJECTS_DIR)
        cover = record.cover_path() if record and record.meta.get("trashed_at") else ""
        if cover:
            handler._send_file(cover)
        else:
            handler._send_json(404, {"error": "未找到回收站封面"})
        return True
    return False


def handle_trash_post(handler, pid, action, body):
    from core.project import PROJECTS_DIR, Project, validate_project_id

    if action not in ("delete", "restore"):
        return False
    pid = validate_project_id(pid, projects_dir=PROJECTS_DIR)
    if not read_project_record(pid, PROJECTS_DIR):
        handler._send_json(404, {"error": f"项目不存在：{pid}"})
        return True
    if action == "delete":
        result = trash_project(pid, PROJECTS_DIR, _is_running, has_running_project_task)
        if result is None:
            handler._send_json(404, {"error": f"项目不存在：{pid}"})
            return True
        handler._send_json(200, {"result": result})
    else:
        restore_project(pid, PROJECTS_DIR, confirm_similar=body.get("confirm_similar") is True)
        handler._send_json(200, {"project": Project(pid).stats()})
    return True
