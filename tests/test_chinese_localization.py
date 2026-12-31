import hashlib
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from core.common import save_json
from core.library import chinese_migration
from core.library.chinese_localization import preview_translations, review_installation
from core.library.project import Project
from core.runtime.launch_service import launch_game_project
from core.translation.pipeline import upgrade_project_version
from adapters import get_adapter
from server.routes_project_media import handle_project_media_post
from server.routes_runtime_records import handle_project_runtime_records
from server.routes_translate import handle_project_translate_post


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

    def _recorded_bully(self):
        # ID and names from test_metadata_recorded_samples; layout from the Dec 30 report.
        # Script and runtime text are synthetic; the report established only the presence of loose scripts.
        self.project = Project("PC_My_Bully_is_My_Lover_18d2e8", projects_dir=self.projects)
        self.project.save_meta(name="My Bully is My Lover", original_title="My Bully is My Lover",
                               title_zh="我的爱人是霸凌女")
        game = self._renpy("【PC】My Bully is My Lover")
        tl = game / "game" / "tl" / "chinese"
        tl.mkdir(parents=True)
        for index in range(29):
            original = "Hello traveler." if index == 0 else f"Fixture line {index}."
            (tl / f"fixture_{index:02d}.rpy").write_text(
                f'# Generated translation\ntranslate chinese fixture_{index}:\n'
                f'    # "{original}"\n    "占位译文 {index}。"\n', encoding="utf-8"
            )
        install = self.project.add_or_update_installation(str(game), engine="renpy")
        return game, install

    def _review(self, install, **fields):
        handler = Mock()
        self.assertTrue(handle_project_media_post(handler, self.project, install["game_dir"], "chinese-localization", {
            "action": "review", "installation_id": install["id"], **fields,
        }))
        return handler._send_json.call_args.args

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

    def test_manual_tag_keeps_default_upgrade_and_launch_automation(self):
        old = self._renpy("Game v1.0")
        new = self._renpy("Game v2.0")
        old_inst = self.project.add_or_update_installation(str(old), engine="renpy")
        official = self.project.add_or_update_installation(str(new), engine="renpy", activate=False)
        review_installation(self.project, official["id"], source="official", has_chinese=True,
                            evidence="核验了该安装的发行说明和中文语言文件")
        self.assertFalse(self.project.stats()["chinese_localization"]["verified"])
        vault = str(self.root / "saves")
        with patch("core.translation.pipeline.run_auto_pipeline", return_value={"stages": {}}) as pipe:
            result = upgrade_project_version(self.project, str(new), {}, vault_dir=vault, migrate_saves=False)
        pipe.assert_called_once()
        self.assertTrue(pipe.call_args.kwargs["auto_mount"])
        self.assertIn("extract", result["pipeline"]["stages"])
        self.assertIn("Hello traveler.", self.project.extracted_sources())
        self.project.activate_installation(old_inst["id"])
        self.assertNotIn("manual_source", self.project.stats()["chinese_localization"])
        self.project.activate_installation(official["id"])
        self.assertEqual(self.project.stats()["chinese_localization"]["manual_source"], "official")
        with patch("core.translation.pipeline.run_auto_pipeline", return_value={"stages": {}}) as pipe:
            upgrade_project_version(self.project, str(new), {}, vault_dir=vault, migrate_saves=False,
                                    auto_translate=True, auto_mount=False)
        pipe.assert_called_once()
        self.assertFalse(pipe.call_args.kwargs["auto_mount"])
        exe = new / "Fixture.exe"
        exe.touch()
        self.project.save_meta(exe_path=str(exe))
        self.project.update_cache({"Hello traveler.": "你好，旅行者。"})
        manager = Mock()
        manager.launch.return_value = {"pid": 123}
        with patch("core.runtime.launch_service.install_hook_with_digest", return_value={}) as mount:
            response = launch_game_project(self.project, settings={}, process_manager=manager)
            self.assertTrue(response["auto_mounted"])
            mount.assert_called_once()
            response = launch_game_project(self.project, settings={"auto_mount_on_launch": False}, process_manager=manager)
            self.assertFalse(response["auto_mounted"])
            mount.assert_called_once()

    def test_recorded_bully_official_manual_extract_and_runtime_miss(self):
        game, install = self._recorded_bully()
        self.assertEqual(install["chinese_localization"]["source"], "unknown")
        self.assertIsNone(install["chinese_localization"]["has_chinese"])
        code, reviewed = self._review(install, manual_source="official", has_chinese=None,
                                      evidence="用户确认本安装为官中，仍有漏抓", expected_game_dir=str(game))
        self.assertEqual(code, 200)
        loc = reviewed["localization"]
        self.assertEqual((loc["manual_source"], loc["has_chinese"], loc["verified"]), ("official", None, False))
        self.assertEqual(reviewed["project"]["chinese_localization"], loc)
        self.assertEqual(reviewed["project"]["installations"][0]["chinese_localization"], loc)
        self.assertEqual((reviewed["project"]["last_extract_at"], reviewed["project"]["total_lines"]), (0, 0))
        self.assertTrue(chinese_migration.preview(self.projects)["projects"][0]["default_automation"])

        source_hashes = self._hashes(game)
        preview = preview_translations(self.project, install["id"], limit=2)
        self.assertEqual(len(preview["rows"]), 2)
        self.assertTrue(preview["has_more"])
        self.assertEqual(self.project.load_cache(), {})
        handler = Mock()
        self.assertTrue(handle_project_translate_post(
            handler, self.project, get_adapter("renpy"), str(game), "extract", {},
            load_settings_fn=dict, live_lock=None, live_recent=None, live_overrides=None,
        ))
        self.assertEqual(handler._send_json.call_args.args[0], 200)
        self.assertIn("Hello traveler.", self.project.extracted_sources())
        self.assertEqual(self._hashes(game), source_hashes)
        matched = next(row for row in preview_translations(self.project)["rows"] if row["src"] == "Hello traveler.")
        self.assertEqual(matched["cached"], matched["dst"])

        missing = "This fixture line only appeared at runtime."
        save_json(game / "game/nexttrans_missed.json", {missing: ""})
        handler.reset_mock()
        self.assertTrue(handle_project_runtime_records(
            handler, self.project, "runtime-observations", {"op": "refresh", "installation": install["id"]},
            load_settings_fn=dict,
        ))
        code, runtime = handler._send_json.call_args.args
        self.assertEqual((code, runtime["result"]["imported"]), (200, 1))
        row, = runtime["items"]
        self.assertEqual((row["text"], row["status"]), (missing, "missing_static"))
        handler.reset_mock()
        handle_project_runtime_records(
            handler, self.project, "runtime-observations",
            {"installation": install["id"], "confirm": missing, "source": row["source"], "region": row["region"]},
            load_settings_fn=dict,
        )
        self.assertEqual(handler._send_json.call_args.args[0], 200)
        self.assertIn(missing, self.project.extracted_sources())

    def test_recorded_bully_manual_sources_survive_recheck_and_clear_is_explicit(self):
        game, install = self._recorded_bully()
        other = self.project.add_or_update_installation(str(self._renpy("Other install")), engine="renpy", activate=False)
        other_loc = other["chinese_localization"]
        for source in ("official", "community", "machine", "unknown"):
            with self.subTest(source=source):
                payload = {"has_chinese": None} if source == "unknown" else {}
                status, result = self._review(install, manual_source=source, **payload)
                self.assertEqual(status, 200)
                loc = result["localization"]
                self.assertEqual(loc["manual_source"], source)
                self.assertEqual(loc["source"], "unknown")
                self.assertIsNone(loc["has_chinese"])
                self.assertFalse(loc["verified"])
                self.project = Project(self.project.id, projects_dir=self.projects)
                report = chinese_migration.preview(self.projects)["projects"][0]
                self.assertEqual(report["installations"][0]["after"], loc)
                self.assertTrue(report["default_automation"])
                self.assertEqual(self.project.stats()["chinese_localization"], loc)
        self.project.set_engine("generic")
        updated = self.project.add_or_update_installation(str(game), engine="renpy", version="1.0")
        self.assertEqual(updated["chinese_localization"]["manual_source"], "unknown")
        self.project.save_meta(translation_mode="official_zh")
        report = chinese_migration.preview(self.projects)
        applied = chinese_migration.apply(report["preview_token"], self.projects)
        self.assertEqual(applied["updated"], 1)
        self.assertEqual(self.project.stats()["chinese_localization"]["manual_source"], "unknown")
        status, result = self._review(install, manual_source=None)
        self.assertEqual(status, 200)
        auto = result["localization"]
        self.assertEqual((auto["source"], auto["has_chinese"], auto["verified"]), ("unknown", None, False))
        self.assertNotIn("manual_source", auto)
        self.assertEqual(result["project"]["installations"][1]["chinese_localization"], other_loc)
        self.assertEqual(chinese_migration.rollback(applied["migration_id"], self.projects)["conflicts"], 1)
        self.assertEqual(self.project.stats()["chinese_localization"], auto)

    def test_delayed_installation_write_cannot_clobber_or_resurrect_review(self):
        _, install = self._recorded_bully()
        before = self.project.get_installations()
        report = chinese_migration.preview(self.projects)
        self.assertEqual(self._review(install, manual_source="official")[0], 200)
        with self.assertRaisesRegex(ValueError, "预览已过期"):
            chinese_migration.apply(report["preview_token"], self.projects)
        self.project.save_meta(installations=before)
        self.assertEqual(self.project.stats()["chinese_localization"]["manual_source"], "official")
        stale_review = self.project.get_installations()
        self.assertEqual(self._review(install, manual_source=None)[0], 200)
        self.project.save_meta(installations=stale_review)
        self.assertNotIn("manual_source", self.project.stats()["chinese_localization"])

    def test_manual_tag_is_independent_of_old_presence_field(self):
        _, install = self._recorded_bully()
        for previous in (True, False, None):
            status, result = self._review(install, manual_source="official", has_chinese=previous)
            self.assertEqual(status, 200)
            self.assertEqual(result["localization"]["manual_source"], "official")
            self.assertIsNone(result["localization"]["has_chinese"])

    def test_manual_source_rejects_invalid_source_presence_and_stale_path(self):
        _, install = self._recorded_bully()
        original = Path(self.project.meta_path).read_bytes()
        for fields in ({"manual_source": "invalid"},
                       {"manual_source": "unknown", "has_chinese": 1}, {"manual_source": "unknown", "evidence": {}},
                       {"manual_source": None, "expected_game_dir": str(self.root / "stale")}):
            with self.subTest(fields=fields):
                self.assertEqual(self._review(install, **fields)[0], 400)
                self.assertEqual(Path(self.project.meta_path).read_bytes(), original)

    def test_real_my_bully_reference_pairs_fill_cache_after_extraction(self):
        source = os.environ.get("KOTODECK_MY_BULLY_SAMPLE")
        if not source:
            self.skipTest("set KOTODECK_MY_BULLY_SAMPLE to an authorized isolated copy")
        tl = Path(source) / "game" / "tl" / "chinese"
        if not tl.is_dir():
            self.skipTest("My Bully is My Lover Chinese scripts unavailable")
        game = self._renpy("My Bully test copy")
        shutil.copytree(tl, game / "game" / "tl" / "chinese", ignore=shutil.ignore_patterns("*.rpyc"))
        # Only the translation directory is copied, so add an exact match for the synthetic base script.
        (game / "game/tl/chinese/000_fixture.rpy").write_text(
            'translate chinese start_fixture:\n    # "Hello traveler."\n    "你好，旅行者。"\n', encoding="utf-8"
        )
        install = self.project.add_or_update_installation(str(game), engine="renpy")
        loc = self.project.stats()["chinese_localization"]
        self.assertEqual((loc["has_chinese"], loc["source"], loc["verified"]), (None, "unknown", False))
        self.assertEqual(loc, install["chinese_localization"])
        source_hashes = self._hashes(game)
        result = preview_translations(self.project)
        self.assertEqual(len(result["rows"]), 50)
        self.assertTrue(result["has_more"])
        self.assertFalse(any(row["cached"] for row in result["rows"]))
        get_adapter("renpy").extract(self.project, str(game))
        self.assertEqual(self.project.get_cached("Hello traveler."), "你好，旅行者。")
        first = result["rows"][0]
        self.project.update_cache({first["src"]: "手工核验"}, source="manual", status="locked")
        self.assertEqual(preview_translations(self.project)["rows"][0]["cached"], "手工核验")
        self.assertEqual(self._hashes(game), source_hashes)

    @staticmethod
    def _hashes(root):
        return {p.relative_to(root): hashlib.sha256(p.read_bytes()).hexdigest()
                for p in root.rglob("*") if p.is_file()}
