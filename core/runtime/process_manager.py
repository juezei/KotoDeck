"""游戏进程生命周期管理器：监控启动/运行中状态、累计游玩时长并在退出时触发可选回调（如自动存档备份）。"""
import os
import subprocess
import threading
import time


class GameProcessManager:
    def __init__(self, poll_interval: float = 2.0):
        self.poll_interval = max(0.05, float(poll_interval))
        self._lock = threading.Lock()
        self._running = {}  # project_id -> dict

    def launch(self, proj, exe_path: str, args=None, cwd: str = None, on_exit=None, popen_fn=None) -> dict:
        if not exe_path or not os.path.isfile(exe_path):
            raise ValueError(f"未找到可执行文件：{exe_path}")
        cmd = [exe_path] + (list(args) if args else [])
        work_dir = cwd or os.path.dirname(exe_path)
        launcher = popen_fn or subprocess.Popen
        proc = launcher(cmd, cwd=work_dir)
        now = time.time()
        meta = proj.meta
        first_l = int(meta.get("first_launched_at") or 0) or int(now)
        launch_cnt = int(meta.get("launch_count") or 0) + 1
        proj.save_meta(
            first_launched_at=first_l,
            last_launched_at=int(now),
            launch_count=launch_cnt,
            exe_path=exe_path,
        )
        rec = {
            "project_id": proj.id,
            "pid": getattr(proc, "pid", 0),
            "exe_path": exe_path,
            "started_at": now,
            "_proc": proc,
            "_proj": proj,
            "_on_exit": on_exit,
        }
        with self._lock:
            self._running[proj.id] = rec
        t = threading.Thread(target=self._watch, args=(proj.id, rec), daemon=True)
        t.start()
        return {
            "project_id": proj.id,
            "pid": rec["pid"],
            "exe_path": exe_path,
            "started_at": int(now),
            "launch_count": launch_cnt,
        }

    def _watch(self, project_id: str, rec: dict):
        proc = rec["_proc"]
        while True:
            try:
                rc = proc.poll()
            except Exception:
                rc = 0
            if rc is not None:
                break
            time.sleep(self.poll_interval)
        elapsed = max(0, int(time.time() - rec["started_at"]))
        proj = rec["_proj"]
        try:
            from core.library.analytics import record_play_session
            record_play_session(proj, elapsed)
        except Exception:
            try:
                prev_sec = int(proj.meta.get("play_seconds") or 0)
                proj.save_meta(play_seconds=prev_sec + elapsed, last_played_at=int(time.time()))
            except Exception:
                pass
        with self._lock:
            if self._running.get(project_id) is rec:
                del self._running[project_id]
        cb = rec.get("_on_exit")
        if callable(cb):
            try:
                cb(proj, elapsed)
            except Exception:
                pass

    def is_running(self, project_id: str) -> bool:
        with self._lock:
            return project_id in self._running

    def list_running(self) -> dict:
        now = time.time()
        with self._lock:
            return {
                pid: {
                    "project_id": pid,
                    "pid": r["pid"],
                    "exe_path": r["exe_path"],
                    "started_at": int(r["started_at"]),
                    "elapsed_sec": max(0, int(now - r["started_at"])),
                }
                for pid, r in self._running.items()
            }


GAME_PROCESSES = GameProcessManager(poll_interval=2.0)
