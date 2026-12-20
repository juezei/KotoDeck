"""Tests for F12 release acceptance gate (Sidecar lifecycle, port release, upgrade data retention, diagnostics)."""
from __future__ import annotations

import json
import socket
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import verify_release  # noqa: E402


class TestReleaseVerification(unittest.TestCase):
    def test_server_startup_heartbeat_port_release_and_upgrade_data_retention(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep_dir = Path(tmp) / "diag"
            rc = verify_release.main(["--use-python-server", "--report-dir", str(rep_dir)])
            self.assertEqual(rc, 0)
            # No failure diagnostic report should be created on success
            self.assertFalse(rep_dir.exists())

    @unittest.skipUnless(sys.platform == 'win32', 'NSIS gate runs on Windows')
    def test_noop_installer_and_missing_uninstaller_fail(self):
        from scripts import installed_app
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(verify_release.subprocess, 'run') as run:
            old, new = Path(tmp) / 'old.exe', Path(tmp) / 'new.exe'
            old.write_bytes(b'old')
            new.write_bytes(b'new')
            with self.assertRaisesRegex(RuntimeError, 'distinct older'):
                verify_release.verify_installer_or_upgrade_flow(new, new, '0.9.5')
            with self.assertRaisesRegex(RuntimeError, 'Missing installed file'):
                verify_release.verify_installer_or_upgrade_flow(new, old, '0.9.5')
            self.assertEqual(run.call_count, 1)
            for name in (installed_app.APP, installed_app.SERVER):
                (Path(tmp) / name).write_bytes(b'file')
            with self.assertRaisesRegex(RuntimeError, 'uninstall.exe'):
                installed_app.check_layout(Path(tmp), '0.9.5')
            (Path(tmp) / installed_app.UNINSTALL).write_bytes(b'file')
            with mock.patch.object(verify_release.subprocess, 'check_output', return_value='0.9.5'):
                with self.assertRaisesRegex(RuntimeError, 'Installed version'):
                    installed_app.check_layout(Path(tmp), '1.0.0')

    @unittest.skipUnless(sys.platform == 'win32', 'NSIS gate runs on Windows')
    def test_upgrade_requires_actual_removal(self):
        from core.common import APP_VERSION
        from scripts import installed_app as app
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp) / 'old.exe', Path(tmp) / 'new.exe'
            old.write_text('0.9.5')
            new.write_text(APP_VERSION)
            versions = []
            def install(cmd, **kwargs):
                if cmd[1] == '/S' and cmd[2].startswith('/D='):
                    folder = Path(cmd[2][3:])
                    version = Path(cmd[0]).read_text()
                    versions.append(version)
                    for name in (app.APP, app.SERVER, app.UNINSTALL):
                        (folder / name).write_text(version)
                # Uninstaller deliberately succeeds without removing anything.

            wait = app.wait_until
            with mock.patch.object(app.subprocess, 'run', side_effect=install), \
                 mock.patch.object(app.subprocess, 'check_output', side_effect=lambda *a, **kw: Path(kw['env']['KOTO_CHECK_EXE']).read_text()), \
                 mock.patch.object(app, 'verify_desktop') as desktop, \
                 mock.patch.object(app, 'wait_until', side_effect=lambda check, msg, _: wait(check, msg, 0)):
                with self.assertRaisesRegex(RuntimeError, 'Uninstall left'):
                    verify_release.verify_installer_or_upgrade_flow(new, old, 'v0.9.5')
                self.assertEqual(versions, ['0.9.5', APP_VERSION])
                desktop.assert_called_once()

    @unittest.skipUnless(sys.platform == 'win32', 'NSIS gate runs on Windows')
    def test_uninstall_leaving_internal_dir_fails(self):
        from core.common import APP_VERSION
        from scripts import installed_app as app
        with tempfile.TemporaryDirectory() as tmp:
            old, new = Path(tmp) / 'old.exe', Path(tmp) / 'new.exe'
            old.write_text('0.9.5')
            new.write_text(APP_VERSION)

            def fake_run(cmd, **kwargs):
                if len(cmd) >= 3 and cmd[1] == '/S' and cmd[2].startswith('/D='):
                    folder = Path(cmd[2][3:])
                    version = Path(cmd[0]).read_text()
                    for name in (app.APP, app.SERVER, app.UNINSTALL):
                        (folder / name).write_text(version)
                    internal = folder / app.INTERNAL_DIR
                    internal.mkdir(exist_ok=True)
                    (internal / 'python313.dll').write_bytes(b'dll')
                elif len(cmd) >= 3 and cmd[1] == '/S' and cmd[2].startswith('_?='):
                    folder = Path(cmd[2][3:])
                    for name in (app.APP, app.SERVER):
                        p = folder / name
                        if p.exists():
                            p.unlink()
                    # Intentionally leave _internal/python313.dll behind.

            wait = app.wait_until
            with mock.patch.object(app.subprocess, 'run', side_effect=fake_run), \
                 mock.patch.object(app.subprocess, 'check_output', side_effect=lambda *a, **kw: Path(kw['env']['KOTO_CHECK_EXE']).read_text()), \
                 mock.patch.object(app, 'verify_desktop') as desktop, \
                 mock.patch.object(app, 'wait_until', side_effect=lambda check, msg, _: wait(check, msg, 0)):
                with self.assertRaisesRegex(RuntimeError, 'Uninstall left'):
                    verify_release.verify_installer_or_upgrade_flow(new, old, 'v0.9.5')
                desktop.assert_called_once()

    def test_failure_preserves_diagnostic_report_and_blocks_release(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep_dir = Path(tmp) / "diag"
            empty_sidecar = Path(tmp) / "empty_sidecar.exe"
            empty_sidecar.write_bytes(b"")

            rc = verify_release.main(["--sidecar", str(empty_sidecar), "--report-dir", str(rep_dir)])
            self.assertEqual(rc, 1)

            reports = list(rep_dir.glob("release_verify_failed_*.json"))
            self.assertEqual(len(reports), 1)
            payload = json.loads(reports[0].read_text(encoding="utf-8"))
            self.assertEqual(payload["status"], "failed")
            self.assertIn("empty_sidecar.exe", payload["error"])

    def test_port_already_occupied_fails_fast_with_diagnostic(self):
        with tempfile.TemporaryDirectory() as tmp:
            rep_dir = Path(tmp) / "diag"
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.bind(("localhost", 0))
            sock.listen(1)
            occupied_port = sock.getsockname()[1]
            try:
                with self.assertRaises(RuntimeError) as ctx:
                    verify_release.verify_sidecar_lifecycle(
                        [sys.executable, str(ROOT / "run_server.py")],
                        host="localhost",
                        port=occupied_port,
                    )
                self.assertIn(str(occupied_port), str(ctx.exception))
            finally:
                sock.close()

    def test_user_data_preserved_allows_meta_schema_migration_and_rejects_corruption(self):
        from core.library.storage_migration import migrate_project_meta_file

        with tempfile.TemporaryDirectory() as tmp:
            sandbox = Path(tmp) / "KotoDeckApp"
            sandbox.mkdir()
            expected = verify_release._seed_user_data(sandbox)
            meta_file = sandbox / "projects" / "demo_work_123456" / "meta.json"

            # Normal schema v2 migration on startup reformats JSON and adds schema_version
            migrate_project_meta_file(str(meta_file))
            verify_release._assert_user_data_preserved(sandbox, expected)

            # Altering a user field must still fail
            bad = json.loads(meta_file.read_text(encoding="utf-8"))
            bad["title_zh"] = "被篡改"
            meta_file.write_text(json.dumps(bad, ensure_ascii=False), encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "meta.json"):
                verify_release._assert_user_data_preserved(sandbox, expected)

            # Invalid JSON must also fail
            meta_file.write_text("{broken", encoding="utf-8")
            with self.assertRaisesRegex(RuntimeError, "meta.json"):
                verify_release._assert_user_data_preserved(sandbox, expected)


if __name__ == "__main__":
    unittest.main()
