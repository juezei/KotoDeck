"""Wolf RPG Editor 适配器单测：识别、词典桥接、离线来源及覆盖审计。"""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from adapters import detect_adapter
from adapters.wolf.adapter import WolfAdapter
from core.common import validate
from core.library.export_counts import export_mtool


class _FakeProj:
    def __init__(self, root: str):
        self.dir = root
        self.glossary_path = os.path.join(root, "glossary.json")
        self.contexts_path = os.path.join(root, "contexts.json")
        self.ui_path = os.path.join(root, "ui.json")
        self.audit_path = os.path.join(root, "audit.json")
        self.mtool_path = os.path.join(root, "ManualTransFile.json")
        self.cache = {}

    def load_cache(self, exclude_sources=()):
        return dict(self.cache)

    def save_cache(self, cache):
        self.cache = dict(cache)


class TestWolfAdapter(unittest.TestCase):
    def test_detect_and_extract_mtool_and_plain_data(self):
        with tempfile.TemporaryDirectory() as td:
            gdir = os.path.join(td, "game")
            pdir = os.path.join(td, "proj")
            os.makedirs(os.path.join(gdir, "Data", "BasicData"))
            os.makedirs(pdir)

            with open(os.path.join(gdir, "Data", "BasicData", "Game.dat"), "wb") as f:
                f.write(b"\x00WOLF")
            with open(os.path.join(gdir, "ManualTransFile.json"), "w", encoding="utf-8") as f:
                json.dump({
                    "MTool_Meta_DO_NOT_REMOVE": "v1",
                    "Start the journey": "开始旅程",
                    "Secret door ahead": "",
                }, f, ensure_ascii=False)
            with open(os.path.join(gdir, "Data", "dialogue.txt"), "w", encoding="utf-8") as f:
                f.write("// header\nWelcome to Wolf Village!\n12345\n")

            ad = detect_adapter(gdir)
            self.assertIsInstance(ad, WolfAdapter)

            proj = _FakeProj(pdir)
            res = ad.extract(proj, gdir)
            self.assertEqual(res["imported_existing"], 1)
            self.assertEqual(res["source_counts"]["mtool"], 2)
            self.assertEqual(res["source_counts"]["text"], 1)
            self.assertIn("MTool", res["reason"])
            self.assertIn("未解析出剧情场景", res["reason"])
            self.assertEqual(proj.cache.get("Start the journey"), "开始旅程")
            self.assertEqual(res["failed_count"], 0)

            with open(proj.ui_path, "r", encoding="utf-8") as f:
                ui_texts = {it["text"] for it in json.load(f)["items"]}
            self.assertIn("Start the journey", ui_texts)
            self.assertIn("Secret door ahead", ui_texts)
            self.assertIn("Welcome to Wolf Village!", ui_texts)
            self.assertNotIn("MTool_Meta_DO_NOT_REMOVE", ui_texts)

    def test_wolf_archive_only_records_audit(self):
        with tempfile.TemporaryDirectory() as td:
            gdir = os.path.join(td, "game")
            pdir = os.path.join(td, "proj")
            os.makedirs(gdir)
            os.makedirs(pdir)
            with open(os.path.join(gdir, "Data.wolf"), "wb") as f:
                f.write(b"DX\x06\x00")

            ad = detect_adapter(gdir)
            self.assertIsInstance(ad, WolfAdapter)

            proj = _FakeProj(pdir)
            res = ad.extract(proj, gdir)
            self.assertEqual(res["wolf_archives"], 1)
            self.assertIn("仅检测到 .wolf 封包", res["reason"])
            self.assertIn("Data.wolf", res["reason"])
            self.assertIn("OCR", res["reason"])
            self.assertNotIn("加密", res["reason"])
            self.assertEqual(res["failed_count"], 1)
            with open(proj.audit_path, "r", encoding="utf-8") as f:
                audit = json.load(f)
            self.assertIsNone(audit["missed_count"])
            self.assertTrue(audit["audit_note"])
            self.assertEqual(len(audit["failed_files"]), 1)
            self.assertEqual(audit["samples"][0]["reason"], "unread_wolf_archive")
            self.assertTrue(ad.export_mtool(proj)["skipped"])

    def test_extract_wolf_binary_mps_and_basic_dat(self):
        import struct

        def _lp_cstr(s: str, encoding: str = "utf-8") -> bytes:
            raw = s.encode(encoding) + b"\x00"
            return struct.pack("<I", len(raw)) + raw

        def _wolf_cmd(cmd_id: int, strs: list[str], *, encoding: str = "utf-8", indent: int = 0) -> bytes:
            # n_int=1, int_args=[cmd_id], indent, n_str, lp_cstr...
            return (
                bytes([1])
                + struct.pack("<I", cmd_id)
                + bytes([indent, len(strs)])
                + b"".join(_lp_cstr(s, encoding) for s in strs)
            )

        with tempfile.TemporaryDirectory() as td:
            gdir = os.path.join(td, "game")
            pdir = os.path.join(td, "proj")
            os.makedirs(os.path.join(gdir, "Data", "BasicData"))
            os.makedirs(os.path.join(gdir, "Data", "MapData"))
            os.makedirs(pdir)

            # Game.dat（UTF-8 游戏名 + 噪音路径/字体）
            game_dat = (
                b"\x00WOLF\x00\x00"
                + _lp_cstr("狼RPGサンプル冒険記", "utf-8")
                + _lp_cstr("Picture/title_bg.png", "utf-8")
                + _lp_cstr("MS Gothic", "utf-8")
            )
            with open(os.path.join(gdir, "Data", "BasicData", "Game.dat"), "wb") as f:
                f.write(game_dat)

            # DataBase.dat（CP932 道具名与英文说明 + 噪音）
            db_dat = (
                b"\x00W\x00\x00OL\x00FU\x00"
                + _lp_cstr("回復ポーション", "cp932")
                + _lp_cstr("Restores health in battle.", "utf-8")
                + _lp_cstr("BGM/battle01.ogg", "utf-8")
                + _lp_cstr("item_hp_01", "utf-8")
            )
            with open(os.path.join(gdir, "Data", "BasicData", "DataBase.dat"), "wb") as f:
                f.write(db_dat)

            # CommonEvent.dat（101 公共事件对白）
            ce_dat = b"\x00W\x00\x00OL\x00FC\x00" + _wolf_cmd(101, ["システムからのお知らせです。"], encoding="utf-8")
            with open(os.path.join(gdir, "Data", "BasicData", "CommonEvent.dat"), "wb") as f:
                f.write(ce_dat)

            # Map001.mps（101 文章 + 102 选项 + 103 注释应跳过）
            mps = (
                b"\x00" * 10 + b"WOLFM\x00\x00\x00"
                + _wolf_cmd(101, ["村へようこそ、旅人よ！"], encoding="cp932")
                + _wolf_cmd(102, ["宿屋で休む", "冒険を続ける"], encoding="utf-8")
                + _wolf_cmd(103, ["開発者メモ：ここは後で修正"], encoding="utf-8")
            )
            with open(os.path.join(gdir, "Data", "MapData", "Map001.mps"), "wb") as f:
                f.write(mps)

            ad = detect_adapter(gdir)
            self.assertIsInstance(ad, WolfAdapter)
            proj = _FakeProj(pdir)
            res = ad.extract(proj, gdir)
            self.assertEqual(res["failed_count"], 0)
            self.assertEqual(res["scenes"], 2)
            self.assertEqual(res["source_counts"]["map"], 3)
            self.assertEqual(res["source_counts"]["common_event"], 1)
            self.assertEqual(res["source_counts"]["database"], res["ui_items"])
            self.assertEqual((res["dialogue_count"], res["choice_count"]), (2, 2))
            self.assertEqual(res["reason"], "")
            self.assertFalse(res["truncated"])
            self.assertGreaterEqual(res["binary_files_scanned"], 4)

            with open(proj.contexts_path, "r", encoding="utf-8") as f:
                ev_texts = {e["text"] for s in json.load(f)["scenes"] for e in s["entries"]}
            self.assertIn("村へようこそ、旅人よ！", ev_texts)
            self.assertIn("宿屋で休む", ev_texts)
            self.assertIn("冒険を続ける", ev_texts)
            self.assertIn("システムからのお知らせです。", ev_texts)
            self.assertNotIn("開発者メモ：ここは後で修正", ev_texts)

            with open(proj.ui_path, "r", encoding="utf-8") as f:
                ui_texts = {it["text"] for it in json.load(f)["items"]}
            self.assertIn("狼RPGサンプル冒険記", ui_texts)
            self.assertIn("回復ポーション", ui_texts)
            self.assertIn("Restores health in battle.", ui_texts)
            self.assertNotIn("Picture/title_bg.png", ui_texts)
            self.assertNotIn("BGM/battle01.ogg", ui_texts)
            self.assertNotIn("MS Gothic", ui_texts)
            self.assertNotIn("item_hp_01", ui_texts)

    def test_official_sample_map_a_lz4_extraction(self):
        sample_mps = os.path.join(
            os.environ.get("TEMP", ""),
            "wolf_official_sample",
            "extracted_full",
            "WOLF_RPG_Editor3",
            "Data",
            "MapData",
            "SampleMapA.mps",
        )
        if not os.path.isfile(sample_mps):
            self.skipTest("Official Wolf 3.739 SampleMapA.mps fixture not present")
        with tempfile.TemporaryDirectory() as td:
            gdir = os.path.join(td, "wolf_game")
            pdir = os.path.join(td, "proj")
            os.makedirs(os.path.join(gdir, "Data", "BasicData"))
            os.makedirs(os.path.join(gdir, "Data", "MapData"))
            os.makedirs(pdir)
            with open(os.path.join(gdir, "Data", "BasicData", "Game.dat"), "wb") as f:
                f.write(b"\x00WOLF")
            with open(sample_mps, "rb") as src, open(
                os.path.join(gdir, "Data", "MapData", "SampleMapA.mps"), "wb"
            ) as dst:
                dst.write(src.read())
            ad = detect_adapter(gdir)
            self.assertIsInstance(ad, WolfAdapter)
            proj = _FakeProj(pdir)
            res = ad.extract(proj, gdir)
            self.assertGreaterEqual(res["scenes"], 1)
            self.assertEqual(res["failed_count"], 0)
            with open(proj.contexts_path, "r", encoding="utf-8") as f:
                all_texts = [e["text"] for s in json.load(f)["scenes"] for e in s["entries"]]
            self.assertTrue(any("何か食べ" in t for t in all_texts))


class TestWolfCoverage(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.game = Path(temp.name) / "game"
        self.data = self.game / "Data"
        self.data.mkdir(parents=True)
        self.proj = _FakeProj(str(Path(temp.name) / "project"))
        self.adapter = WolfAdapter()

    def extract(self):
        return self.adapter.extract(self.proj, str(self.game))

    def test_language_inventory_includes_unread_files_and_partial_archives(self):
        for name, text in (("Chinese", "欢迎回来"), ("English", "Welcome back"), ("Japanese", "おかえり")):
            folder = self.data / name
            folder.mkdir()
            (folder / "lines.txt").write_text(text, encoding="utf-8")
        (self.data / "MapData.wolf").write_bytes(b"archive")
        (self.data / "Picture").mkdir()
        (self.data / "Picture" / "noise.txt").write_text("Unused text", encoding="utf-8")
        with patch("adapters.wolf.adapter._MAX_SCAN_FILES", 1):
            result = self.extract()
        self.assertTrue(result["mixed_languages"])
        self.assertFalse(result["mixed_language_items"])
        self.assertEqual(result["source_language"], "auto")
        self.assertEqual(result["effective_language"], "ja")
        self.assertEqual(result["languages"]["ja"], {"total": 1, "scanned": 1, "ui_items": 1})
        self.assertEqual(result["languages"]["zh"]["scanned"], 1)
        self.assertEqual(result["source_counts"]["localized"], 1)
        self.assertEqual(result["source_counts"]["text"], 0)
        self.assertEqual(result["coverage"]["text"]["skipped_language"], 1)
        self.assertEqual(result["coverage"]["text"]["skipped_file_limit"], 0)
        self.assertFalse(result["truncated"])
        self.assertEqual(result["failed_count"], 0)
        for hint in ("多语言", "中文", "自动选择日文", "2/3", "按语言跳过 1 个", "MapData.wolf"):
            self.assertIn(hint, result["reason"])
        audit = json.loads(Path(self.proj.audit_path).read_text(encoding="utf-8"))
        self.assertEqual(audit["unread_archives"], ["Data/MapData.wolf"])
        self.assertEqual(audit["coverage"], result["coverage_summary"])
        self.assertEqual(audit["wolf_coverage"], result["coverage"])
        ui = json.loads(Path(self.proj.ui_path).read_text(encoding="utf-8"))
        self.assertEqual([(i["language"], i["text"]) for i in ui["items"]], [("ja", "おかえり")])
        self.assertEqual(ui["items"][0]["dst"], "欢迎回来")
        self.assertEqual(result["imported_builtin"], 1)
        self.assertEqual(self.extract(), {**result, "imported_builtin": 0})

    def test_file_and_item_limits_are_independent(self):
        maps = self.data / "MapData"
        basic = self.data / "BasicData"
        maps.mkdir()
        basic.mkdir()
        (maps / "A.mps").write_bytes(b"x" * 33)
        (maps / "B.mps").write_bytes(b"empty")
        (maps / "C.mps").write_bytes(b"empty")
        (basic / "Game.dat").write_bytes(b"empty")
        (basic / "CommonEvent.dat").write_bytes(b"empty")
        (self.data / "lines.txt").write_text("Hello there\nAnother entry", encoding="utf-8")
        with patch.multiple("adapters.wolf.adapter", _MAX_SCAN_FILES=1, _MAX_BINARY_BYTES=32, _MAX_ITEMS=1):
            result = self.extract()
        coverage = result["coverage"]
        self.assertEqual(coverage["map"]["scanned"], 1)
        self.assertEqual(coverage["map"]["skipped_size"], 1)
        self.assertEqual(coverage["map"]["skipped_file_limit"], 1)
        self.assertEqual(coverage["database"]["skipped_item_limit"], 1)
        self.assertEqual(coverage["common_event"]["scanned"], 1)
        self.assertEqual(coverage["text"]["truncated"], 1)
        self.assertEqual(result["binary_files_scanned"], 2)
        self.assertEqual(result["ui_items"], 1)
        self.assertIn("地图已扫描 1/3", result["reason"])
        self.assertIn("条目上限", result["reason"])

    def test_bad_json_and_oversize_text_are_not_reported_as_pure_archive(self):
        (self.game / "Data.wolf").touch()
        (self.game / "ManualTransFile.json").write_text("[]", encoding="utf-8")
        (self.data / "bad.json").write_text("{", encoding="utf-8")
        (self.data / "large.txt").write_text("Too large", encoding="utf-8")
        with patch("adapters.wolf.adapter._MAX_FILE_BYTES", 3):
            result = self.extract()
        self.assertEqual(result["coverage"]["mtool"]["failed"], 1)
        self.assertEqual(result["coverage"]["text"]["failed"], 1)
        self.assertEqual(result["coverage"]["text"]["skipped_size"], 1)
        self.assertNotIn("仅检测到", result["reason"])
        self.assertIn("读取失败", result["reason"])

    def test_mtool_round_trip_validates_with_engine_and_excludes_invalid_cache(self):
        src = r"Hello there \v[1]"
        dst = r"你好 \v[1]"
        bad = r"Another line \v[2]"
        data = {src: dst, bad: "缺失控制符"}
        (self.game / "ManualTransFile.json").write_text(json.dumps(data), encoding="utf-8")
        (self.data / "duplicate.json").write_text(json.dumps([src]), encoding="utf-8")
        with patch("adapters.wolf.adapter.validate", wraps=validate) as check:
            result = self.extract()
            self.assertEqual(self.proj.cache, {src: dst})
            self.assertEqual(result["source_counts"]["text"], 0)
            self.assertEqual(result["unique_sources"], 2)
            self.assertEqual(result["scenes"], 0)
            self.proj.cache[bad] = data[bad]
            out = export_mtool(self.adapter, self.proj)
            self.assertEqual(check.call_count, 4)
            self.assertTrue(all(call.kwargs == {"engine": "wolf"} for call in check.call_args_list))
        self.assertEqual((out["translated"], out["missing"]), (1, 1))
        self.assertEqual(json.loads(Path(out["out"]).read_text(encoding="utf-8")), {src: dst})
        template = self.game.parent / "template.json"
        out = export_mtool(self.adapter, self.proj, out_path=str(template), include_empty=True)
        self.assertEqual(out["untranslated_count"], 1)
        self.assertEqual(json.loads(template.read_text(encoding="utf-8")), {src: dst, bad: bad})


if __name__ == "__main__":
    unittest.main()
