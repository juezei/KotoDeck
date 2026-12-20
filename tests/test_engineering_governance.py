"""Unit tests for F3 engineering governance checks (file sizes & architecture boundaries)."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = ROOT / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import check_architecture  # noqa: E402
import check_file_sizes  # noqa: E402


def _write(base: Path, rel: str, content: str) -> Path:
    p = base / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return p


class TestFileSizeGovernance(unittest.TestCase):
    def _make_baseline(self, root: Path, legacy: dict[str, int] | None = None, exceptions: list | None = None) -> Path:
        cfg = {
            "warn_lines": 400,
            "max_lines": 500,
            "scope_dirs": ["core", "server", "adapters", "desktop/src", "desktop/src-tauri/src"],
            "extensions": [".py", ".ts", ".vue", ".rs"],
            "legacy_baselines": legacy or {},
            "exceptions": exceptions or [],
        }
        bp = root / "scripts" / "file_size_baseline.json"
        _write(root, "scripts/file_size_baseline.json", json.dumps(cfg, indent=2))
        return bp

    def test_valid_and_warning_and_new_over_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root, "core/ok.py", "x = 1\n" * 100)
            _write(root, "core/warn.py", "x = 1\n" * 420)
            bp = self._make_baseline(root)

            errors, warnings, total = check_file_sizes.check_file_sizes(root, bp)
            self.assertEqual(total, 2)
            self.assertEqual(errors, [])
            self.assertTrue(any("[WARN] core/warn.py: 420 lines" in w for w in warnings))

            _write(root, "core/too_big.py", "x = 1\n" * 505)
            errors, _, _ = check_file_sizes.check_file_sizes(root, bp)
            self.assertEqual(len(errors), 1)
            self.assertIn("SIZE-001", errors[0])
            self.assertIn("core/too_big.py:1", errors[0])

    def test_legacy_baseline_exact_growth_and_shrink_ratchet(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bp = self._make_baseline(root, legacy={"core/legacy.py": 600})

            # Exact match passes with legacy notice
            _write(root, "core/legacy.py", "x = 1\n" * 600)
            errors, warnings, _ = check_file_sizes.check_file_sizes(root, bp)
            self.assertEqual(errors, [])
            self.assertTrue(any("[LEGACY] core/legacy.py: 600/600" in w for w in warnings))

            # Growth fails SIZE-002
            _write(root, "core/legacy.py", "x = 1\n" * 605)
            errors, _, _ = check_file_sizes.check_file_sizes(root, bp)
            self.assertEqual(len(errors), 1)
            self.assertIn("SIZE-002", errors[0])
            self.assertIn("605 lines exceeds legacy baseline 600", errors[0])

            # Shrink (still > 500) fails SIZE-003 to enforce manual ratchet
            _write(root, "core/legacy.py", "x = 1\n" * 580)
            errors, _, _ = check_file_sizes.check_file_sizes(root, bp)
            self.assertEqual(len(errors), 1)
            self.assertIn("SIZE-003", errors[0])
            self.assertIn("from 600 to 580", errors[0])

            # Shrink to <= 500 fails SIZE-003 asking to remove from legacy_baselines
            _write(root, "core/legacy.py", "x = 1\n" * 450)
            errors, _, _ = check_file_sizes.check_file_sizes(root, bp)
            self.assertEqual(len(errors), 1)
            self.assertIn("SIZE-003", errors[0])
            self.assertIn("Remove 'core/legacy.py'", errors[0])

    def test_documented_exception_vs_invalid_exception(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root, "core/generated.py", "x = 1\n" * 550)

            bp_bad = self._make_baseline(root, exceptions=[{"path": "core/generated.py", "reason": ""}])
            errors, _, _ = check_file_sizes.check_file_sizes(root, bp_bad)
            self.assertTrue(any("SIZE-004" in e for e in errors))

            bp_ok = self._make_baseline(
                root,
                exceptions=[
                    {
                        "path": "core/generated.py",
                        "reason": "Auto-generated lookup table",
                        "review_condition": "Re-evaluate if table generator changes",
                    }
                ],
            )
            errors, warnings, _ = check_file_sizes.check_file_sizes(root, bp_ok)
            self.assertEqual(errors, [])
            self.assertTrue(any("[EXEMPT] core/generated.py" in w for w in warnings))


class TestArchitectureGovernance(unittest.TestCase):
    def test_registry_subpackage_imports(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root, 'core/bad.py', 'from adapters import get_adapter, renpy as rp')
            _write(root, 'adapters/unity/bad.py', 'from adapters import rpgmaker')
            _write(root, 'core/good.py', 'from adapters import get_adapter, detect_adapter')
            errors, _, _ = check_architecture.check_architecture(root)
            self.assertEqual(len(errors), 2, errors)
            self.assertIn('ARCH-003', str(errors))
            self.assertIn('ARCH-004', str(errors))

    def test_valid_dependencies_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root, "core/common.py", "VERSION = '1'\n")
            _write(root, "core/translation/pipeline.py", "import adapters\nfrom adapters.base import GameAdapter\n")
            _write(root, "adapters/base.py", "class GameAdapter: pass\n")
            _write(root, "adapters/tyrano/adapter.py", "from adapters.base import GameAdapter\nfrom . import helper\n")
            _write(root, "adapters/tyrano/helper.py", "X = 1\n")
            _write(root, "server/routes.py", "from core.translation import pipeline\nimport adapters\n")

            errors, notes, scanned = check_architecture.check_architecture(root)
            self.assertEqual(scanned, 6)
            self.assertEqual(errors, [])
            self.assertEqual(notes, [])

    def test_forbidden_absolute_and_relative_imports_detected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # ARCH-001: core -> server (relative)
            _write(root, "core/translation/bad_core.py", "from ...server import tasks\n")
            # ARCH-002: adapter -> server (absolute)
            _write(root, "adapters/renpy/bad_adapter.py", "import server.app\n")
            # ARCH-003: adapter cross-engine (relative)
            _write(root, "adapters/tyrano/bad_cross.py", "from ..renpy import adapter\n")
            # ARCH-004: new core -> adapter internal
            _write(root, "core/library/bad_internal.py", "from adapters.unity import adapter\n")
            # Dynamic import note
            _write(root, "core/dyn.py", "import importlib\nimportlib.import_module('json')\n")

            errors, notes, _ = check_architecture.check_architecture(root)
            joined = "\n".join(errors)
            self.assertIn("ARCH-001", joined)
            self.assertIn("core/translation/bad_core.py:1", joined)
            self.assertIn("relative import", joined)

            self.assertIn("ARCH-002", joined)
            self.assertIn("adapters/renpy/bad_adapter.py:1", joined)

            self.assertIn("ARCH-003", joined)
            self.assertIn("adapters/tyrano/bad_cross.py:1", joined)

            self.assertIn("ARCH-004", joined)
            self.assertIn("core/library/bad_internal.py:1", joined)

            self.assertEqual(len(notes), 1)
            self.assertIn("core/dyn.py:2", notes[0])


class TestDataDirIsolation(unittest.TestCase):
    def test_kotodeck_projects_dir_env_overrides_default_in_subprocess(self):
        import os
        import subprocess

        with tempfile.TemporaryDirectory() as tmp:
            isolated = Path(tmp) / "isolated_projects"
            env = dict(os.environ)
            env["KOTODECK_PROJECTS_DIR"] = str(isolated)
            code = (
                "import json, core.common as c, core.library.catalog as cat, "
                "core.library.saves as sav, server.settings_store as st; "
                "print(json.dumps({"
                "'projects': c.PROJECTS_DIR, "
                "'catalog': cat.default_catalog_path(), "
                "'vault': sav.DEFAULT_VAULT_DIR, "
                "'settings': st.SETTINGS_PATH"
                "}))"
            )
            out = subprocess.check_output(
                [sys.executable, "-c", code],
                cwd=str(ROOT),
                env=env,
                text=True,
                encoding="utf-8",
            )
            data = json.loads(out)
            self.assertEqual(Path(data["projects"]).resolve(), isolated.resolve())
            self.assertTrue(Path(data["catalog"]).resolve().is_relative_to(isolated.resolve()))
            self.assertTrue(Path(data["vault"]).resolve().is_relative_to(isolated.resolve()))
            self.assertTrue(Path(data["settings"]).resolve().is_relative_to(isolated.resolve()))


if __name__ == "__main__":
    unittest.main()
