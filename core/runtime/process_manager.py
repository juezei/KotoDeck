"""游戏进程生命周期管理器：监控启动/运行中状态、启动探活防秒退、日志落盘与退出回调。"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import logging
import os
import re
import subprocess
import sys
import threading
import time

from core.library.project_lifecycle import project_write_activity
from core.storage_paths import get_logs_dir

_LOG = logging.getLogger("kotodeck.runtime.process")

_HAZARD_ENV_KEYS = (
    "KOTODECK_SIDECAR_JOB",
    "KOTODECK_NATIVE_PORT",
    "KOTODECK_NATIVE_TOKEN",
    "ELECTRON_RUN_AS_NODE",
    "NODE_OPTIONS",
    "PYTHONHOME",
    "PYTHONPATH",
    "PYINSTALLER_RESET_ENVIRONMENT",
    "_MEIPASS",
    "_MEIPASS2",
    "TCL_LIBRARY",
    "TK_LIBRARY",
)


class GameLaunchError(RuntimeError):
    """游戏启动失败或进程秒退异常（携带退出码、日志路径与错误摘要，禁止静默失败）。"""

    def __init__(
        self,
        message: str,
        *,
        exit_code: int | None = None,
        log_path: str = "",
        stderr_snippet: str = "",
        exe_path: str = "",
    ):
        super().__init__(message)
        self.exit_code = exit_code
        self.log_path = log_path
        self.stderr_snippet = stderr_snippet
        self.exe_path = exe_path


def _build_clean_launch_env() -> dict[str, str]:
    """清理 Sidecar/PyInstaller 遗留环境变量，防止 Electron/Python 游戏秒退或无窗口。"""
    env = dict(os.environ)
    for k in _HAZARD_ENV_KEYS:
        env.pop(k, None)
    return env


def spawn_independent_process(cmd, *, creationflags: int = 0, **kwargs):
    """只有游戏和升级脚本需要在托管 Sidecar 退出后继续运行。"""
    if sys.platform == "win32" and os.environ.get("KOTODECK_SIDECAR_JOB") == "1":
        creationflags |= subprocess.CREATE_BREAKAWAY_FROM_JOB
    return subprocess.Popen(cmd, creationflags=creationflags, env=_build_clean_launch_env(), **kwargs)


def _safe_log_filename(project_id: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", str(project_id or "game")).strip("._") or "game"
    return f"launch_{safe[:60]}.log"


def _prepare_launch_log_path(project_id: str) -> str:
    logs_dir = get_logs_dir()
    os.makedirs(logs_dir, exist_ok=True)
    return os.path.abspath(os.path.join(logs_dir, _safe_log_filename(project_id)))


def _read_log_snippet(log_path: str, max_chars: int = 360) -> str:
    if not log_path or not os.path.isfile(log_path):
        return ""
    try:
        with open(log_path, "rb") as f:
            f.seek(0, os.SEEK_END)
            size = f.tell()
            f.seek(max(0, size - 8192))
            raw = f.read().decode("utf-8", errors="replace")
    except OSError:
        return ""
    lines = [
        ln.strip()
        for ln in raw.splitlines()
        if ln.strip() and not ln.startswith("[KotoDeck Launch]")
    ]
    if not lines:
        return ""
    tail = " | ".join(lines[-4:])
    return tail[:max_chars] + ("..." if len(tail) > max_chars else "")


def _windows_processes():
    if sys.platform != "win32":
        return

    class _PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_void_p),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", wintypes.LONG),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", wintypes.WCHAR * 260),
        ]

    TH32CS_SNAPPROCESS = 0x00000002
    INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
    kernel32 = ctypes.windll.kernel32
    kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    snap = kernel32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if snap == INVALID_HANDLE_VALUE or not snap:
        return
    try:
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(_PROCESSENTRY32W)
        kernel32.Process32FirstW.argtypes = kernel32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
        ok = kernel32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            yield int(entry.th32ProcessID), int(entry.th32ParentProcessID), str(entry.szExeFile or "").lower()
            ok = kernel32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        kernel32.CloseHandle(snap)


def _has_surviving_related_process(parent_pid: int, exe_path: str) -> bool:
    target_name = os.path.basename(exe_path or "").lower()
    return bool(parent_pid) and any(pid != parent_pid and (ppid == parent_pid or (target_name and name == target_name))
                                    for pid, ppid, name in _windows_processes())


def has_running_installation(meta):
    """Detect externally launched copies by full executable path on Windows."""
    if sys.platform != "win32":
        return False
    from core.library.project_lifecycle import canonical_path, installation_paths

    instal_dirs = installation_paths(meta)
    entries = [meta, *(m for m in meta.get("installations") or [] if isinstance(m, dict))]
    exes = {canonical_path(m["exe_path"]) for m in entries if isinstance(m.get("exe_path"), str) and m["exe_path"]}
    names = {os.path.basename(exe).lower() for exe in exes}
    if not instal_dirs and not names:
        return False
    kernel32 = ctypes.windll.kernel32
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                   ctypes.POINTER(wintypes.DWORD)]
    for pid, _ppid, name in _windows_processes():
        if not instal_dirs and name not in names:
            continue
        handle = kernel32.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not handle:
            continue
        try:
            buf = ctypes.create_unicode_buffer(32768)
            length = wintypes.DWORD(len(buf))
            if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(length)):
                image = canonical_path(buf.value)
                if image in exes or os.path.dirname(image) in instal_dirs:
                    return True
        finally:
            kernel32.CloseHandle(handle)
    return False


def _diagnose_empty_launch_failure(exe_path: str, work_dir: str = "") -> str:
    """当 GUI 子进程异常退出且标准输出为空时，补充常见目录缺损诊断提示（如 Electron 缺失 package.json）。"""
    base = work_dir or (os.path.dirname(exe_path) if exe_path else "")
    if not base or not os.path.isdir(base):
        return ""
    app_dir = os.path.join(base, "resources", "app")
    main_js = os.path.join(app_dir, "main.js")
    pkg_json = os.path.join(app_dir, "package.json")
    if os.path.isfile(main_js) and not os.path.isfile(pkg_json):
        try:
            with open(main_js, "r", encoding="utf-8", errors="ignore") as f:
                if "package.json" in f.read(4096):
                    return "游戏目录缺失 resources/app/package.json（Electron 启动脚本读取失败）"
        except OSError:
            pass
    return ""


def _format_launch_failure_msg(rc: int, snippet: str, *, hook_installed: bool = False) -> str:
    if rc == 0:
        base = "游戏进程启动后立即退出（退出码 0，未保持运行窗口），可能是挂载补丁与该游戏不兼容或缺少运行库"
    else:
        base = f"游戏启动后异常退出（退出码 {rc}）"
    if snippet:
        base += f"：{snippet}"
    hint = "；可点击「打开日志」排查原因，或尝试「原版启动」/卸载补丁后重试" if hook_installed else "；可点击「打开日志」排查原因"
    return base + hint


class GameProcessManager:
    def __init__(self, poll_interval: float = 2.0):
        self.poll_interval = max(0.05, float(poll_interval))
        self._lock = threading.Lock()
        self._running: dict[str, dict] = {}
        self._recent_failures: dict[str, dict] = {}

    def _record_failure(
        self,
        proj,
        *,
        rc: int,
        log_path: str,
        snippet: str,
        message: str,
        exe_path: str,
        notify_poll: bool = False,
    ):
        rec = {
            "project_id": proj.id,
            "name": proj.meta.get("title_zh") or proj.meta.get("name") or proj.id,
            "exit_code": rc,
            "log_path": log_path,
            "stderr": snippet,
            "exe_path": exe_path,
            "message": message,
            "ts": time.time(),
        }
        if notify_poll:
            with self._lock:
                self._recent_failures[proj.id] = rec
        _LOG.error(
            "game launch failed: project=%s exe=%s rc=%s log=%s snippet=%s",
            proj.id, exe_path, rc, log_path, snippet[:200],
        )

    def launch(
        self,
        proj,
        exe_path: str,
        args=None,
        cwd: str | None = None,
        on_exit=None,
        popen_fn=None,
        *,
        startup_probe_sec: float | None = None,
    ) -> dict:
        with project_write_activity(proj):
            return self._launch(proj, exe_path, args, cwd, on_exit, popen_fn, startup_probe_sec)

    def _launch(self, proj, exe_path, args, cwd, on_exit, popen_fn, startup_probe_sec):
        if not exe_path or not os.path.isfile(exe_path):
            raise ValueError(f"未找到可执行文件：{exe_path}")
        cmd = [exe_path] + (list(args) if args else [])
        work_dir = cwd or os.path.dirname(exe_path)
        log_path = ""
        log_fh = None

        if popen_fn is not None:
            proc = popen_fn(cmd, cwd=work_dir)
            probe_sec = 0.05 if startup_probe_sec is None else max(0.0, float(startup_probe_sec))
        else:
            probe_sec = 1.8 if startup_probe_sec is None else max(0.0, float(startup_probe_sec))
            try:
                log_path = _prepare_launch_log_path(proj.id)
                log_fh = open(log_path, "wb")
                hdr = (
                    f"[KotoDeck Launch] time={time.strftime('%Y-%m-%d %H:%M:%S')} "
                    f"project={proj.id} exe={exe_path} cwd={work_dir} args={args or []}\n"
                ).encode("utf-8")
                log_fh.write(hdr)
                log_fh.flush()
            except OSError as e:
                _LOG.warning("cannot create launch log file for %s: %s", proj.id, e)
                log_path = ""
                if log_fh is not None:
                    try:
                        log_fh.close()
                    except OSError:
                        pass
                    log_fh = None
            try:
                proc = spawn_independent_process(
                    cmd,
                    cwd=work_dir,
                    stdin=subprocess.DEVNULL,
                    stdout=log_fh if log_fh is not None else subprocess.DEVNULL,
                    stderr=subprocess.STDOUT if log_fh is not None else subprocess.DEVNULL,
                )
            except OSError as e:
                msg = f"无法启动游戏程序（{os.path.basename(exe_path)}）：{e}"
                self._record_failure(proj, rc=-1, log_path=log_path, snippet=str(e), message=msg, exe_path=exe_path)
                raise GameLaunchError(msg, exit_code=-1, log_path=log_path, stderr_snippet=str(e), exe_path=exe_path) from e
            finally:
                if log_fh is not None:
                    try:
                        log_fh.close()
                    except OSError:
                        pass

        pid = getattr(proc, "pid", 0)
        # 启动探活：短暂监测是否秒退或崩溃（避免静默成功并假报「在玩」）
        if probe_sec > 0:
            deadline = time.monotonic() + probe_sec
            while True:
                try:
                    rc = proc.poll()
                except Exception:
                    rc = None
                if rc is not None:
                    survived = (rc == 0 and popen_fn is None and _has_surviving_related_process(pid, exe_path))
                    if not survived:
                        snippet = (
                            _read_log_snippet(log_path)
                            or str(getattr(proc, "stderr_text", "") or "").strip()
                            or _diagnose_empty_launch_failure(exe_path, work_dir)
                        )
                        msg = _format_launch_failure_msg(
                            int(rc),
                            snippet,
                            hook_installed=bool(proj.meta.get("hook_installed")),
                        )
                        self._record_failure(
                            proj, rc=int(rc), log_path=log_path, snippet=snippet, message=msg, exe_path=exe_path,
                        )
                        raise GameLaunchError(
                            msg, exit_code=int(rc), log_path=log_path, stderr_snippet=snippet, exe_path=exe_path,
                        )
                    break
                if time.monotonic() >= deadline:
                    break
                time.sleep(min(0.05, max(0.01, deadline - time.monotonic())))

        now = time.time()
        meta = proj.meta
        was_unplayed = (meta.get("play_status") or "unplayed") == "unplayed"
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
            "pid": pid,
            "exe_path": exe_path,
            "log_path": log_path,
            "started_at": now,
            "_proc": proc,
            "_proj": proj,
            "_on_exit": on_exit,
            "_was_unplayed": was_unplayed,
        }
        with self._lock:
            self._recent_failures.pop(proj.id, None)
            self._running[proj.id] = rec
        _LOG.info("game launched: project=%s pid=%s exe=%s log=%s", proj.id, pid, exe_path, log_path or "-")
        t = threading.Thread(target=self._watch, args=(proj.id, rec), daemon=True)
        t.start()
        return {
            "project_id": proj.id,
            "pid": pid,
            "exe_path": exe_path,
            "log_path": log_path,
            "started_at": int(now),
            "launch_count": launch_cnt,
        }

    def _watch(self, project_id: str, rec: dict):
        proc = rec["_proc"]
        rc = 0
        while True:
            try:
                rc = proc.poll()
            except Exception:
                rc = 0
            if rc is not None:
                break
            age = time.time() - rec["started_at"]
            sleep_sec = min(0.25, self.poll_interval) if age < 10.0 else self.poll_interval
            time.sleep(sleep_sec)
        elapsed = max(0, int(time.time() - rec["started_at"]))
        proj = rec["_proj"]
        if rc not in (0, None) and elapsed < 10:
            exe_p = rec.get("exe_path", "")
            snippet = (
                _read_log_snippet(rec.get("log_path", ""))
                or str(getattr(proc, "stderr_text", "") or "").strip()
                or _diagnose_empty_launch_failure(exe_p)
            )
            msg = _format_launch_failure_msg(
                int(rc),
                snippet,
                hook_installed=bool(proj.meta.get("hook_installed")),
            )
            self._record_failure(
                proj,
                rc=int(rc),
                log_path=rec.get("log_path", ""),
                snippet=snippet,
                message=msg,
                exe_path=rec.get("exe_path", ""),
                notify_poll=True,
            )
            if rec.get("_was_unplayed") and proj.meta.get("play_status") == "playing":
                try:
                    proj.save_meta(play_status="unplayed")
                except Exception:
                    pass
        else:
            try:
                from core.library.analytics import record_play_session
                record_play_session(proj, elapsed)
            except Exception:
                try:
                    prev_sec = int(proj.meta.get("play_seconds") or 0)
                    proj.save_meta(play_seconds=prev_sec + elapsed, last_played_at=int(time.time()))
                except Exception:
                    pass
        cb = rec.get("_on_exit")
        if callable(cb):
            try:
                cb(proj, elapsed)
            except Exception:
                pass
        with self._lock:
            if self._running.get(project_id) is rec:
                del self._running[project_id]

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

    def list_recent_failures(self, max_age_sec: float = 60.0) -> list[dict]:
        cutoff = time.time() - max(1.0, float(max_age_sec))
        with self._lock:
            stale = [k for k, v in self._recent_failures.items() if float(v.get("ts") or 0) < cutoff]
            for k in stale:
                del self._recent_failures[k]
            return [dict(v) for v in self._recent_failures.values()]


GAME_PROCESSES = GameProcessManager(poll_interval=2.0)
