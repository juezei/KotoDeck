"""Unit tests for F13 compatibility matrix validation, Markdown rendering, and external copy smoke verification."""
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

import compat_matrix  # noqa: E402


class TestCompatibilityMatrix(unittest.TestCase):
    def test_validate_untested_and_verified_records_and_render_markdown(self):
        records = [
            {
                "id": "renpy_sample_1",
                "game_title": "Sample VN A",
                "engine": "renpy",
                "engine_version": "8.2.1",
                "kotodeck_version": "0.10.0-beta.3",
                "plugin_env": "builtin_loader",
                "tested_date": "待验证",
                "display_status": "待验证",
                "save_load_status": "待验证",
                "unmount_status": "待验证",
                "notes": "Pending real window check",
            },
            {
                "id": "rpgm_sample_2",
                "game_title": "Sample RPG B",
                "engine": "rpgmaker",
                "engine_version": "MZ 1.8.0",
                "kotodeck_version": "0.10.0-beta.3",
                "plugin_env": "NextTransLoader.js",
                "tested_date": "2026-12-16",
                "display_status": "通过",
                "save_load_status": "通过",
                "unmount_status": "通过",
                "notes": "Verified on external copy",
            },
        ]
        self.assertEqual(compat_matrix.validate_matrix_records(records), [])

        md = compat_matrix.render_matrix_markdown(records)
        self.assertIn("| Sample VN A | `renpy` (8.2.1) |", md)
        self.assertIn("| 待验证 | 待验证 | 待验证 | 待验证 |", md)
        self.assertIn("| Sample RPG B | `rpgmaker` (MZ 1.8.0) | 0.10.0-beta.3 | NextTransLoader.js | 2026-12-16 | 通过 |", md)

    def test_invalid_matrix_records_rejected(self):
        bad_records = [
            # Verified status with '待验证' date -> invalid
            {
                "id": "bad_1",
                "game_title": "Game 1",
                "engine": "unity",
                "engine_version": "2022.3",
                "kotodeck_version": "0.10.0-beta.3",
                "plugin_env": "BepInEx 5",
                "tested_date": "待验证",
                "display_status": "通过",
                "save_load_status": "待验证",
                "unmount_status": "待验证",
                "notes": "missing date",
            },
            # Untested statuses with real date -> invalid
            {
                "id": "bad_2",
                "game_title": "Game 2",
                "engine": "tyrano",
                "engine_version": "V5",
                "kotodeck_version": "0.10.0-beta.3",
                "plugin_env": "loader",
                "tested_date": "2026-12-16",
                "display_status": "待验证",
                "save_load_status": "待验证",
                "unmount_status": "待验证",
                "notes": "date set while all pending",
            },
            # Invalid engine & status value
            {
                "id": "bad_3",
                "game_title": "Game 3",
                "engine": "unreal",
                "engine_version": "5.3",
                "kotodeck_version": "0.10.0-beta.3",
                "plugin_env": "none",
                "tested_date": "待验证",
                "display_status": "完美",
                "save_load_status": "待验证",
                "unmount_status": "待验证",
                "notes": "unsupported",
            },
        ]
        errs = compat_matrix.validate_matrix_records(bad_records)
        joined = "\n".join(errs)
        self.assertIn("bad_1", joined)
        self.assertIn("tested_date must be YYYY-MM-DD", joined)
        self.assertIn("bad_2", joined)
        self.assertIn("must set tested_date='待验证'", joined)
        self.assertIn("bad_3", joined)
        self.assertIn("unsupported engine", joined)

    def test_verify_external_game_copy_rejects_in_repo_and_preserves_original_copy(self):
        # 1. Path inside repo must be rejected
        with self.assertRaises(ValueError):
            compat_matrix.verify_external_game_copy(ROOT / "tests")

        # 2. External minimal Ren'Py game copy -> smoke tested in sandbox without touching source
        with tempfile.TemporaryDirectory() as tmp:
            ext_game = Path(tmp) / "AuthorizedRenpyGame"
            game_sub = ext_game / "game"
            game_sub.mkdir(parents=True)
            rpy = game_sub / "script.rpy"
            rpy.write_text('label start:\n    "Hello world"\n    return\n', encoding="utf-8")

            res = compat_matrix.verify_external_game_copy(ext_game, expected_engine="renpy")
            self.assertEqual(res["engine"], "renpy")
            self.assertEqual(res["unmount_status"], "通过")
            self.assertEqual(res["display_status"], "待验证")
            self.assertEqual(res["save_load_status"], "待验证")
            # Original external folder must remain completely untouched
            self.assertEqual([p.name for p in game_sub.iterdir()], ["script.rpy"])

            # CLI validation roundtrip
            matrix_file = Path(tmp) / "matrix.json"
            matrix_file.write_text(
                json.dumps(
                    [
                        {
                            "id": "ext_renpy",
                            "game_title": res["game_title"],
                            "engine": res["engine"],
                            "engine_version": "8.x",
                            "kotodeck_version": res["kotodeck_version"],
                            "plugin_env": "builtin",
                            "tested_date": res["tested_date"],
                            "display_status": res["display_status"],
                            "save_load_status": res["save_load_status"],
                            "unmount_status": res["unmount_status"],
                            "notes": "Sandbox unmount verified",
                        }
                    ],
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            self.assertEqual(compat_matrix.main(["--matrix-json", str(matrix_file)]), 0)


if __name__ == "__main__":
    unittest.main()
