"""Run a KotoDeck source tree against an isolated installed copy over loopback."""

from __future__ import annotations

import http.client
import json
import math
import os
import secrets
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import quote, urlencode


_HOST = "127.0.0.1"
_HANDSHAKE = "/api/auth/handshake"
_ISOLATED_START = """
import runpy
import sys
from pathlib import Path

script = sys.argv[1]
sys.path.insert(0, str(Path(script).parent))
import core.common

# The checkout's .env belongs to the developer's normal Sidecar session.
core.common.load_dotenv = lambda: None
sys.argv = sys.argv[1:]
runpy.run_path(script, run_name="__main__")
"""
_ENTRY_METADATA = (
    "kind", "speaker", "speaker_id", "speaker_raw", "file", "origin",
    "position", "position_id", "sequence", "type", "scene_label", "dialogue_text",
)


def _remaining(deadline: float, operation: str) -> float:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError(f"Timed out waiting for {operation}")
    return remaining


def _entry(row: dict) -> dict:
    src = row.get("src")
    dst = row.get("dst")
    if not isinstance(src, str) or (dst is not None and not isinstance(dst, str)):
        raise RuntimeError("Invalid src or dst in KotoDeck entry")
    return {
        "src": src,
        "dst": dst if dst is not None else "",
        **{key: row[key] for key in _ENTRY_METADATA if row.get(key) not in (None, "")},
        **{key: row[key] for key in ("context_dst", "global_dst") if isinstance(row.get(key), str)},
    }


class ComparisonAPI:
    """Own one server and its temporary data. Pass an isolated installed directory.

    The timeout applies separately to startup and to each complete extract call.
    Entries are the unique source list. Positions are the scene occurrences,
    including repetitions, with the scene API's context-aware translations.
    """

    def __init__(self, repo: Path, timeout: float):
        self.repo = Path(repo).resolve()
        self.timeout = float(timeout)
        if not math.isfinite(self.timeout) or self.timeout <= 0:
            raise ValueError("timeout must be a finite positive number")
        self._data = None
        self._process = None
        self._port = None
        self._token = ""
        self._api_version = None

    def __enter__(self) -> ComparisonAPI:
        if self._data is not None:
            raise RuntimeError("ComparisonAPI is already active")
        script = self.repo / "run_server.py"
        if not script.is_file():
            raise FileNotFoundError(script)
        self._data = tempfile.TemporaryDirectory(prefix="kotodeck-comparison-")
        try:
            self._start(script, Path(self._data.name))
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self._stop()
        if self._data is not None:
            self._data.cleanup()
            self._data = None
        self._port = None
        self._token = ""
        self._api_version = None

    def _stop(self) -> None:
        process = self._process
        if process is None:
            return
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=3)
        self._process = None

    def _start(self, script: Path, data: Path) -> None:
        deadline = time.monotonic() + self.timeout
        self._token = secrets.token_urlsafe(24)
        env = {key: os.environ[key] for key in ("PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC")
               if key in os.environ}
        # Keep OS/Python scratch and per-user caches inside the same data root.
        scratch, home = data / "tmp", data / "home"
        for folder in (scratch, home / "appdata", home / "localappdata"):
            folder.mkdir(parents=True)
        env.update(
            NEXTTRANS_API_TOKEN=self._token,
            NEXTTRANS_STRICT_RUNTIME_TOKEN="1",
            KOTODECK_DISABLE_AUTO_SCRAPE="1",
            KOTODECK_PROJECTS_DIR=str(data / "projects"),
            TMPDIR=str(scratch), TEMP=str(scratch), TMP=str(scratch),
            HOME=str(home), USERPROFILE=str(home),
            APPDATA=str(home / "appdata"), LOCALAPPDATA=str(home / "localappdata"),
            XDG_CACHE_HOME=str(home / ".cache"), XDG_CONFIG_HOME=str(home / ".config"),
            XDG_DATA_HOME=str(home / ".local" / "share"),
        )
        log_path = data / "server.log"
        for attempt in range(3):
            _remaining(deadline, "KotoDeck startup")
            # run_server.py announces the CLI port, so binding it to 0 would
            # leave clients without the actual port. Retry handoff collisions.
            with socket.socket() as reservation:
                reservation.bind((_HOST, 0))
                self._port = reservation.getsockname()[1]
            with log_path.open("wb") as log:
                self._process = subprocess.Popen(
                    [sys.executable, "-E", "-B", "-u", "-X", "utf8", "-c", _ISOLATED_START, str(script),
                     "--host", _HOST, "--port", str(self._port),
                     "--data-dir", str(data / "projects")],
                    cwd=data, env=env, stdin=subprocess.DEVNULL,
                    stdout=log, stderr=subprocess.STDOUT,
                )
            while self._process.poll() is None:
                remaining = _remaining(deadline, f"KotoDeck startup at {_HOST}:{self._port}")
                try:
                    hello = self._request("GET", _HANDSHAKE, time.monotonic() + min(remaining, 0.5))
                except (OSError, http.client.HTTPException, RuntimeError):
                    hello = {}
                if hello.get("token") == self._token and hello.get("ok") is True:
                    version = hello.get("version")
                    if not isinstance(version, str) or not version:
                        raise RuntimeError("KotoDeck handshake did not return an API version")
                    self._api_version = version
                    return
                time.sleep(min(0.05, remaining))
            log_tail = log_path.read_text(encoding="utf-8", errors="replace")[-3000:]
            if attempt < 2 and any(code in log_tail for code in ("WinError 10048", "Errno 98", "Errno 48")):
                self._stop()
                continue
            log_tail = log_tail.replace(self._token, "[token redacted]").strip()
            raise RuntimeError(f"KotoDeck exited during startup ({self._process.returncode})\n{log_tail}")

    def _request(self, method: str, route: str, deadline: float, body: dict | None = None) -> dict:
        operation = f"{method} {route}"
        connection = http.client.HTTPConnection(_HOST, self._port, timeout=_remaining(deadline, operation))
        headers = {"Accept": "application/json"}
        if route != _HANDSHAKE:
            headers["X-NT-Token"] = self._token
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        try:
            connection.request(method, route, body=data, headers=headers)
            with connection.getresponse() as response:
                status = response.status
                raw = response.read()
        except TimeoutError as exc:
            raise TimeoutError(f"Timed out waiting for {operation}") from exc
        finally:
            connection.close()
        _remaining(deadline, operation)
        try:
            payload = json.loads(raw)
        except (ValueError, UnicodeError):
            payload = None
        if not 200 <= status < 300:
            detail = payload.get("error") if isinstance(payload, dict) else None
            raise RuntimeError(f"{operation} returned HTTP {status}: {detail or 'no JSON error'}")
        if not isinstance(payload, dict):
            raise RuntimeError(f"{operation} returned an invalid JSON object")
        return payload

    def _pages(self, route: str, key: str, size: int, deadline: float, **filters):
        page = 1
        count = 0
        total = None
        while True:
            query = urlencode(dict(filters, page=page, size=size))
            data = self._request("GET", f"{route}?{query}", deadline)
            rows = data.get(key)
            reported = data.get("total")
            if (not isinstance(rows, list) or type(reported) is not int or reported < 0
                    or data.get("page") != page or (total is not None and total != reported)):
                raise RuntimeError(f"Invalid pagination at {route}, page {page}")
            total = reported
            count += len(rows)
            if count > total or (not rows and count < total):
                raise RuntimeError(f"Incomplete pagination at {route}, page {page} ({count}/{total})")
            yield from rows
            if count == total:
                return
            page += 1

    def _positions(self, project_route: str, deadline: float) -> list[dict]:
        positions = []
        for scene in self._pages(f"{project_route}/scenes", "scenes", 300, deadline):
            rows = self._pages(f"{project_route}/scene-entries", "items", 100, deadline,
                               scene_index=scene["index"], scene_id=scene["id"])
            for row in rows:
                position = _entry(row)
                for key, value in (
                    ("scene_id", scene["id"]), ("scene_index", scene["index"]),
                    ("scene_label", scene.get("label")), ("entry_index", row.get("index")),
                    ("position_id", row.get("position_id") or row.get("id")),
                ):
                    if value not in (None, ""):
                        position[key] = value
                positions.append(position)
        return positions

    def extract(self, game_dir: Path, engine: str | None, *, positions: bool = True) -> dict:
        if self._process is None or self._process.poll() is not None:
            raise RuntimeError("ComparisonAPI requires a running context manager")
        directory = Path(game_dir).resolve(strict=True)
        if not directory.is_dir():
            raise NotADirectoryError(directory)
        deadline = time.monotonic() + self.timeout
        register = {"game_dir": str(directory), "force_new": True, "auto_scrape": False}
        if engine is not None:
            engine = engine.strip().lower()
            register["engine"] = engine
        opened = self._request("POST", "/api/projects/open", deadline, register)
        project = opened.get("project")
        if not isinstance(project, dict) or not project.get("id") or not project.get("engine"):
            raise RuntimeError("KotoDeck registration did not return a project ID and engine")
        actual_engine = project["engine"]
        if engine is not None and engine != actual_engine:
            raise RuntimeError(f"Requested engine {engine!r}, KotoDeck registered {actual_engine!r}")
        project_route = f"/api/projects/{quote(project['id'], safe='')}"
        started = self._request("POST", f"{project_route}/extract", deadline, {"background": True})
        task_id = started.get("task_id")
        if not isinstance(task_id, str) or not task_id:
            raise RuntimeError("KotoDeck extraction did not return a task ID")
        task_route = f"/api/tasks/{quote(task_id, safe='')}"
        while True:
            task = self._request("GET", task_route, deadline)
            status = task.get("status")
            if status == "done":
                break
            if status in ("error", "cancelled", "stopped"):
                detail = task.get("error") or "no error details"
                raise RuntimeError(f"KotoDeck extraction {task_id} {status}: {detail}")
            time.sleep(min(0.15, _remaining(deadline, f"extraction task {task_id} ({status})")))
        result = task.get("result")
        if (not isinstance(result, dict) or not isinstance(result.get("result"), dict)
                or not isinstance(result.get("project"), dict)):
            raise RuntimeError(f"KotoDeck extraction {task_id} did not return a project and result")
        entries = [_entry(row) for row in self._pages(f"{project_route}/entries", "items", 200, deadline)]
        return {
            "api_version": self._api_version,
            "engine": actual_engine,
            "project": result["project"],
            "extraction": result["result"],
            "entries": entries,
            **({"positions": self._positions(project_route, deadline)} if positions else {}),
        }
