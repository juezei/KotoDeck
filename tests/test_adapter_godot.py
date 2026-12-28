"""Godot 适配器单测：detect、散落资源提取（.tscn/.gd/.csv/.po/.dtl）与 PCK v2 只读解包。"""
import json
import os
import struct
import tempfile
import unittest

from adapters import detect_adapter
from adapters.godot.adapter import GodotAdapter


class _FakeProj:
    def __init__(self, root: str):
        self.dir = root
        self.glossary_path = os.path.join(root, "glossary.json")
        self.contexts_path = os.path.join(root, "contexts.json")
        self.ui_path = os.path.join(root, "ui.json")
        self.audit_path = os.path.join(root, "audit.json")


def _build_pck_v2(path: str, files: dict[str, bytes]) -> None:
    entries = []
    payload = bytearray()
    for rel, data in files.items():
        offset = len(payload)
        payload.extend(data)
        entries.append((rel.encode("utf-8"), offset, len(data)))

    header = bytearray()
    header.extend(b"GDPC")
    header.extend(struct.pack("<IIII", 2, 4, 2, 0))  # pack_ver=2, engine=4.2.0
    header.extend(struct.pack("<I", 0))  # flags (not encrypted)
    file_base_pos = len(header)
    header.extend(struct.pack("<Q", 0))  # placeholder for file_base
    header.extend(b"\x00" * (16 * 4))  # reserved[16]
    header.extend(struct.pack("<I", len(entries)))
    for raw_path, off, size in entries:
        padded_len = (len(raw_path) + 3) & ~3
        padded = raw_path.ljust(padded_len, b"\x00")
        header.extend(struct.pack("<I", len(padded)))
        header.extend(padded)
        header.extend(struct.pack("<QQ", off, size))
        header.extend(b"\x00" * 16)  # md5
        header.extend(struct.pack("<I", 0))  # entry flags

    file_base = len(header)
    struct.pack_into("<Q", header, file_base_pos, file_base)
    with open(path, "wb") as f:
        f.write(header)
        f.write(payload)


class TestGodotAdapter(unittest.TestCase):
    def test_detect_and_extract_pck_v2_and_loose(self):
        with tempfile.TemporaryDirectory() as td:
            gdir = os.path.join(td, "game")
            pdir = os.path.join(td, "proj")
            os.makedirs(gdir)
            os.makedirs(pdir)

            _build_pck_v2(os.path.join(gdir, "demo.pck"), {
                "res://scenes/main.tscn": b'[node name="Label"]\ntext = "Start Adventure"\ntooltip_text = "Click to begin"\n',
                "res://scripts/ui.gd": b'func _ready():\n\tvar s = tr("Options Menu")\n',
                "res://locale/strings.csv": b'keys,en\nUI_PLAY,"Play Game"\n',
                "res://locale/zh.po": b'msgid ""\nmsgstr ""\nmsgid "Exit Game"\nmsgstr ""\n',
                "res://story/intro.dtl": b'# comment\nAlice: Welcome back, traveler!\n',
            })

            ad = detect_adapter(gdir)
            self.assertIsInstance(ad, GodotAdapter)

            proj = _FakeProj(pdir)
            res = ad.extract(proj, gdir)
            self.assertEqual(res["pck_files"], 1)
            self.assertEqual(res["pck_entries_read"], 5)
            self.assertEqual(res["failed_count"], 0)

            with open(proj.ui_path, "r", encoding="utf-8") as f:
                ui = json.load(f)
            texts = {it["text"] for it in ui["items"]}
            self.assertIn("Start Adventure", texts)
            self.assertIn("Click to begin", texts)
            self.assertIn("Options Menu", texts)
            self.assertIn("Play Game", texts)
            self.assertIn("Exit Game", texts)
            with open(proj.contexts_path, encoding='utf-8') as stream:
                entry, = json.load(stream)['scenes'][0]['entries']
            self.assertEqual((entry['speaker'], entry['text'], entry['line']), ('Alice', 'Welcome back, traveler!', 2))
            self.assertNotIn(entry['text'], texts)

    def test_zero_extract_reason_includes_ocr_guidance(self):
        with tempfile.TemporaryDirectory() as td:
            gdir = os.path.join(td, "empty_godot")
            pdir = os.path.join(td, "proj")
            os.makedirs(gdir)
            os.makedirs(pdir)
            ad = GodotAdapter()
            res = ad.extract(_FakeProj(pdir), gdir)
            self.assertEqual(res["ui_items"], 0)
            self.assertIn("OCR", res.get("reason", ""))



if __name__ == "__main__":
    unittest.main()
