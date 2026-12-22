"""Wolf RPG Editor 适配器单测：detect、ManualTransFile 桥接、明文提取与加密归档审计兜底。"""
import json
import os
import tempfile
import unittest

from adapters import detect_adapter
from adapters.wolf.adapter import WolfAdapter


class _FakeProj:
    def __init__(self, root: str):
        self.dir = root
        self.glossary_path = os.path.join(root, "glossary.json")
        self.contexts_path = os.path.join(root, "contexts.json")
        self.ui_path = os.path.join(root, "ui.json")
        self.audit_path = os.path.join(root, "audit.json")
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
            self.assertEqual(proj.cache.get("Start the journey"), "开始旅程")
            self.assertEqual(res["failed_count"], 0)

            with open(proj.ui_path, "r", encoding="utf-8") as f:
                ui_texts = {it["text"] for it in json.load(f)["items"]}
            self.assertIn("Start the journey", ui_texts)
            self.assertIn("Secret door ahead", ui_texts)
            self.assertIn("Welcome to Wolf Village!", ui_texts)
            self.assertNotIn("MTool_Meta_DO_NOT_REMOVE", ui_texts)

    def test_encrypted_wolf_archive_only_records_audit(self):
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
            self.assertEqual(res["failed_count"], 1)
            with open(proj.audit_path, "r", encoding="utf-8") as f:
                audit = json.load(f)
            self.assertEqual(audit["missed_count"], 1)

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


if __name__ == "__main__":
    unittest.main()
