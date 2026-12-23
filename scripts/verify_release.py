"""KotoDeck release acceptance verification & diagnostic gate (F12).

Verifies:
1. Real Sidecar startup, /api/ping heartbeat, /api/auth/handshake, authenticated API call,
   and clean process + TCP port release upon exit.
2. NSIS installer installation, in-place upgrade, and uninstallation preserving user
   `projects/` data (either against a real NSIS setup.exe in an isolated sandbox dir
   or via simulation only with --use-python-server and no setup.exe).
3. On any failure, persists a structured diagnostic report JSON and exits non-zero
   to block release publication.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import platform
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))
DEFAULT_SIDECAR = ROOT_DIR / "desktop" / "src-tauri" / "binaries" / "kotodeck-server-x86_64-pc-windows-msvc.exe"
DEFAULT_REPORT_DIR = ROOT_DIR / "dist" / "release-diagnostics"


def allocate_free_port(host: str = "localhost") -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        return int(s.getsockname()[1])


def is_port_open(host: str, port: int, timeout: float = 0.25) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        return s.connect_ex((host, port)) == 0


def terminate_process_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:
        try:
            proc.kill()
            proc.wait(timeout=5)
        except Exception:
            pass


def _http_get_json(url: str, headers: dict[str, str] | None = None, timeout: float = 2.0) -> tuple[int, dict[str, Any]]:
    req = urllib.request.Request(url, headers=headers or {}, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read().decode("utf-8", errors="replace")
        return int(resp.status), (json.loads(body) if body.strip() else {})


def verify_sidecar_lifecycle(
    cmd: list[str],
    *,
    host: str = "localhost",
    port: int = 0,
    startup_timeout: float = 20.0,
) -> dict[str, Any]:
    """Launch real Sidecar binary (or server command), verify heartbeat/auth, stop, and verify port release."""
    use_port = port or allocate_free_port(host)
    if is_port_open(host, use_port):
        raise RuntimeError(f"Port {use_port} on {host} is already in use before Sidecar startup")

    t0 = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="kotodeck_rel_sidecar_") as tmp:
        data_dir = Path(tmp) / "projects"
        child_env = dict(os.environ)
        child_env["KOTODECK_PROJECTS_DIR"] = str(data_dir)
        full_cmd = [*cmd, "--host", host, "--port", str(use_port)]
        proc = subprocess.Popen(
            full_cmd,
            env=child_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        base_url = f"http://{host}:{use_port}"
        ping_res: dict[str, Any] = {}
        hs_res: dict[str, Any] = {}
        proj_status = 0
        try:
            deadline = time.monotonic() + startup_timeout
            last_err = ""
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    out, err = proc.communicate(timeout=2)
                    raise RuntimeError(
                        f"Sidecar exited prematurely with code {proc.returncode}. stdout={out[-400:]} stderr={err[-400:]}"
                    )
                try:
                    st, ping_res = _http_get_json(f"{base_url}/api/ping", timeout=1.0)
                    if st == 200 and ping_res.get("ok"):
                        break
                except Exception as exc:
                    last_err = str(exc)
                    time.sleep(0.25)
            else:
                raise TimeoutError(f"Sidecar heartbeat timed out after {startup_timeout}s ({last_err})")

            hs_status, hs_res = _http_get_json(f"{base_url}/api/auth/handshake", timeout=2.0)
            token = str(hs_res.get("token") or "")
            if hs_status != 200 or not hs_res.get("ok") or not token:
                raise RuntimeError(f"Invalid handshake response: status={hs_status}, body={hs_res}")

            proj_status, proj_body = _http_get_json(
                f"{base_url}/api/projects",
                headers={"X-NT-Token": token},
                timeout=2.0,
            )
            if proj_status != 200 or "projects" not in proj_body:
                raise RuntimeError(f"Authenticated /api/projects failed: status={proj_status}, body={proj_body}")
        finally:
            terminate_process_tree(proc)
            for stream in (proc.stdout, proc.stderr):
                if stream:
                    try:
                        stream.close()
                    except Exception:
                        pass

        # Verify process exited and TCP port is completely released
        release_deadline = time.monotonic() + 5.0
        while time.monotonic() < release_deadline:
            if proc.poll() is not None and not is_port_open(host, use_port):
                break
            time.sleep(0.15)
        if proc.poll() is None:
            raise RuntimeError(f"Sidecar PID {proc.pid} still running after termination")
        if is_port_open(host, use_port):
            raise RuntimeError(f"Port {use_port} remained bound after Sidecar termination")

    return {
        "status": "passed",
        "port": use_port,
        "version": ping_res.get("version", ""),
        "elapsed_sec": round(time.monotonic() - t0, 3),
        "port_released": True,
    }


def _seed_user_data(install_dir: Path) -> dict[str, str]:
    projects_dir = install_dir / "projects"
    demo_dir = projects_dir / "demo_work_123456"
    config_dir = install_dir / "config"
    vault_dir = install_dir / "saves"
    demo_dir.mkdir(parents=True, exist_ok=True)
    config_dir.mkdir(parents=True, exist_ok=True)
    vault_dir.mkdir(parents=True, exist_ok=True)

    settings_file = config_dir / "settings.json"
    meta_file = demo_dir / "meta.json"
    save_file = vault_dir / "snap_01.zip"

    settings_payload = json.dumps({"model": "deepseek-chat", "hotkey_ocr": "Alt+Q"}, ensure_ascii=False)
    meta_payload = json.dumps({"id": "demo_work_123456", "title_zh": "测试作品"}, ensure_ascii=False)
    save_bytes = b"PK\x05\x06" + b"\x00" * 18

    settings_file.write_text(settings_payload, encoding="utf-8")
    meta_file.write_text(meta_payload, encoding="utf-8")
    save_file.write_bytes(save_bytes)
    return {
        "settings": settings_payload,
        "meta": meta_payload,
        "save_hex": save_bytes.hex(),
    }


def _assert_user_data_preserved(install_dir: Path, expected: dict[str, str]) -> None:
    projects_dir = install_dir / "projects"
    settings_file = install_dir / "config" / "settings.json"
    meta_file = projects_dir / "demo_work_123456" / "meta.json"
    save_file = install_dir / "saves" / "snap_01.zip"

    if not settings_file.is_file() or settings_file.read_text(encoding="utf-8") != expected["settings"]:
        raise RuntimeError("User config/settings.json was lost or corrupted")
    if not meta_file.is_file():
        raise RuntimeError("User project meta.json was lost or corrupted")
    try:
        expected_meta = json.loads(expected["meta"])
        actual_meta = json.loads(meta_file.read_text(encoding="utf-8"))
    except Exception as exc:
        raise RuntimeError("User project meta.json was lost or corrupted") from exc
    if not isinstance(actual_meta, dict) or any(actual_meta.get(k) != v for k, v in expected_meta.items()):
        raise RuntimeError("User project meta.json was lost or corrupted")
    if not save_file.is_file() or save_file.read_bytes().hex() != expected["save_hex"]:
        raise RuntimeError("User saves snapshot was lost or corrupted")


def _describe_leftovers(sandbox: Path, names: tuple[str, ...]) -> str:
    details: list[str] = []
    for name in names:
        target = sandbox / name
        if not target.exists():
            continue
        if target.is_dir():
            files = sorted(str(p.relative_to(sandbox)) for p in target.rglob("*") if p.is_file())
            if files:
                sample = ", ".join(files[:5])
                extra = f" (+{len(files) - 5} more)" if len(files) > 5 else ""
                details.append(f"{name}/ ({len(files)} files: {sample}{extra})")
            else:
                details.append(f"{name}/ (empty dir)")
        else:
            details.append(name)
    return "; ".join(details)


def verify_installer_or_upgrade_flow(installer_path=None, previous_path=None, previous_version='', *, simulate=False):
    from core.common import APP_VERSION
    from core.runtime.updater import is_newer
    from scripts.installed_app import APP, INTERNAL_DIR, SERVER, UNINSTALL, check_layout, verify_desktop, wait_until

    with tempfile.TemporaryDirectory(prefix="kotodeck_rel_install_") as tmp:
        sandbox = Path(tmp) / "KotoDeckApp"
        sandbox.mkdir()
        if not simulate:
            if os.name != 'nt':
                raise RuntimeError('NSIS verification requires Windows')
            for exe in (installer_path, previous_path):
                if not exe or not exe.is_file() or not exe.stat().st_size:
                    raise RuntimeError(f'Missing or empty installer: {exe}')
            old = previous_version.lstrip('vV')
            if not old or not is_newer(APP_VERSION, old) or previous_path.samefile(installer_path):
                raise RuntimeError('Provide a distinct older NSIS installer and its version')

            def install(exe, version):
                subprocess.run([str(exe.resolve()), '/S', f'/D={sandbox}'], check=True, timeout=120)
                check_layout(sandbox, version)

            install(previous_path, old)
            expected = _seed_user_data(sandbox)
            install(installer_path, APP_VERSION)
            _assert_user_data_preserved(sandbox, expected)
            verify_desktop(sandbox, APP_VERSION, is_port_open, terminate_process_tree)
            subprocess.run([str(sandbox / UNINSTALL), '/S', f'_?={sandbox}'], check=True, timeout=120)
            leftover_targets = (APP, SERVER, INTERNAL_DIR)
            try:
                wait_until(
                    lambda: not any((sandbox / name).exists() for name in leftover_targets),
                    'Uninstall left desktop or Sidecar binaries',
                    10,
                )
            except RuntimeError as exc:
                leftovers = _describe_leftovers(sandbox, leftover_targets)
                if leftovers:
                    raise RuntimeError(f'{exc}: {leftovers}') from exc
                raise
            _assert_user_data_preserved(sandbox, expected)
            return {'status': 'passed', 'mode': 'real_nsis_installer', 'from': old,
                    'to': APP_VERSION, 'user_data_preserved': True, 'desktop_exit': True}

        from core.runtime.updater import schedule_nsis_upgrade

        exe_file = sandbox / "kotodeck-desktop.exe"
        exe_file.write_bytes(b"v0.10.0-beta.2")
        expected = _seed_user_data(sandbox)

        upd_tmp = Path(tmp) / "upd_stage"
        upd_tmp.mkdir(parents=True, exist_ok=True)
        fake_setup = upd_tmp / "KotoDeck_0.10.0-beta.3_x64-setup.exe"
        fake_setup.write_bytes(b"MZ_FAKE_NSIS")
        sched = schedule_nsis_upgrade(str(fake_setup), str(upd_tmp), target_dir=str(sandbox), exit_process=False)
        bat_text = Path(sched["bat_path"]).read_text(encoding="utf-8")
        if f'/S /D={sandbox}' not in bat_text:
            raise RuntimeError("NSIS silent upgrade script missing unquoted trailing /D= argument")

        # Upgrade binary & uninstall binary while keeping `projects/`
        exe_file.write_bytes(b"v0.10.0-beta.3")
        _assert_user_data_preserved(sandbox, expected)
        exe_file.unlink()
        _assert_user_data_preserved(sandbox, expected)
        return {
            "status": "passed",
            "mode": "simulated_lifecycle",
            "user_data_preserved": True,
        }


def write_diagnostic_report(report_dir: Path, payload: dict[str, Any]) -> Path:
    report_dir.mkdir(parents=True, exist_ok=True)
    ts = int(time.time())
    out = report_dir / f"release_verify_{payload.get('status', 'unknown')}_{ts}.json"
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="KotoDeck release acceptance verification gate (F12).")
    parser.add_argument("--sidecar", type=Path, default=DEFAULT_SIDECAR, help="Path to packaged Sidecar executable")
    parser.add_argument("--use-python-server", action="store_true", help="Run `python run_server.py` instead of binary")
    parser.add_argument("--installer", type=Path, default=None, help="Path to NSIS setup.exe for sandbox install test")
    parser.add_argument("--installer-glob", type=str, default="", help="Glob pattern to locate NSIS setup.exe")
    parser.add_argument("--report-dir", type=Path, default=DEFAULT_REPORT_DIR, help="Directory for diagnostic reports")
    parser.add_argument('--previous-installer', type=Path)
    parser.add_argument('--previous-version', default='')
    args = parser.parse_args(argv)

    installer_path: Path | None = args.installer
    if installer_path is None and args.installer_glob:
        matches = sorted(glob.glob(args.installer_glob))
        if len(matches) != 1:
            report = {
                "status": "failed",
                "failed_step": "locate_installer",
                "error": f"Expected exactly one installer matching glob: {args.installer_glob}",
            }
            rpath = write_diagnostic_report(args.report_dir, report)
            print(f"[FAIL] Release verification blocked. Diagnostic saved: {rpath}", file=sys.stderr)
            return 1
        installer_path = Path(matches[-1])

    results: dict[str, Any] = {
        "status": "running",
        "platform": platform.platform(),
        "python": platform.python_version(),
        "checks": {},
    }

    try:
        if args.use_python_server:
            cmd = [sys.executable, str(ROOT_DIR / "run_server.py")]
        else:
            sc = args.sidecar.resolve()
            if not sc.is_file() or sc.stat().st_size <= 0:
                raise RuntimeError(f"Real non-empty Sidecar binary not found at: {sc}")
            cmd = [str(sc)]

        results["checks"]["sidecar"] = verify_sidecar_lifecycle(cmd)
        if not args.use_python_server:
            from core.common import APP_VERSION
            if results['checks']['sidecar']['version'] != APP_VERSION:
                raise RuntimeError('Sidecar version differs from release')
        results['checks']['install_upgrade_uninstall'] = verify_installer_or_upgrade_flow(
            installer_path, args.previous_installer, args.previous_version,
            simulate=args.use_python_server and not installer_path,
        )
        results["status"] = "passed"
        print(f"[OK] Release acceptance verification passed: {json.dumps(results['checks'], ensure_ascii=False)}")
        return 0
    except Exception as exc:
        results["status"] = "failed"
        results["error"] = f"{type(exc).__name__}: {exc}"
        rpath = write_diagnostic_report(args.report_dir, results)
        print(f"[FAIL] Release acceptance blocked: {results['error']}", file=sys.stderr)
        print(f"       Diagnostic report preserved at: {rpath}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
