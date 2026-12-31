"""吉里吉里（含 PE 内嵌 XP3）与 NScripter 扫盘识别及中文说明测试（问题 56/57）。"""
from __future__ import annotations

import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from adapters import detect_adapter
import core.common as common_mod
from core.library.archive_probes import XP3_MAGIC, find_pe_overlay_offset, has_embedded_xp3
from core.library.identity import scan_games_root
import core.library.project as project_mod


def _make_pe_with_overlay(overlay: bytes, *, section_raw_size: int = 0x200) -> bytes:
    """构造带合法 PE 节表与尾部 overlay 的最小 Windows EXE 字节流。"""
    pe_off = 0x40
    opt_size = 0xE0
    sec_off = pe_off + 24 + opt_size
    raw_ptr = 0x200
    buf = bytearray(raw_ptr + section_raw_size)
    buf[0:2] = b"MZ"
    struct.pack_into("<I", buf, 0x3C, pe_off)
    buf[pe_off:pe_off + 4] = b"PE\x00\x00"
    # Machine=0x14C (x86), NumberOfSections=1, SizeOfOptionalHeader=0xE0
    struct.pack_into("<HHIIIHH", buf, pe_off + 4, 0x14C, 1, 0, 0, 0, opt_size, 0x102)
    buf[sec_off:sec_off + 5] = b".text"
    struct.pack_into("<II", buf, sec_off + 16, section_raw_size, raw_ptr)
    return bytes(buf) + overlay


class KirikiriAndNScripterAdapterTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.projects_dir = self.tmp / "projects"
        self.projects_dir.mkdir(parents=True, exist_ok=True)
        self._patches = [
            patch.object(common_mod, "PROJECTS_DIR", str(self.projects_dir)),
            patch.object(project_mod, "PROJECTS_DIR", str(self.projects_dir)),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in reversed(self._patches):
            p.stop()
        self._tmp.cleanup()

    def test_kirikiri_embedded_xp3_exe_and_external_xp3_detected_and_explained(self):
        """问题 56：True Remembrance 类 XP3 内嵌 exe 与外置 .xp3 均可扫盘识别并给出中文说明。"""
        root = self.tmp / "games"
        # 1. XP3 内嵌 exe（模拟 True Remembrance）
        tr_dir = root / "True Remembrance"
        tr_dir.mkdir(parents=True)
        exe_p = tr_dir / "TrueRemembrance.exe"
        exe_p.write_bytes(_make_pe_with_overlay(b"\x00" * 16 + XP3_MAGIC + b"\x00" * 128))
        self.assertEqual(find_pe_overlay_offset(str(exe_p)), 0x400)
        self.assertTrue(has_embedded_xp3(str(exe_p)))

        ad1 = detect_adapter(str(tr_dir))
        self.assertIsNotNone(ad1)
        self.assertEqual(ad1.name, "kirikiri")

        proj1 = project_mod.open_or_create_project(str(tr_dir), ad1.name)
        res1 = ad1.extract(proj1, str(tr_dir))
        self.assertEqual(res1["ui_items"], 0)
        self.assertIn("TrueRemembrance.exe", res1["embedded_xp3_exes"])
        self.assertIn("内嵌 XP3", res1["reason"])
        self.assertIn("索引偏移越界", res1["reason"])
        self.assertTrue(res1["sealed"])
        self.assertIn("中文情况未知", res1["reason"])
        for advice in ("OCR", "Alt+Q", "机翻"):
            self.assertNotIn(advice, res1["reason"])
        hook1 = ad1.install_hook(proj1, str(tr_dir))
        self.assertTrue(hook1["skipped"])
        self.assertIn("吉里吉里", hook1["reason"])

        # 2. 外置 data.xp3 + 普通无 XP3 工具目录防误报
        ext_dir = root / "KirikiriLoose"
        ext_dir.mkdir(parents=True)
        (ext_dir / "game.exe").write_bytes(b"MZ" + b"\x00" * 64)
        (ext_dir / "data.xp3").write_bytes(XP3_MAGIC + b"\x00" * 32)
        ad2 = detect_adapter(str(ext_dir))
        self.assertIsNotNone(ad2)
        self.assertEqual(ad2.name, "kirikiri")

        tool_dir = root / "PlainUtility"
        tool_dir.mkdir(parents=True)
        (tool_dir / "tool.exe").write_bytes(_make_pe_with_overlay(b"plain overlay without magic"))
        self.assertIsNone(detect_adapter(str(tool_dir)))

        # 扫盘能发现两款吉里吉里游戏且不漏扫，同时排除普通工具目录
        found = scan_games_root(str(root), [], max_depth=3)
        by_name = {x["name"]: x for x in found}
        self.assertIn("True Remembrance", by_name)
        self.assertEqual(by_name["True Remembrance"]["engine"], "kirikiri")
        self.assertIn("KirikiriLoose", by_name)
        self.assertNotIn("PlainUtility", by_name)

    def test_nscripter_0txt_arc_nsa_and_nscript_dat_detected_and_explained(self):
        """问题 57：May Sky（0.txt + arc.nsa）与 nscript.dat 均可扫盘识别并给出中文说明。"""
        root = self.tmp / "ns_games"
        # 1. May Sky 典型布局（0.txt + arc.nsa + exe）
        ms_dir = root / "May Sky"
        ms_dir.mkdir(parents=True)
        (ms_dir / "maysky.exe").write_bytes(b"MZ" + b"\x00" * 64)
        (ms_dir / "0.txt").write_text("*define\ngame\n*start\nHello\n", encoding="utf-8")
        (ms_dir / "arc.nsa").write_bytes(b"\x00\x01NSA_DATA")

        ad1 = detect_adapter(str(ms_dir))
        self.assertIsNotNone(ad1)
        self.assertEqual(ad1.name, "nscripter")

        proj1 = project_mod.open_or_create_project(str(ms_dir), ad1.name)
        res1 = ad1.extract(proj1, str(ms_dir))
        self.assertEqual(res1["ui_items"], 0)
        self.assertIn("0.txt", res1["scripts"])
        self.assertIn("arc.nsa", res1["archives"])
        self.assertIn("NScripter", res1["reason"])
        self.assertIn("暂不支持", res1["reason"])
        self.assertIn("OCR", res1["reason"])
        hook1 = ad1.install_hook(proj1, str(ms_dir))
        self.assertTrue(hook1["skipped"])
        self.assertIn("NScripter", hook1["reason"])

        # 2. nscript.dat 布局
        ns2_dir = root / "ClassicNS"
        ns2_dir.mkdir(parents=True)
        (ns2_dir / "nscr.exe").write_bytes(b"MZ" + b"\x00" * 64)
        (ns2_dir / "nscript.dat").write_bytes(b"\x84" * 64)
        ad2 = detect_adapter(str(ns2_dir))
        self.assertIsNotNone(ad2)
        self.assertEqual(ad2.name, "nscripter")

        # 3. 仅有普通 0.txt（无 *define/*start 且无 .nsa）不误判为 NScripter
        noise_dir = root / "NotNScripter"
        noise_dir.mkdir(parents=True)
        (noise_dir / "app.exe").write_bytes(b"MZ" + b"\x00" * 64)
        (noise_dir / "0.txt").write_text("just a random log file\n", encoding="utf-8")
        self.assertIsNone(detect_adapter(str(noise_dir)))

        # 4. 桥接 ManualTransFile.json 正常导入
        (ms_dir / "ManualTransFile.json").write_text(
            json.dumps({"Good morning!": "早上好！"}, ensure_ascii=False),
            encoding="utf-8",
        )
        res_bridge = ad1.extract(proj1, str(ms_dir))
        self.assertEqual(res_bridge["ui_items"], 1)
        self.assertEqual(proj1.get_cached("Good morning!"), "早上好！")

        # 扫盘不漏扫 May Sky 与 ClassicNS
        found = scan_games_root(str(root), [], max_depth=3)
        names = {x["name"] for x in found}
        self.assertEqual(names, {"May Sky", "ClassicNS"})
        self.assertEqual({x["name"]: x["engine"] for x in found}["May Sky"], "nscripter")


if __name__ == "__main__":
    unittest.main()
