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


if __name__ == "__main__":
    unittest.main()
