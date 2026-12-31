"""Small, local fixtures matching the December 31 comparison reports."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from adapters import get_adapter
from core.common import load_json, save_json
from core.library.chinese_detector import detect_bundled_chinese
from core.library.chinese_localization import classify, preview_translations, with_comparison
from core.library.project import Project


class ChinesePresenceTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.game = self.root / "game"
        self.game.mkdir()

    def write(self, name, text=""):
        file = self.game / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")

    def test_comparison_ignores_old_source_grades(self):
        legacy = {"source": "official", "verified": True, "has_chinese": True, "evidence": ["old"]}
        for existing, total, sealed, expected, presence in [
            (None, 0, False, "pending", None), (0, 0, False, "pending", None),
            (None, 12, False, "pending", None), (0, 0, True, "unknown", None),
            (0, 12, True, "unknown", None), (0, 12, False, "absent", False),
            (1, 12, False, "present", True), (1, 12, True, "present", True),
        ]:
            with self.subTest(existing=existing, total=total, sealed=sealed):
                result = with_comparison(legacy, existing, total, sealed=sealed)
                self.assertEqual(result["comparison_state"], expected)
                self.assertIs(result["has_chinese"], presence)
                self.assertNotIn("OCR", result["reason"])
                self.assertEqual(result["source"], "unknown")
                self.assertFalse(result["verified"])
                self.assertNotIn("manual_source", result)
        self.assertTrue(legacy["verified"])
        self.assertNotIn("comparison_state", legacy)
        self.assertEqual(with_comparison(None, 0, 2)["comparison_state"], "absent")

    def test_legacy_tag_survives_recheck_while_evidence_refreshes(self):
        legacy = dict(source="official", has_chinese=True, verified=True, reviewed=True, evidence=["手工备注"])
        old = dict(id="one", game_dir=str(self.game), engine="kirikiri", chinese_localization=legacy)
        self.write("Settings/Language.txt", "Schinese")
        current = classify(old, previous=old, refresh=True)
        self.assertEqual(current["manual_source"], "official")
        self.assertEqual(current["manual_evidence"], "手工备注")
        self.assertIn("Schinese", str(current["evidence"]))
        self.assertIsNone(current["has_chinese"])
        self.assertFalse(with_comparison(current, 0, 3)["has_chinese"])
        self.assertNotIn("manual_source", classify(dict(old, id="two"), previous=old))
        self.assertNotIn("manual_source", classify(dict(old, id="two"), previous=dict(old, chinese_localization=current)))

    def test_language_hints_do_not_predict_presence(self):
        # Paths and short keys from the control reports, with synthetic surrounding data.
        fixtures = [
            ("Sickly Days", "kirikiri", "Settings/Language.txt", "Schinese", "Schinese"),
            ("AV Director Life", "generic", "AVDirectorLife/Saved/UserConfig.json",
             '{"GameLanguage":"zh-Hans"}', "zh-Hans"),
            ("NTRサッカー", "unity", "Game_Data/StreamingAssets/aa/catalog.json",
             '{"m_InternalIds":["Assets/Dialogue/Chinese (Simplified) (zh).asset"]}', "catalog.json"),
            ("Ria game", "unity", "RIALIVE_Data/StreamingAssets/Content/text.json",
             '{"ui":[{"ja":"x","zhCN":"示例"}]}', "zhCN"),
            ("Fox Sex Farm", "unity", "Game_Data/StreamingAssets/Loc/menu.csv", 'id,en,"简体中文",ja', "简体中文"),
            ("Rebirth Pub", "unity", "Game_Data/StreamingAssets/LocalizeData/cn/menu.json", "{}", "/cn/"),
            ("YARISUTEMESUBUTA", "rpgmaker", "www/data_cn/Map001.json", "{}", "data_cn"),
            ("存在感薄い妹", "rpgmaker", "data/CN/Actors.json", "[]", "/CN/"),
            ("ORGY DICE", "unity", "ReadMe.txt", "簡体字モード", "簡体字モード"),
            ("Sexy Gamblers", "godot", "ContentPacks/Localization/locales/story_1.csv", "key,en,zh-TW,ko", "zh-TW"),
            ("Butterfly Soup", "renpy", "game/archive.rpa", "", "archive.rpa"),
            ("Traditional", "unity", "Game_Data/StreamingAssets/繁體中文.bundle", "", "繁體中文"),
            ("Taiwan", "unity", "Game_Data/StreamingAssets/tw/menu.json", "{}", "/tw/"),
        ]
        for index, (sample, engine, path, contents, clue) in enumerate(fixtures):
            with self.subTest(sample=sample):
                self.write(f"{index}/{path}", contents)
                result = detect_bundled_chinese(str(self.game / str(index)), engine)
                self.assertIn(clue, str(result["evidence"]))
                self.assertIsNone(result["has_chinese"])
                self.assertEqual(result["comparison_state"], "pending")
                self.assertEqual(result["source"], "unknown")

    def test_unrelated_media_and_malformed_csv_leave_presence_pending(self):
        self.write("Game_Data/StreamingAssets/Voices/zh-CN.bank")
        self.write("Game_Data/StreamingAssets/Loc/menu.csv", "id,en\rStart,简体中文")
        self.write("Game_Data/StreamingAssets/Loc/items.csv", "id,en\n" + "a" * 9000 + ",简体中文")
        self.write("BepInEx/Translation/zh/Text/nexttrans.txt", "Start=开始")
        result = detect_bundled_chinese(str(self.game), "unity")
        self.assertEqual(result["evidence"], [])
        self.assertIsNone(result["has_chinese"])

    def test_unity_dictionary_filename_is_never_a_machine_label(self):
        # 神彩の乙女 and NTRaholic use this same XUnity filename.
        path = "BepInEx/Translation/zh/Text/_AutoGeneratedTranslations.txt"
        self.write(path, "Start game=开始游戏")
        adapter = get_adapter("unity")
        with patch.object(adapter, "localization_preview", side_effect=AssertionError("full dictionary scan")):
            loc = detect_bundled_chinese(str(self.game), "unity")
        self.assertIn(path, str(loc["evidence"]))
        self.assertEqual(loc["source"], "unknown")
        proj = Project("xunity", projects_dir=self.root / "projects")
        proj.save_meta(game_dir=str(self.game), engine="unity")
        row, = preview_translations(proj)["rows"]
        self.assertEqual(row["dst"], "开始游戏")
        self.assertNotIn("machine", row)

    def test_unreal_dlc_manual_and_config_do_not_count_as_script(self):
        # 清掃員伝説EX had 119 unique lines from the DLC manual alone.
        (self.game / "Engine").mkdir()
        self.write("Game/Content/Paks/pack.utoc")
        self.write("Game/Content/DLC_0/README.txt", "DLC の説明です。")
        self.write("DLC_0/README.txt", "Please install the DLC first.")
        self.write("Game/Saved/UserConfig.json", '{"GameLanguage":"zh-Hans"}')
        self.write("Game/Config/Game.ini", "GameLanguage=Schinese")
        proj = Project("unreal", projects_dir=self.root / "projects")
        proj.save_meta(game_dir=str(self.game), engine="generic")
        result = get_adapter("generic").extract(proj, str(self.game))
        self.assertEqual(proj.extracted_sources(), ())
        self.assertTrue(result["coverage_summary"]["scan"]["sealed"])
        for clue in ("Unreal Engine", "pack.utoc", ".locres", "中文情况未知"):
            self.assertIn(clue, result["reason"])
        self.write("Game/Content/DLC_0/story.txt", "Open the door.")
        get_adapter("generic").extract(proj, str(self.game))
        self.assertEqual(proj.extracted_sources(), ("Open the door.",))

    def test_unreal_content_only_has_sealed_evidence_without_launcher(self):
        path = "Content/Localization/Game/zh-Hans/Game.locres"
        self.write(path)
        self.write("Content/DLC_0/ReadMe_JA.txt", "DLC 内容の説明")
        proj = Project("loose", projects_dir=self.root / "projects")
        proj.save_meta(game_dir=str(self.game), engine="generic")
        result = get_adapter("generic").extract(proj, str(self.game))
        scan = result["coverage_summary"]["scan"]
        self.assertTrue(scan["sealed"])
        self.assertEqual(scan["unreal_files"], [path])
        self.assertEqual(proj.extracted_sources(), ())

    def test_zixuan_asar_and_chromium_locale_are_not_a_translation_table(self):
        self.write("resources/app.asar")
        self.write("locales/zh-TW.pak")
        proj = Project("zixuan", projects_dir=self.root / "projects")
        proj.save_meta(game_dir=str(self.game), engine="generic")
        result = get_adapter("generic").extract(proj, str(self.game))
        self.assertTrue(result["sealed"])
        self.assertIn("app.asar", result["reason"])
        self.assertIn("中文情况未知", result["reason"])
        self.assertEqual(result["coverage_summary"]["total_positions"], 0)

    def test_generic_mtool_preserves_manual_cache_and_skips_unfilled_entries(self):
        save_json(self.game / "ManualTransFile.json", {"Start": "开始", "Open": "Open", "Close": ""})
        proj = Project("manual", projects_dir=self.root / "projects")
        proj.save_meta(game_dir=str(self.game), engine="generic")
        proj.update_cache({"Start": "启动"}, source="manual", status="locked")
        adapter = get_adapter("generic")
        adapter.extract(proj, str(self.game))
        entries = load_json(proj.contexts_path)["scenes"][0]["entries"]
        self.assertEqual([e["dst"] for e in entries], ["开始", "", ""])
        self.assertEqual(entries[0]["dst_source"], "mtool")
        self.assertEqual(proj.load_cache(), {"Start": "启动"})
        self.assertEqual(load_json(adapter.export_mtool(proj)["out"]), {"Start": "启动"})
        self.assertEqual(load_json(adapter.export_mtool(proj, include_empty=True)["out"]),
                         {"Start": "启动", "Open": "Open", "Close": "Close"})
