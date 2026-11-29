"""统一后台任务中心（支持任务分类、所属游戏、进度、取消与历史列表）。"""
import threading
import time
import uuid

TASKS = {}
TASKS_LOCK = threading.Lock()
MAX_RETAINED_TASKS = 200


def _public_task_view(t: dict) -> dict:
    return {k: v for k, v in t.items() if k != "_stop"}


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


def start_bg_task(fn, *, task_type: str = "generic", project_id: str = "", title: str = ""):
    tid = uuid.uuid4().hex[:10]
    stop_ev = threading.Event()
    now = int(time.time())
    with TASKS_LOCK:
        TASKS[tid] = {
            "id": tid,
            "type": str(task_type or "generic"),
            "project_id": str(project_id or ""),
            "title": str(title or task_type or "后台任务"),
            "status": "running",
            "progress": {},
            "result": None,
            "error": None,
            "created_at": now,
            "finished_at": 0,
            "_stop": stop_ev,
        }
        _prune_locked()

    def _run():
        def _cb(ev):
            with TASKS_LOCK:
                if tid in TASKS:
                    TASKS[tid]["progress"] = ev
        try:
            res = fn(_cb, stop_ev)
            with TASKS_LOCK:
                if tid in TASKS:
                    TASKS[tid].update({
                        "status": "stopped" if stop_ev.is_set() else "done",
                        "result": res,
                        "finished_at": int(time.time()),
                    })
        except Exception as e:
            with TASKS_LOCK:
                if tid in TASKS:
                    TASKS[tid].update({
                        "status": "error",
                        "error": str(e),
                        "finished_at": int(time.time()),
                    })

    threading.Thread(target=_run, daemon=True).start()
    return tid


def get_task(tid: str):
    with TASKS_LOCK:
        t = TASKS.get(tid)
        return _public_task_view(t) if t else None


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
