"""B4 翻译记忆与版本历史 HTTP 路由模块。"""
import urllib.parse

from core.library.dict_batch_replace import batch_replace_translations
from core.library.project_cache import get_cache_lock
from core.library.translation_memory import (
    apply_tm_reuse,
    lookup_tiered_memory,
    preview_project_tm_reuse,
    sync_project_to_tm,
)
from core.library.version_history import (
    diff_entry_versions,
    get_entry_history,
    list_history_batches,
    undo_entry_revision,
    undo_history_batch,
)
from core.project import Project
from core.library.quality_queue import quality_queue
from core.library.tm_preview import DEFAULT_SCOPES, StalePreview


def _queue_integer(value, label):
    message = f"{label}必须为整数"
    if type(value) not in (int, str):
        raise ValueError(message)
    try:
        return int(value)
    except ValueError as exc:
        raise ValueError(message) from exc


def handle_project_memory_get(handler, proj: Project, sub: str, qs: str) -> bool:
    if sub == "tm-lookup":
        params = urllib.parse.parse_qs(qs)
        src = (params.get("src") or [""])[0]
        scene_id = (params.get("scene_id") or [""])[0].strip()
        speaker = (params.get("speaker") or [""])[0].strip()
        series_key = (params.get("series_key") or [""])[0].strip()
        handler._send_json(200, lookup_tiered_memory(
            proj, src, series_key=series_key, scene_id=scene_id, speaker=speaker
        ))
        return True

    if sub == "history-entry":
        params = urllib.parse.parse_qs(qs)
        src = (params.get("src") or [""])[0]
        limit = min(200, max(1, int((params.get("limit") or ["50"])[0])))
        handler._send_json(200, get_entry_history(proj, src, limit=limit))
        return True

    if sub == "history-batches":
        params = urllib.parse.parse_qs(qs)
        limit = min(200, max(1, int((params.get("limit") or ["50"])[0])))
        inc = (params.get("include_undone") or ["1"])[0].strip().lower() in ("1", "true", "yes")
        handler._send_json(200, {"batches": list_history_batches(proj, limit=limit, include_undone=inc)})
        return True

    return False


def handle_project_memory_post(handler, proj: Project, action: str, body: dict) -> bool:
    if action == "quality-queue":
        try:
            change = body.get("change")
            if change is not None and not isinstance(change, dict):
                raise ValueError("队列操作无效")
            result = quality_queue(
                proj, kind=body.get("kind", "all"), state=body.get("state", "pending"),
                query=str(body.get("query") or ""), page=_queue_integer(body.get("page", 1), "页码"),
                size=_queue_integer(body.get("size", 30), "每页条数"), change=change,
            )
            handler._send_json(200, result)
        except StalePreview as exc:
            handler._send_json(409, {"error": str(exc)})
        except (TypeError, ValueError) as exc:
            handler._send_json(400, {"error": str(exc)})
        return True

    if action == "batch-replace":
        try:
            if not all(isinstance(body.get(key), str) for key in ("find", "replace")):
                raise ValueError("请提供查找和替换文本，删除匹配内容时替换文本可为空字符串")
            for key in ("dry_run", "include_locked", "case_sensitive"):
                if key in body and not isinstance(body[key], bool):
                    raise ValueError(f"参数 {key} 必须为布尔值")
            with get_cache_lock(proj.id):
                result = batch_replace_translations(
                    proj, body["find"], body["replace"],
                    dry_run=body.get("dry_run", False),
                    include_locked=body.get("include_locked", False),
                    case_sensitive=body.get("case_sensitive", True),
                )
            response = {"result": result}
            if not result["dry_run"]:
                response["project"] = proj.stats()
            handler._send_json(200, response)
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
        return True

    if action == "tm-sync":
        series_key = str(body.get("series_key") or "").strip()
        handler._send_json(200, {"result": sync_project_to_tm(proj, series_key=series_key)})
        return True

    if action in ("tm-preview", "tm-apply"):
        try:
            raw = body.get("scopes") or list(DEFAULT_SCOPES)
            if not isinstance(raw, list):
                raise ValueError("记忆来源必须是列表")
            scopes = tuple(str(scope).strip().lower() for scope in raw)
            if not set(scopes).issubset(DEFAULT_SCOPES):
                raise ValueError("记忆来源无效")
            options = dict(scopes=scopes, series_key=str(body.get("series_key") or "").strip(),
                           limit=min(500, max(1, int(body.get("limit") or 200))),
                           page=max(1, int(body.get("page") or 1)), query=str(body.get("query") or ""),
                           exact_src=str(body.get("exact_src") or ""))
            if action == "tm-preview":
                handler._send_json(200, {"preview": preview_project_tm_reuse(proj, **options)})
            else:
                items = body.get("items")
                if not isinstance(items, list):
                    raise ValueError("请选择要复用的译文")
                token = body.get("preview_token")
                if not token and any(k in body for k in ("preview_token", "page", "query", "exact_src")):
                    raise StalePreview("请重新扫描可复用记忆")
                result = apply_tm_reuse(proj, items, preview_token=token, **options,
                                        label=str(body.get("label") or "翻译记忆分层复用").strip())
                handler._send_json(200, {"result": result, "project": proj.stats()})
        except StalePreview as exc:
            handler._send_json(409, {"error": str(exc)})
        except (TypeError, ValueError) as exc:
            handler._send_json(400, {"error": str(exc)})
        return True

    if action == "history-diff":
        src = str(body.get("src") or "")
        from_rev = body.get("from_rev_id")
        to_rev = body.get("to_rev_id")
        try:
            res = diff_entry_versions(
                proj,
                src,
                from_rev_id=int(from_rev) if from_rev is not None else None,
                to_rev_id=int(to_rev) if to_rev is not None else None,
            )
            handler._send_json(200, {"diff": res})
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
        return True

    if action == "history-undo-entry":
        src = str(body.get("src") or "")
        to_rev = body.get("to_rev_id")
        try:
            res = undo_entry_revision(
                proj, src, to_rev_id=int(to_rev) if to_rev is not None else None
            )
            handler._send_json(200, {"result": res, "project": proj.stats()})
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
        return True

    if action == "history-undo-batch":
        batch_id = str(body.get("batch_id") or "").strip()
        try:
            res = undo_history_batch(proj, batch_id)
            handler._send_json(200, {"result": res, "project": proj.stats()})
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
        return True

    return False
