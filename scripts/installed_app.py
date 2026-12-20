"""Windows-only NSIS and installed Tauri verification for a disposable runner."""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
import urllib.request


APP = 'kotodeck-desktop.exe'
SERVER = 'kotodeck-server.exe'
INTERNAL_DIR = '_internal'
UNINSTALL = 'uninstall.exe'


def check_layout(folder: Path, expected: str):
    for name in (APP, SERVER, UNINSTALL):
        file = folder / name
        if not file.is_file() or not file.stat().st_size:
            raise RuntimeError(f'Missing installed file: {file}')
    version = subprocess.check_output([
        'powershell.exe', '-NoProfile', '-NonInteractive', '-Command',
        '(Get-Item -LiteralPath $env:KOTO_CHECK_EXE).VersionInfo.ProductVersion',
    ], text=True, env={**os.environ, 'KOTO_CHECK_EXE': str(folder / APP)}).strip()
    if version != expected:
        raise RuntimeError(f'Installed version {version!r} != {expected!r}')


def wait_until(check, reason, timeout=30):
    deadline = time.monotonic() + timeout
    while not check():
        if time.monotonic() >= deadline:
            raise RuntimeError(reason)
        time.sleep(.25)


def verify_desktop(folder, version, port_open, cleanup):
    host, port = '127.0.0.1', 8765
    if port_open(host, port):
        raise RuntimeError('Desktop acceptance needs port 8765 free')
    with tempfile.TemporaryDirectory() as tmp:
        signal = Path(tmp) / 'exit'
        env = {**os.environ, 'KOTODECK_RELEASE_PROBE': str(signal),
               'KOTODECK_PROJECTS_DIR': str(folder / 'projects')}
        proc = subprocess.Popen([str(folder / APP)], cwd=folder, env=env)
        try:
            def ready():
                if proc.poll() is not None:
                    raise RuntimeError('Installed desktop exited before heartbeat')
                if not port_open(host, port):
                    return False
                with urllib.request.urlopen(f'http://{host}:{port}/api/ping', timeout=3) as response:
                    ping = json.load(response)
                return ping.get('ok') and ping.get('version') == version

            wait_until(ready, 'Installed desktop did not start the expected Sidecar')
            signal.touch()
            if proc.wait(timeout=20) != 0:
                raise RuntimeError('Desktop exit failed')
            wait_until(lambda: not port_open(host, port), 'Desktop left port bound', 10)
            # Check both PyInstaller parent and worker, including a process that closed its socket.
            count = subprocess.check_output([
                'powershell.exe', '-NoProfile', '-NonInteractive', '-Command',
                "@(Get-Process -Name kotodeck-server -ErrorAction SilentlyContinue | "
                "Where-Object { $_.Path -eq $env:KOTO_CHECK_SERVER }).Count",
            ], text=True, env={**env, 'KOTO_CHECK_SERVER': str(folder / SERVER)})
            if int(count.strip()):
                raise RuntimeError('Installed Sidecar survived desktop exit')
        finally:
            if proc.poll() is None:
                cleanup(proc)
