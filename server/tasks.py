"""后台异步任务管理器（从 server/app.py 解耦）。"""
import threading
import uuid

TASKS = {}
TASKS_LOCK = threading.Lock()


def start_bg_task(fn):
    tid = uuid.uuid4().hex[:10]
    stop_ev = threading.Event()
    with TASKS_LOCK:
        TASKS[tid] = {"id": tid, "status": "running", "progress": {}, "result": None, "error": None, "_stop": stop_ev}

    def _run():
        def _cb(ev):
            with TASKS_LOCK:
                TASKS[tid]["progress"] = ev
        try:
            res = fn(_cb, stop_ev)
            with TASKS_LOCK:
                TASKS[tid].update({"status": "stopped" if stop_ev.is_set() else "done", "result": res})
        except Exception as e:
            with TASKS_LOCK:
                TASKS[tid].update({"status": "error", "error": str(e)})

    threading.Thread(target=_run, daemon=True).start()
    return tid
