"""吉里吉里 S1a：只读来源、XP3 索引链、分段、完整性与限额。"""

import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from adapters.kirikiri import xp3 as reader
from adapters.kirikiri.resources import read_scripts
from core.library.archive_probes import XP3_MAGIC
from tests.kirikiri_fixtures import archive, hxv4_archive, xp3


class KirikiriResourcesTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.pack = self.root / "data.xp3"

    def read(self):
        return read_scripts(str(self.root))

    def assert_invalid(self, content, reason):
        self.pack.write_bytes(content)
        scripts, issues, _ = self.read()
        self.assertFalse(scripts)
        self.assertIn(self.pack.name, issues[0]["file"])
        self.assertIn(reason, issues[0]["reason"])

    def test_loose_and_archive_have_same_paths_and_bytes(self):
        files = {
            "scenario/第二.KS": "*start\r\n本文[p]".encode("utf-16"),
            "scenario/first.ks": "台詞".encode("cp932"),
            "startup.tjs": b"program",
            "system/main.SCN": b"compiled",
            "bg.png": b"image",
        }
        self.pack.write_bytes(xp3(files))
        scripts, issues, stats = self.read()
        self.assertEqual(issues, [])
        self.assertEqual(
            stats,
            {
                "entries": 5,
                "xp3_files": ["data.xp3"],
                "embedded_xp3_exes": [],
                "tjs": 1,
                "scn": 1,
            },
        )
        self.assertEqual(
            scripts,
            [
                {"source": "data.xp3", "path": p, "data": files[p]}
                for p in ("scenario/first.ks", "scenario/第二.KS")
            ],
        )
        self.pack.unlink()
        for name, data in files.items():
            path = self.root / "data" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        loose, issues, stats = self.read()
        self.assertEqual(issues, [])
        self.assertEqual(loose, [dict(item, source="data") for item in scripts])
        self.assertEqual((stats["entries"], stats["tjs"], stats["scn"]), (0, 1, 1))

    def test_embedded_relative_offsets_mixed_segments_and_index_chain(self):
        files = {"scenario/空.ks": b"", "a.ks": b"abcdefg", "b.ks": b"123456789"}
        exe = self.root / "z.exe"
        for i in range(7):
            (self.root / f"{i}.exe").write_bytes(b"MZ")
        exe.write_bytes(
            b"MZ" + bytes((1 << 20) - 6) + archive(files, split=True, chain=True)
        )
        scripts, issues, stats = self.read()
        self.assertEqual(issues, [])
        self.assertEqual(stats["embedded_xp3_exes"], ["z.exe"])
        self.assertEqual(stats["entries"], len(files))
        self.assertEqual({s["path"]: s["data"] for s in scripts}, files)

    def test_patch_chain_gap_duplicate_and_independent_sources(self):
        (self.root / "game.exe").write_bytes(
            b"MZ" + xp3({"a/b.ks": b"base", "c.ks": b"c"})
        )
        (self.root / "patch.xp3").write_bytes(xp3({"A\\b.ks": b"first"}))
        (self.root / "Patch2.XP3").write_bytes(xp3({"a/B.KS": b"second"}))
        (self.root / "patch4.xp3").write_bytes(
            xp3({"a/b.ks": b"fourth", "old.ks": b"old"})
        )
        (self.root / "extra.xp3").write_bytes(xp3({"d.ks": b"d"}))
        (self.root / "data").mkdir()
        (self.root / "data/c.ks").write_bytes(b"loose")
        before = {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        scripts, issues, stats = self.read()
        self.assertEqual((scripts, issues, stats), self.read())
        self.assertEqual(stats["entries"], 7)
        self.assertEqual(len(stats["xp3_files"]), 4)
        self.assertEqual(stats["embedded_xp3_exes"], ["game.exe"])
        self.assertEqual([s["data"] for s in scripts], [b"second", b"loose", b"d"])
        self.assertEqual(scripts[0]["source"], "Patch2.XP3")
        self.assertTrue(any("缺号" in i["reason"] for i in issues))
        self.assertEqual(sum("重复" in i["reason"] for i in issues), 3)
        self.assertEqual(
            before, {p: p.read_bytes() for p in self.root.rglob("*") if p.is_file()}
        )

    def test_rejected_override_does_not_restore_old_script(self):
        self.pack.write_bytes(xp3({"a.ks": b"old", "b.ks": b"valid"}))
        protected = bytearray(archive({"a.ks": b"new"}, compressed=False))
        struct.pack_into("<I", protected, protected.index(b"info") + 12, 0x80000000)
        (self.root / "patch.xp3").write_bytes(protected)
        scripts, issues, _ = self.read()
        self.assertEqual([s["data"] for s in scripts], [b"valid"])
        self.assertIn("保护", issues[0]["reason"])
        self.assertIn("patch.xp3/a.ks", issues[0]["file"])

    def test_conflict_and_unsafe_names_are_isolated(self):
        self.pack.write_bytes(
            xp3(
                {
                    "A.ks": b"one",
                    "a.KS": b"two",
                    "../out.ks": b"bad",
                    "valid.ks": b"good",
                    "encoded.ks": b"\xfe\xfe\x01\xff\xfe",
                }
            )
        )
        scripts, issues, stats = self.read()
        self.assertEqual([s["data"] for s in scripts], [b"good"])
        self.assertEqual(stats["entries"], 5)
        self.assertEqual(len(issues), 3)
        for error in ("重复", "路径无效", "变换"):
            self.assertTrue(any(error in i["reason"] for i in issues))

    def test_corrupt_entries_do_not_hide_valid_siblings(self):
        files = {"bad.ks": b"abc", "good.ks": b"def"}
        original = archive(files, compressed=False)
        for tag, offset, fmt, value, reason in [
            (b"info", 0, "I", 2, "过滤器"),
            (b"info", 4, "Q", 9, "合计"),
            (b"segm", 0, "I", 2, "压缩方式"),
            (b"segm", 4, "Q", 2**64 - 1, "越界"),
            (b"segm", 4, "Q", original.index(b"File"), "重叠"),
            (b"adlr", 0, "I", 0, "完整性"),
            (b"info", 20, "H", 65535, "文件名"),
        ]:
            with self.subTest(reason=reason):
                data = bytearray(original)
                struct.pack_into("<" + fmt, data, data.index(tag) + 12 + offset, value)
                self.pack.write_bytes(data)
                scripts, issues, stats = self.read()
                self.assertEqual([s["path"] for s in scripts], ["good.ks"])
                self.assertEqual(stats["entries"], 2)
                self.assertIn(reason, issues[0]["reason"])

    def test_truncated_index_does_not_consume_other_archives_budget(self):
        self.pack.write_bytes(XP3_MAGIC + struct.pack("<QBQ", 19, 0, 1024))
        (self.root / "scenario.xp3").write_bytes(xp3({"ok.ks": b"valid"}))
        with patch.object(reader, "_MAX_INDEX", 1024):
            scripts, issues, stats = self.read()
        self.assertEqual([s["data"] for s in scripts], [b"valid"])
        self.assertEqual(stats["entries"], 1)
        self.assertEqual([i["file"] for i in issues], ["data.xp3"])

    def test_script_budget_is_shared_with_loose_files(self):
        (self.root / "data").mkdir()
        (self.root / "data/a.ks").write_bytes(b"abc")
        self.pack.write_bytes(archive({"b.ks": b"def"}, compressed=False))
        with patch.object(reader, "_MAX_TOTAL", 5):
            scripts, issues, _ = self.read()
        self.assertEqual([s["path"] for s in scripts], ["a.ks"])
        self.assertIn("累计", issues[0]["reason"])

    def test_hxv4_stops_at_top_level_metadata_before_any_file(self):
        self.pack.write_bytes(hxv4_archive())
        with patch.object(reader, "file_info") as parse_file:
            scripts, issues, stats = self.read()
        parse_file.assert_not_called()
        self.assertEqual((scripts, stats["entries"]), ([], 0))
        self.assertEqual([i["file"] for i in issues], ["data.xp3"])
        for detail in (
            "第 2 段索引",
            "第 1 个顶层块",
            "Hxv4",
            "14 字节",
            "可能受保护",
            "OCR",
        ):
            self.assertIn(detail, issues[0]["reason"])

    def test_unknown_top_level_tag_discards_earlier_entries_only_in_that_pack(self):
        raw = archive({"a.ks": b"a", "b.ks": b"b"}, compressed=False)
        second = raw.rindex(b"File")
        self.pack.write_bytes(raw[:second] + b"\x00\xff\r\n" + raw[second + 4 :])
        (self.root / "extra.xp3").write_bytes(xp3({"c.ks": b"c"}))
        scripts, issues, stats = self.read()
        self.assertEqual([s["path"] for s in scripts], ["c.ks"])
        self.assertEqual(stats["entries"], 1)
        self.assertEqual([i["file"] for i in issues], ["data.xp3"])
        self.assertIn("第 2 个顶层块为 0x00ff0d0a", issues[0]["reason"])
        self.assertNotIn("保护", issues[0]["reason"])

    def test_hxv4_after_file_also_skips_the_entire_archive(self):
        raw = archive({"first.ks": b"First[p]", "second.ks": b"Second[p]"}, compressed=False)
        second = raw.rindex(b"File")
        self.pack.write_bytes(raw[:second] + b"Hxv4" + raw[second + 4:])
        scripts, issues, stats = self.read()
        self.assertEqual((scripts, stats["entries"]), ([], 0))
        self.assertIn("第 1 段索引的第 2 个顶层块为 Hxv4", issues[0]["reason"])

    def test_index_failures(self):
        raw = archive({"a.ks": b"x"}, compressed=False)
        self.assert_invalid(raw[:10], "截断")
        self.assert_invalid(raw[:-1], "越界")
        self.assert_invalid(raw.replace(b"File", b"Xxxx"), "非标准")
        self.assert_invalid(raw.replace(b"XP3", b"XP4"), "版本")
        self.assert_invalid(XP3_MAGIC + struct.pack("<Q", 2**64 - 1), "偏移")
        header = XP3_MAGIC + struct.pack("<Q", 19)
        self.assert_invalid(header + struct.pack("<BQ", 2, 0), "压缩方式")
        self.assert_invalid(header + struct.pack("<BQQ", 128, 0, 19), "循环")
        self.assert_invalid(header + struct.pack("<BQQ", 1, 1, 2**63), "超限")
        packed = zlib.compress(bytes(100000))
        self.assert_invalid(
            header + struct.pack("<BQQ", 1, len(packed), 1) + packed, "解压长度"
        )

    def test_limits_and_non_script_payload_is_never_decoded(self):
        data = archive({"a.ks": b"abcd"}, split=True)
        for name, limit, reason in [
            ("_MAX_ENTRIES", 0, "项数"),
            ("_MAX_INDEX", 3, "索引"),
            ("_MAX_SCRIPT", 3, "单个"),
            ("_MAX_SEGMENTS", 1, "分段"),
            ("_MAX_TOTAL", 2, "累计"),
        ]:
            with self.subTest(limit=name), patch.object(reader, name, limit):
                self.assert_invalid(data, reason)
        content = bytearray(xp3({"bg.png": b"image", "a.ks": b"ok"}))
        content[19] ^= 1
        self.pack.write_bytes(content)
        scripts, issues, _ = self.read()
        self.assertEqual(issues, [])
        self.assertEqual(scripts[0]["data"], b"ok")
        broken = bytearray(xp3({"a.ks": b"script"}))
        broken[19] ^= 1
        self.assert_invalid(broken, "解压")
