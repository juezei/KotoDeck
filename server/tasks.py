"""统一后台任务中心（支持任务分类、所属游戏、进度规范化、同项目互斥、取消与历史列表）。"""
import os
import threading
import time
import uuid

from core.library.project_cache import get_cache_lock
from core.library.project_lifecycle import read_project_record, require_active

TASKS = {}
TASKS_LOCK = threading.Lock()
MAX_RETAINED_TASKS = 200
TERMINAL_STATUSES = ("done", "error", "cancelled", "stopped")


class TaskConflictError(RuntimeError):
    """同一项目存在冲突的运行中任务时抛出。"""


def _normalize_progress(ev) -> dict:
    """将各模块回调上报的 progress 统一规整为带 percent (0~100) 的字典。"""
    if isinstance(ev, (int, float)):
        raw = float(ev)
        pct = int(round(raw * 100 if 0 <= raw <= 1 else raw))
        return {"percent": max(0, min(100, pct))}
    if not isinstance(ev, dict):
        return {"percent": 0}

    out = dict(ev)
    if "percent" in out and isinstance(out["percent"], (int, float)):
        raw_p = out["percent"]
        pct = float(raw_p)
        if isinstance(raw_p, float) and 0 < pct < 1:
            pct *= 100
        out["percent"] = max(0, min(100, int(round(pct))))
        return out

    pct = 0
    total_items = out.get("total_items")
    translated = out.get("translated")
    failed = out.get("failed")
    total_jobs = out.get("total_jobs")
    done_jobs = out.get("done_jobs")
    total = out.get("total")
    done = out.get("done")
    if isinstance(total_items, (int, float)) and total_items > 0 and isinstance(translated, (int, float)):
        processed = float(translated) + (float(failed) if isinstance(failed, (int, float)) else 0.0)
        if processed >= total_items:
            pct = 100
        else:
            pct = min(99, int(round(processed / total_items * 100)))
    elif isinstance(total_jobs, (int, float)) and total_jobs > 0 and isinstance(done_jobs, (int, float)):
        pct = int(round(done_jobs / total_jobs * 100))
    elif isinstance(total, (int, float)) and total > 0 and isinstance(done, (int, float)):
        pct = int(round(done / total * 100))
    elif out.get("phase") == "done":
        pct = 100
    out["percent"] = max(0, min(100, pct))
    return out


def _extract_translate_summary(res) -> dict | None:
    if not isinstance(res, dict):
        return None
    pipe = res.get("pipeline")
    if isinstance(pipe, dict):
        nested = _extract_translate_summary(pipe)
        if nested is not None:
            return nested
    stages = res.get("stages")
    if isinstance(stages, dict) and isinstance(stages.get("translate"), dict):
        return stages["translate"]
    if any(k in res for k in ("paused_by_budget", "translated", "total_items")):
        return res
    return None


def _is_paused_by_budget(res) -> bool:
    if not isinstance(res, dict):
        return False
    if res.get("paused_by_budget"):
        return True
    pipe = res.get("pipeline")
    if isinstance(pipe, dict) and _is_paused_by_budget(pipe):
        return True
    tr = _extract_translate_summary(res)
    return bool(tr and tr.get("paused_by_budget"))


def _public_task_view(t: dict) -> dict:
    return {k: v for k, v in t.items() if not k.startswith("_")}


def _prune_locked():
    if len(TASKS) <= MAX_RETAINED_TASKS:
        return
    finished = [
        (t.get("finished_at") or t.get("created_at") or 0, tid)
        for tid, t in TASKS.items()
        if t.get("status") != "running"
    ]
    finished.sort()
    for _, tid in finished[: max(0, len(TASKS) - MAX_RETAINED_TASKS)]:
        TASKS.pop(tid, None)


def start_bg_task(
    fn,
    *,
    task_type: str = "generic",
    project_id: str = "",
    title: str = "",
    exclusive: bool = False,
    project=None,
    queue_id: str = "",
):
    from core.project import PROJECTS_DIR

    ttype = str(task_type or "generic")
    pid = str(project_id or "")
    tid = uuid.uuid4().hex[:10]
    stop_ev = threading.Event()
    now = int(time.time())
    with get_cache_lock(pid), TASKS_LOCK:
        if project is not None:
            project.assert_active()
        elif pid and pid not in ("_system", "_library"):
            record = read_project_record(pid, PROJECTS_DIR)
            if record is not None:
                require_active(pid, record.meta)
        if exclusive and pid:
            for existing in TASKS.values():
                if (
                    existing.get("status") == "running"
                    and existing.get("project_id") == pid
                    and existing.get("_exclusive", True)
                ):
                    raise TaskConflictError(
                        f"项目 {pid} 已有运行中的「{existing.get('title') or existing.get('type') or ttype}」任务（{existing.get('id')}），请等待完成或先取消"
                    )
        TASKS[tid] = {
            "id": tid,
            "type": ttype,
            "project_id": pid,
            "title": str(title or ttype or "后台任务"),
            "status": "running",
            "progress": {"phase": "queued", "percent": 0},
            "result": None,
            "error": None,
            "created_at": now,
            "finished_at": 0,
            "_stop": stop_ev,
            "_exclusive": bool(exclusive),
        }
        if queue_id:
            TASKS[tid]['queue_id'] = queue_id
        _prune_locked()

    def _run():
        def _cb(ev):
            norm = _normalize_progress(ev)
            with TASKS_LOCK:
                if tid in TASKS:
                    TASKS[tid]["progress"] = norm
        try:
            res = fn(_cb, stop_ev)
            paused_budget = _is_paused_by_budget(res)
            final_status = "cancelled" if (stop_ev.is_set() and not paused_budget) else "done"
            with TASKS_LOCK:
                if tid in TASKS:
                    prog = dict(TASKS[tid].get("progress") or {})
                    if paused_budget or final_status == "cancelled":
                        tr_sum = _extract_translate_summary(res)
                        if isinstance(tr_sum, dict):
                            for k in ("total_items", "translated", "failed"):
                                if isinstance(tr_sum.get(k), (int, float)):
                                    prog[k] = tr_sum[k]
                            prog.pop("percent", None)
                            prog = _normalize_progress(prog)
                        prog["phase"] = "paused_budget" if paused_budget else "cancelled"
                    elif final_status == "done":
                        prog["percent"] = 100
                        prog.setdefault("phase", "done")
                    TASKS[tid].update({
                        "status": final_status,
                        "progress": prog,
                        "result": res,
                        "finished_at": int(time.time()),
                    })
        except Exception as e:
            with TASKS_LOCK:
                if tid in TASKS:
                    TASKS[tid].update({
                        "status": "error",
                        "error": str(e),
                        "result": getattr(e, 'task_result', None),
                        "finished_at": int(time.time()),
                    })

    threading.Thread(target=_run, daemon=True).start()
    return tid


def get_task(tid: str):
    with TASKS_LOCK:
        t = TASKS.get(tid)
        return _public_task_view(t) if t else None


def has_running_project_task(project_id):
    pid = os.path.normcase(project_id)
    with TASKS_LOCK:
        return any(os.path.normcase(t["project_id"]) == pid and t["status"] == "running" for t in TASKS.values())


def forget_project_tasks(project_id):
    pid = os.path.normcase(project_id)
    with TASKS_LOCK:
        for tid, task in list(TASKS.items()):
            if os.path.normcase(task["project_id"]) == pid and task["status"] != "running":
                del TASKS[tid]


def list_tasks(project_id: str = "", limit: int = 50) -> list[dict]:
    with TASKS_LOCK:
        items = [
            _public_task_view(t)
            for t in TASKS.values()
            if not project_id or t.get("project_id") == project_id
        ]
    items.sort(key=lambda x: (x.get("status") != "running", -(x.get("created_at") or 0)))
    return items[: max(1, int(limit))]


def cancel_task(tid: str) -> bool:
    with TASKS_LOCK:
        t = TASKS.get(tid)
        if not t:
            return False
        ev = t.get("_stop")
        if ev is not None:
            ev.set()
        return True
