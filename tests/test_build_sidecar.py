"""Keep the generated PyInstaller specification with the build outputs."""

import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import build_exe


class SidecarBuildTests(unittest.TestCase):
    def test_spec_lives_under_build_with_unchanged_bundle_layout(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binaries = root / "desktop" / "src-tauri" / "binaries"
            ext = ".exe" if os.name == "nt" else ""
            dist = root / "dist" / "kotodeck-server"
            (dist / "_internal").mkdir(parents=True)
            (dist / f"kotodeck-server{ext}").write_bytes(b"sidecar")
            (dist / "_internal" / "dependency.dat").write_bytes(b"dependency")

            with (
                patch.object(build_exe, "ROOT", str(root)),
                patch.object(build_exe, "BINARIES_DIR", str(binaries)),
                patch.object(build_exe, "detect_target_triple", return_value="test-target"),
                patch.object(build_exe.subprocess, "run") as run,
            ):
                result = Path(build_exe.build_sidecar(console=True))

            cargo, pyinstaller = run.call_args_list
            self.assertEqual(cargo.args[0][0], "cargo")
            self.assertTrue(pyinstaller.kwargs["check"])
            self.assertEqual(pyinstaller.kwargs["cwd"], str(root))
            arguments = pyinstaller.args[0]
            self.assertEqual(Path(arguments[arguments.index("--specpath") + 1]), root / "build" / "specs")
            self.assertEqual(Path(arguments[-1]), root / "run_server.py")
            self.assertEqual(result, binaries / f"kotodeck-server-test-target{ext}")
            self.assertEqual(result.read_bytes(), b"sidecar")
            self.assertEqual((binaries / "_internal" / "dependency.dat").read_bytes(), b"dependency")
