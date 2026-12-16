"""专项 E 路由模块：游戏库游玩统计看板（/api/library/analytics）与批量元数据刮削（/api/library/batch-scrape）。"""
import urllib.parse

from core.library.analytics import batch_scrape_projects, compute_library_analytics
from core.project import list_project_objects
from server.tasks import TaskConflictError, start_bg_task


def handle_library_get(handler, path: str, qs: str) -> bool:
    if path == "/api/library/analytics":
        params = urllib.parse.parse_qs(qs)
        year_raw = (params.get("year") or [""])[0].strip()
        year = None
        if year_raw:
            try:
                year = int(year_raw)
            except ValueError:
                handler._send_json(400, {"error": f"无效年份：{year_raw}"})
                return True
        data = compute_library_analytics(list_project_objects(), year=year)
        handler._send_json(200, data)
        return True
    return False


def handle_library_post(handler, path: str, body) -> bool:
    if path == "/api/library/batch-scrape":
        only_missing = bool(body.get("only_missing", True))
        apply_cover = bool(body.get("apply_cover", True))
        sources = body.get("sources") if isinstance(body.get("sources"), list) else None
        raw_ids = body.get("project_ids") if isinstance(body.get("project_ids"), list) else None
        id_filter = {str(x).strip() for x in raw_ids if str(x).strip()} if raw_ids else None

        def _run_batch(cb, stop_ev):
            projs = list_project_objects()
            if id_filter is not None:
                projs = [p for p in projs if p.id in id_filter]
            return batch_scrape_projects(
                projs,
                only_missing=only_missing,
                apply_cover=apply_cover,
                sources=sources,
                progress_cb=cb,
                stop_event=stop_ev,
            )

        try:
            tid = start_bg_task(
                _run_batch,
                task_type="batch_scrape",
                project_id="_library",
                title="游戏库批量元数据刮削",
                exclusive=True,
            )
        except TaskConflictError as e:
            handler._send_json(409, {"error": str(e)})
            return True
        handler._send_json(200, {"task_id": tid})
        return True
    return False
