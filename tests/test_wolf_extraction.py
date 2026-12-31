"""Wolf 真实安装副本与报告边界样本，走引擎探测、文件扫描、项目持久化及估价。"""
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from adapters import detect_adapter
from core.library.project import Project
from core.translation.budget import estimate_project_translation
from core.translation.translator import translate_project


class WolfExtractionTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.game = Path(tmp) / "示例 Wolf"
        self.data = self.game / "Data"
        self.game.mkdir()
        self.proj = Project("wolf_test", projects_dir=str(Path(tmp) / "projects"))
        self.proj.save_meta(engine="wolf", game_dir=str(self.game))

    def write(self, name, text):
        path = self.data / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def extract(self, language):
        adapter = detect_adapter(str(self.game))
        self.assertEqual(adapter.name, "wolf")
        result = adapter.extract(self.proj, str(self.game), source_language=language)
        coverage = result["coverage"]["text"]
        accounted = ("scanned", "skipped_language", "skipped_size", "skipped_file_limit", "skipped_item_limit", "failed")
        self.assertEqual(sum(coverage[k] for k in accounted), coverage["total"])
        self.assertEqual(result["unique_sources"], len(self.proj.extracted_sources()))
        self.assertEqual(result["unique_sources"], sum(result[k] for k in (
            "existing_translations", "untranslated", "skipped_localized", "needs_review")))
        self.assertEqual(result["untranslated"], estimate_project_translation(self.proj, {})["missing_lines"])
        return result

    def test_language_aliases_and_backups_never_become_general_sources(self):
        (self.game / "Data.wolf").touch()
        folders = ["English", "English_backup", "Chinese_old", "Japanese.bak", "chs", "cht", "jpn", "eng", "kor"]
        for name in folders:
            self.write(name + "/a.txt", f"This is a sentence from {name}.")
        for language, names in [("ja", ["jpn"]), ("zh", ["chs", "cht"]), ("ko", ["kor"]),
                                ("en", ["English", "eng"]), ("unlocalized", [])]:
            with self.subTest(language=language):
                result = self.extract(language)
                self.assertEqual(result["source_counts"]["text"], 0)
                self.assertEqual(result["source_counts"]["localized"], len(names))
                self.assertEqual(set(self.proj.extracted_sources()), {f"This is a sentence from {s}." for s in names})
                if language == "zh":
                    self.assertEqual(result["skipped_localized"], 0)
                    self.assertEqual(result["untranslated"], 2)
        self.write("English (US)/a.txt", "Hello again!")
        self.write("DLC/English-US/b.txt", "A new story begins.")
        self.write("English/backup/ja_JP/c.txt", "Old copy here.")
        self.write("Englishman/d.txt", "General story here.")
        self.assertEqual(self.extract("en")["languages"]["en"]["ui_items"], 4)
        self.assertEqual(self.extract("unlocalized")["unique_sources"], 1)
        self.assertEqual(self.proj.extracted_sources(), ("General story here.",))

    def test_400_oversized_files_then_readable_file_and_real_limit(self):
        (self.game / "Data.wolf").touch()
        good = self.write("English/zzz_good.txt", "The last readable sentence.")
        for index in range(400):
            with (good.parent / f"a{index:03}.txt").open("wb") as stream:
                stream.truncate(2 * 1024 * 1024 + 1)
        result = self.extract("en")
        self.assertEqual(result["languages"]["en"], {"total": 401, "scanned": 1, "ui_items": 1})
        self.assertEqual(result["coverage"]["text"]["skipped_size"], 400)
        self.assertEqual(result["coverage"]["text"]["skipped_file_limit"], 0)
        self.assertTrue(result["truncated"])
        self.assertEqual(self.proj.extracted_sources(), ("The last readable sentence.",))
        for index in range(399):
            self.write(f"English/b{index:03}.txt", "Another sentence.")
        self.write("English/bad.json", "{")
        self.write("English/zzzz_end.txt", "Too late.")
        text = self.extract("en")["coverage"]["text"]
        self.assertEqual((text["scanned"], text["failed"], text["skipped_file_limit"]), (401, 1, 0))
        self.assertIn("The last readable sentence.", self.proj.extracted_sources())
        self.assertIn("Too late.", self.proj.extracted_sources())

    def test_backup_only_languages_do_not_affect_auto_or_missing_language(self):
        (self.game / "Data.wolf").touch()
        for name in ("English_backup", "Chinese_old", "Japanese.bak"):
            self.write(name + "/nested/a.txt", "This is an old translation.")
        self.write("English/a.txt", "Current sentence.")
        for language in ("ja", "zh", "unlocalized"):
            result = self.extract(language)
            self.assertEqual(result["effective_language"], "unlocalized")
            self.assertEqual(result["unique_sources"], 0)
            self.assertEqual(set(result["languages"]), {"en"})
        self.assertEqual(self.extract("auto")["effective_language"], "en")
        self.assertEqual(self.proj.extracted_sources(), ("Current sentence.",))

    def test_official_sample_multilingual_progress(self):
        root = Path(os.environ.get("TEMP", "")) / "wolf_official_sample/extracted_full/WOLF_RPG_Editor3/Data"
        if not (root / "MapData/SampleMapA.mps").is_file():
            self.skipTest("Wolf 3.739 官方示例不可用")
        shutil.copytree(root, self.data)
        baseline = self.extract("auto")
        self.assertEqual((baseline["scenes"], baseline["ui_items"], baseline["unique_sources"]), (67, 451, 686))
        self.assertEqual((baseline["duplicate_positions"], baseline["translation_total"]), (50, 686))
        baseline_translated = baseline["existing_translations"]
        items = json.loads(Path(self.proj.ui_path).read_bytes())["items"]
        self.assertEqual(len({item["text"] for item in items}), 414)
        self.assertEqual(len({item["position_id"] for item in items}), 451)
        self.assertEqual(len({(item["file"], item["source"]["offset"]) for item in items}), 451)
        self.assertEqual(sum(item["source"]["duplicate"] for item in items), 37)
        self.assertEqual((baseline["dialogue_count"], baseline["choice_count"]), (244, 41))
        self.assertEqual((baseline["source_counts"]["map"], baseline["source_counts"]["common_event"]), (222, 63))
        summary = baseline["coverage_summary"]
        self.assertEqual(summary["gaps"], [])
        self.assertEqual(summary["unknown_speaker"], 220)
        self.assertEqual(summary["by_speaker"], {
            "name:夕一": 5, "name:ウルファール": 13, "name:P・G・エディ": 5, "name:神天使トラ娘タイガ": 1,
        })
        self.write("general.txt", "Shared story sentence.\nA general sentence.")
        for name in ["Japanese", "English", "Chinese", "Korean"]:
            self.write(f"{name}/a.txt", f"Shared story sentence.\nWelcome to {name}.\nFarewell from {name}.")
        for language in ("auto", "ja", "en", "ko", "zh"):
            result = self.extract(language)
            stats = self.proj.stats()
            self.assertEqual((stats["total_unique"], stats["translated"]), (690, baseline_translated))
            self.assertEqual((stats["missing"], result["translation_total"]), (690 - baseline_translated, 690))
        self.proj.update_cache({"Welcome to Chinese.": "你好", "Shared story sentence.": "共同剧情"})
        stats = self.proj.stats()
        self.assertEqual((stats["translated"], stats["missing"]), (baseline_translated + 2, 688 - baseline_translated))
        summary = stats["wolf_summary"]
        self.assertEqual((summary["translation_covered"], summary["translation_total"]), (baseline_translated + 2, 690))
        self.assertEqual(self.extract("unlocalized")["unique_sources"], 688)

    def test_legacy_snapshot_without_summary_uses_directory_not_cache_size(self):
        Path(self.proj.contexts_path).write_text(json.dumps({"engine": "Wolf RPG Editor", "scenes": []}))
        items = [{"type": "wolf_text", "file": r"Data\chs\lines.txt", "text": "仅供核对"}]
        Path(self.proj.ui_path).write_text(json.dumps({"items": items}))
        self.proj.update_cache({"Another game": "别的游戏"})
        stats = self.proj.stats()
        self.assertEqual((stats["total_unique"], stats["translated"], stats["missing"]), (1, 0, 0))
        self.assertEqual(translate_project(self.proj, {})["total_items"], 0)

    def test_review_only_cache_and_invalid_translations_never_inflate_progress(self):
        (self.game / "Data.wolf").touch()
        self.write("Chinese/lines.txt", "核对文本")
        self.write("story.txt", r"Welcome back, \v[1]!")
        self.proj.update_cache({"核对文本": "已有中文", r"Welcome back, \v[1]!": "缺少控制符"})
        result = self.extract("zh")
        self.assertEqual(result["needs_review"], 1)
        self.assertEqual((result["translation_total"], result["translation_covered"]), (2, 1))
        self.proj.update_cache({r"Welcome back, \v[1]!": r"欢迎回来，\v[1]！"})
        stats = self.proj.stats()
        self.assertEqual((stats["translated"], stats["missing"]), (2, 0))
        summary = stats["wolf_summary"]
        self.assertEqual((summary["translation_total"], summary["translation_covered"]), (2, 2))
        self.assertEqual(translate_project(self.proj, {})["reused"], 2)

    def test_failed_or_truncated_scan_protects_previous_language_snapshot(self):
        (self.game / "Data.wolf").touch()
        self.write("Japanese/lines.txt", "旅を始めましょう。")
        self.extract("ja")
        adapter = detect_adapter(str(self.game))
        for file in ("broken.json", "large.txt"):
            path = self.write(file, "{")
            if file.endswith(".txt"):
                with path.open("wb") as stream:
                    stream.truncate(2 * 1024 * 1024 + 1)
            result = adapter.extract(self.proj, str(self.game), source_language="unlocalized")
            self.assertTrue(result["retained"])
            self.assertNotIn("empty_confirmation", result)
            self.assertEqual(self.proj.extracted_sources(), ("旅を始めましょう。",))
            with self.assertRaisesRegex(ValueError, "已保留"):
                translate_project(self.proj, {})
            path.unlink()

    def test_real_packaged_game(self):
        root = os.environ.get("KOTODECK_REAL_SAMPLES")
        samples = Path(root) if root else next(Path("D:/download").glob("KotoDeck*"), Path("D:/download/KotoDeckTests"))
        archive = samples / "wolf-madfather/Data.wolf"
        if not archive.is_file():
            self.skipTest("Mad Father 封包样本不可用")
        shutil.copyfile(archive, self.game / "Data.wolf")
        for language in ("auto", "ja", "en", "ko", "zh", "unlocalized"):
            result = self.extract(language)
            self.assertEqual((result["wolf_archives"], result["unique_sources"]), (1, 0))
            self.assertIn("OCR", result["reason"])

    @unittest.skipUnless(os.environ.get("KOTODECK_WOLF_W1"), "需指定 W1 授权样本目录")
    def test_real_multilingual_game(self):
        data = Path(os.environ["KOTODECK_WOLF_W1"]) / "Data"
        for item in data.rglob("*"):
            if item.suffix.lower() in (".txt", ".json", ".wolf") and item.is_file():
                target = self.data / item.relative_to(data)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(item, target)
        for language in ("auto", "en", "zh"):
            result = self.extract(language)
            self.assertEqual(result["coverage"]["text"]["total"], 32308)
            self.assertEqual(result["wolf_archives"], 11)
            self.assertGreater(result["languages"]["zh"]["scanned"], 9000)
            self.assertGreater(result["builtin_count"], 534)
            self.assertGreater(result["scenes"], 400)
            self.assertEqual(self.proj.stats()["missing"], result["untranslated"])
