import hashlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core.common import save_json
from core.library import chinese_migration
from core.library.chinese_localization import preview_translations, review_installation
from core.library.project import Project
from core.translation.pipeline import upgrade_project_version
from adapters import get_adapter


class ChineseLocalizationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.projects = self.root / "projects"
        self.project = Project("language_test", projects_dir=self.projects)

    def _renpy(self, name):
        root = self.root / name
        game = root / "game"
        game.mkdir(parents=True)
        (game / "script.rpy").write_text('label start:\n    "Hello traveler."\n', encoding="utf-8")
        return root

    def test_migration_preview_rejects_stale_token_and_rolls_back_only_its_fields(self):
        game = self._renpy("Edition [official Chinese]")
        legacy = {"id": self.project.id, "game_dir": str(game), "engine": "renpy", "translation_mode": "official_zh"}
        save_json(self.project.meta_path, legacy)
        original = Path(self.project.meta_path).read_bytes()
        report = chinese_migration.preview(self.projects)
        self.assertEqual(Path(self.project.meta_path).read_bytes(), original)
        self.assertFalse(Path(self.project.cache_db_path).exists())
        self.assertEqual(report["legacy_official_count"], 1)
        self.assertFalse(report["projects"][0]["installations"][0]["after"]["verified"])
        self.assertIn(self.project.id, report["review_project_ids"])
        with self.assertRaises(ValueError):
            chinese_migration.apply("stale", self.projects)
        applied = chinese_migration.apply(report["preview_token"], self.projects)
        self.assertEqual(applied["updated"], 1)
        self.assertEqual(self.project.meta["translation_mode"], "auto")
        save_json(self.project.meta_path, {**self.project.meta, "note": "later edit"})
        rolled = chinese_migration.rollback(applied["migration_id"], self.projects)
        self.assertEqual(rolled["updated"], 1)
        self.assertEqual(self.project.meta, {**legacy, "note": "later edit"})

    def test_verified_installation_disables_only_upgrade_automation(self):
        old = self._renpy("Game v1.0")
        new = self._renpy("Game v2.0")
        old_inst = self.project.add_or_update_installation(str(old), engine="renpy")
        official = self.project.add_or_update_installation(str(new), engine="renpy", activate=False)
        review_installation(self.project, official["id"], source="official", has_chinese=True,
                            evidence="核验了该安装的发行说明和中文语言文件")
        self.assertFalse(self.project.stats()["chinese_localization"]["verified"])
        result = upgrade_project_version(self.project, str(new), {}, migrate_saves=False)
        self.assertEqual(result["pipeline"]["stages"], {})
        self.assertTrue(self.project.stats()["chinese_localization"]["verified"])
        adapter = get_adapter("renpy")
        self.assertFalse(Path(self.project.contexts_path).exists())
        adapter.extract(self.project, str(new))
        self.assertIn("Hello traveler.", self.project.extracted_sources())
        self.project.activate_installation(old_inst["id"])
        self.assertFalse(self.project.stats()["chinese_localization"]["verified"])
        self.project.activate_installation(official["id"])
        self.assertEqual(self.project.stats()["chinese_localization"]["source"], "official")
        with patch("core.translation.pipeline.run_auto_pipeline", return_value={"stages": {}}) as pipe:
            upgrade_project_version(self.project, str(new), {}, migrate_saves=False,
                                    auto_translate=True, auto_mount=False)
        pipe.assert_called_once()

    def test_real_my_bully_reference_pairs_do_not_change_cache_or_game(self):
        source = Path(os.environ.get("KOTODECK_MY_BULLY_SAMPLE") or
                      "D:/Telegram Desktop/My Bully is My Lover/【PC】My Bully is My Lover")
        tl = source / "game" / "tl" / "chinese"
        if not tl.is_dir():
            self.skipTest("My Bully is My Lover Chinese scripts unavailable")
        game = self._renpy("My Bully test copy")
        shutil.copytree(tl, game / "game" / "tl" / "chinese", ignore=shutil.ignore_patterns("*.rpyc"))
        install = self.project.add_or_update_installation(str(game), engine="renpy")
        loc = self.project.stats()["chinese_localization"]
        self.assertEqual((loc["has_chinese"], loc["source"], loc["verified"]), (True, "unknown", False))
        self.assertEqual(loc, install["chinese_localization"])
        source_hashes = self._hashes(game)
        result = preview_translations(self.project)
        self.assertEqual(len(result["rows"]), 50)
        self.assertTrue(result["has_more"])
        self.assertFalse(any(row["cached"] for row in result["rows"]))
        get_adapter("renpy").extract(self.project, str(game))
        self.assertFalse(any(row["cached"] for row in preview_translations(self.project)["rows"]))
        first = result["rows"][0]
        self.project.update_cache({first["src"]: "手工核验"}, source="manual", status="locked")
        self.assertEqual(preview_translations(self.project)["rows"][0]["cached"], "手工核验")
        self.assertEqual(self._hashes(game), source_hashes)

    @staticmethod
    def _hashes(root):
        return {p.relative_to(root): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in root.rglob("*") if p.is_file()}
