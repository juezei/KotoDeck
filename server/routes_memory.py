"""B4 翻译记忆与版本历史 HTTP 路由模块。"""
import urllib.parse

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
    if action == "tm-sync":
        series_key = str(body.get("series_key") or "").strip()
        handler._send_json(200, {"result": sync_project_to_tm(proj, series_key=series_key)})
        return True

    if action == "tm-preview":
        raw_scopes = body.get("scopes")
        scopes = tuple(str(x).strip().lower() for x in raw_scopes) if isinstance(raw_scopes, list) and raw_scopes else ("project", "series", "global")
        series_key = str(body.get("series_key") or "").strip()
        limit = int(body.get("limit") or 200)
        handler._send_json(200, {
            "preview": preview_project_tm_reuse(proj, scopes=scopes, series_key=series_key, limit=limit)
        })
        return True

    if action == "tm-apply":
        items = body.get("items") if isinstance(body.get("items"), list) else []
        respect_locked = bool(body.get("respect_locked", True))
        label = str(body.get("label") or "翻译记忆分层复用").strip()
        res = apply_tm_reuse(proj, items, respect_locked=respect_locked, label=label)
        handler._send_json(200, {"result": res, "project": proj.stats()})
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
