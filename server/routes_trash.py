"""Endpoints for projects retained in the recycle bin."""
import logging
import os
import urllib.parse

from core.library.project_lifecycle import ProjectConflict, list_trash, read_project_record, restore_project, trash_project
from core.library.project_cache import get_cache_lock
from core.library.storage_migration import HigherVersionDataError
from core.process_manager import GAME_PROCESSES, has_running_installation
from server.settings_store import forget_last_project
from server.settings_store import guard_save_backup_dir
from server.tasks import forget_project_tasks, has_running_project_task

_LOG = logging.getLogger(__name__)
_BATCH_RESTORE = "/api/projects/trash/batch-restore"
_PURGE = "/api/projects/trash/permanent-delete"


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
        from core.library.project_purge import checked_path

        revision = body.get("trash_revision")
        with get_cache_lock(pid):
            checked_path(os.path.join(PROJECTS_DIR, pid, "meta.json"))
            try:
                restore_project(pid, PROJECTS_DIR, confirm_similar=body.get("confirm_similar") is True, revision=revision)
            except HigherVersionDataError as exc:
                raise ProjectConflict(str(exc), "trash_unsupported_version") from exc
            project = Project(pid, must_exist=True).stats()
        handler._send_json(200, {"project": project})
    return True


def handle_trash_batch_post(handler, path, body, *, load_settings_fn, settings_path, live_lock, live_recent, live_overrides):
    if path not in (_BATCH_RESTORE, _PURGE):
        return False
    from core.library.project_purge import checked_path, permanently_delete_project, validate_trash_project_id, write_checked_json
    from core.project import PROJECTS_DIR, Project

    items = body.get("items") if isinstance(body, dict) else None
    if not isinstance(items, list) or not 1 <= len(items) <= 100:
        raise ValueError("请选择 1 至 100 个回收站项目")
    deleting = path == _PURGE
    if deleting and body.get("confirm_permanent_delete") is not True:
        raise ValueError("请先确认彻底删除 KotoDeck 项目记录")

    def clear_session_refs(pid):
        forget_last_project(pid, settings_path, check_path=checked_path, write_json=write_checked_json)
        forget_project_tasks(pid)
        with live_lock:
            for records in (live_recent, live_overrides):
                for key in list(records):
                    if os.path.normcase(key) == os.path.normcase(pid):
                        records.pop(key)

    results = []
    seen = set()
    for item in items:
        pid = item.get("project_id") if isinstance(item, dict) else None
        revision = item.get("trash_revision") if isinstance(item, dict) else None
        row = {"project_id": pid if isinstance(pid, str) else ""}
        try:
            if not isinstance(pid, str) or not pid or not isinstance(revision, str) or not revision:
                raise ValueError("回收记录缺少有效项目 ID 或版本，请刷新后重新选择")
            validate_trash_project_id(pid)
            key = os.path.normcase(pid)
            if key in seen:
                raise ProjectConflict("同一请求重复选择了该项目", "trash_duplicate_item")
            seen.add(key)
            if deleting:
                permanently_delete_project(pid, PROJECTS_DIR, revision, is_running=_is_running,
                                           has_running_task=has_running_project_task,
                                           save_backup_dir_scope=lambda: guard_save_backup_dir(load_settings_fn),
                                           clear_session_refs=clear_session_refs)
            else:
                with get_cache_lock(pid):
                    checked_path(os.path.join(PROJECTS_DIR, pid, "meta.json"))
                    restore_project(pid, PROJECTS_DIR, confirm_similar=item.get("confirm_similar") is True, revision=revision)
                    try:
                        row["project"] = Project(pid, must_exist=True).stats()
                    except Exception:
                        _LOG.exception("项目已恢复，但无法读取摘要：%s", pid)
            row["ok"] = True
        except ProjectConflict as exc:
            row.update(exc.data, ok=False, retryable=exc.data["code"] not in (
                "trash_record_changed", "purge_in_progress", "trash_duplicate_item", "trash_unsupported_version",
            ))
        except HigherVersionDataError as exc:
            row.update(ok=False, error=str(exc), code="trash_unsupported_version", retryable=False)
        except ValueError as exc:
            row.update(ok=False, error=str(exc), code="trash_invalid_record", retryable=False)
        except Exception:
            _LOG.exception("回收站项目处理失败：%s", pid)
            row.update(ok=False, error="无法处理项目记录。请检查文件权限和占用情况后重试",
                       code="trash_io_error", retryable=True)
        results.append(row)
    succeeded = sum(row["ok"] for row in results)
    handler._send_json(200, {"results": results, "succeeded": succeeded, "failed": len(results) - succeeded})
    return True
