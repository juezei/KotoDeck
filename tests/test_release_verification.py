"""Tests for F12 release acceptance gate (Sidecar lifecycle, port release, upgrade data retention, diagnostics)."""
from __future__ import annotations

import json
import socket
import sys
import tempfile
import unittest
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


if __name__ == "__main__":
    unittest.main()
