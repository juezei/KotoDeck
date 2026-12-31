"""P2 第一批回归测试：\\game 纳管路径规范化、Unity 0 句文案、Tyrano/Godot 4 0 句细化原因。"""
from __future__ import annotations

import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from adapters.godot.adapter import GodotAdapter
from adapters.tyrano.adapter import TyranoAdapter
from adapters.unity.adapter import UnityAdapter
import core.common as common_mod
from core.library.path_normalizer import normalize_game_root_dir
import core.library.project as project_mod
from server.project_helpers import resolve_game_open_target


def _build_godot4_compiled_pck(path: Path, files: dict[str, bytes]) -> None:
    entries = []
    payload = bytearray()
    for rel, data in files.items():
        offset = len(payload)
        payload.extend(data)
        entries.append((rel.encode("utf-8"), offset, len(data)))

    header = bytearray(b"GDPC")
    header.extend(struct.pack("<IIII", 2, 4, 3, 0))  # PCK v2, Godot 4.3.0
    header.extend(struct.pack("<I", 0))
    file_base_pos = len(header)
    header.extend(struct.pack("<Q", 0))
    header.extend(b"\x00" * (16 * 4))
    header.extend(struct.pack("<I", len(entries)))
    for raw_path, off, size in entries:
        padded_len = (len(raw_path) + 3) & ~3
        padded = raw_path.ljust(padded_len, b"\x00")
        header.extend(struct.pack("<I", len(padded)))
        header.extend(padded)
        header.extend(struct.pack("<QQ", off, size))
        header.extend(b"\x00" * 16)
        header.extend(struct.pack("<I", 0))
    struct.pack_into("<Q", header, file_base_pos, len(header))
    path.write_bytes(bytes(header) + bytes(payload))


class P2Batch1UxAndReasonsTests(unittest.TestCase):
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

    def test_game_and_www_subdirs_normalize_to_real_root(self):
        """误选 Ren'Py 的 \\game 或 RPGM 的 \\www 时自动归位到游戏根目录；孤立测试目录不误归位。"""
        # 1. Ren'Py ...\ButterflySoup\game -> ...\ButterflySoup
        rp_root = self.tmp / "ButterflySoup"
        (rp_root / "renpy").mkdir(parents=True)
        (rp_root / "game").mkdir(parents=True)
        (rp_root / "ButterflySoup.exe").write_bytes(b"MZ")
        (rp_root / "game" / "script.rpy").write_text('label start:\n    "Hi"\n', encoding="utf-8")

        self.assertEqual(
            os.path.normcase(normalize_game_root_dir(str(rp_root / "game"), "renpy")),
            os.path.normcase(str(rp_root)),
        )
        gdir, _exe, ad, err = resolve_game_open_target(str(rp_root / "game"))
        self.assertEqual(err, "")
        self.assertEqual(ad.name, "renpy")
        self.assertEqual(os.path.normcase(gdir), os.path.normcase(str(rp_root)))

        proj = project_mod.open_or_create_project(str(rp_root / "game"), "renpy")
        self.assertEqual(os.path.normcase(proj.meta["game_dir"]), os.path.normcase(str(rp_root)))
        self.assertEqual(proj.meta["name"], "Butterfly Soup")

        # 2. RPG Maker MV ...\HeroMV\www -> ...\HeroMV
        mv_root = self.tmp / "HeroMV"
        (mv_root / "www" / "data").mkdir(parents=True)
        (mv_root / "www" / "js").mkdir(parents=True)
        (mv_root / "Game.exe").write_bytes(b"MZ")
        (mv_root / "www" / "data" / "System.json").write_text('{"gameTitle":"HeroMV"}', encoding="utf-8")
        gdir_mv, _exe_mv, ad_mv, err_mv = resolve_game_open_target(str(mv_root / "www"))
        self.assertEqual(err_mv, "")
        self.assertEqual(ad_mv.name, "rpgmaker")
        self.assertEqual(os.path.normcase(gdir_mv), os.path.normcase(str(mv_root)))

        # 3. 孤立的 temp/game（上级无 renpy/ 且无 exe）不得错误上移到临时根目录
        lone_game = self.tmp / "game"
        lone_game.mkdir(parents=True)
        (lone_game / "script.rpy").write_text('label start:\n    "Lone"\n', encoding="utf-8")
        self.assertEqual(
            os.path.normcase(normalize_game_root_dir(str(lone_game), "renpy")),
            os.path.normcase(str(lone_game)),
        )

    def test_tyrano_zero_extract_reasons_for_wordless_and_iscript_games(self):
        """Christmas Eve 类无对白默剧与纯 [iscript] 剧本在 0 句提取时返回细化中文原因。"""
        ad = TyranoAdapter()

        # 1. 无对白默剧（仅有标签/画面指令）
        g_silent = self.tmp / "WordlessChristmasEve"
        (g_silent / "tyrano").mkdir(parents=True)
        (g_silent / "data" / "scenario").mkdir(parents=True)
        (g_silent / "index.html").write_text("<html><body></body></html>", encoding="utf-8")
        (g_silent / "data" / "scenario" / "first.ks").write_text("*start\n[bg storage=snow.jpg]\n[wait time=1000]\n", encoding="utf-8")
        p1 = project_mod.Project("ty_silent")
        r1 = ad.extract(p1, str(g_silent))
        self.assertEqual(r1["scenes"], 0)
        self.assertEqual(r1["ks_files"], 1)
        self.assertIn("无对白默剧", r1.get("reason", ""))
        self.assertIn("OCR", r1.get("reason", ""))

        # 2. 含 [iscript] 块但无明文对白
        g_js = self.tmp / "TyranoJsOnly"
        (g_js / "tyrano").mkdir(parents=True)
        (g_js / "data" / "scenario").mkdir(parents=True)
        (g_js / "index.html").write_text("<html><body></body></html>", encoding="utf-8")
        (g_js / "data" / "scenario" / "scene1.ks").write_text("*start\n[iscript]\nvar msg = 'custom';\n[endscript]\n", encoding="utf-8")
        p2 = project_mod.Project("ty_js")
        r2 = ad.extract(p2, str(g_js))
        self.assertEqual(r2["scenes"], 0)
        self.assertIn("[iscript]", r2.get("reason", ""))

    def test_godot4_compiled_binary_pck_and_unity_zero_extract_reasons(self):
        """Godot 4 编译后二进制 .scn/.gdc/.translation 与 Unity 0 句返回玩家友好细化原因。"""
        # 1. Godot 4 PCK 内含空明文脚本 + 编译后二进制资源（复现真实样本 若山先生のNTR教室）
        g_gd4 = self.tmp / "Godot4Compiled"
        g_gd4.mkdir(parents=True)
        _build_godot4_compiled_pck(g_gd4 / "game.pck", {
            "res://scripts/boot.gd": b"extends Node\nfunc _ready():\n\tpass\n",
            "res://scenes/main.scn": b"RSRC_BIN",
            "res://scripts/main.gdc": b"GDSC_BIN",
            "res://locale/en.translation": b"TR_BIN",
        })
        p_gd = project_mod.Project("gd4_bin")
        r_gd = GodotAdapter().extract(p_gd, str(g_gd4))
        self.assertEqual(r_gd["ui_items"], 0)
        self.assertEqual(r_gd["pck_entries_read"], 1)
        self.assertEqual(r_gd["pck_total_entries"], 4)
        self.assertEqual(r_gd["compiled_binary_entries"], 3)
        self.assertIn("Godot 4.3.0", r_gd.get("reason", ""))
        self.assertIn("二进制编译资源", r_gd.get("reason", ""))
        self.assertTrue(r_gd["sealed"])
        self.assertIn("中文情况未知", r_gd["reason"])
        for advice in ("OCR", "Alt+Q", "机翻"):
            self.assertNotIn(advice, r_gd["reason"])

        # Unity 发现封包但离线读取组件不可用时，说明读取限制。
        g_u = self.tmp / "UnityPacked"
        bundle = g_u / "Game_Data/StreamingAssets/aa/localization-zh-hans.bundle"
        bundle.parent.mkdir(parents=True)
        bundle.touch()
        (g_u / "UnityPlayer.dll").write_bytes(b"MZ" + b"\x00" * 64)
        p_u = project_mod.Project("unity_zero")
        with patch.dict("sys.modules", {"UnityPy": None}):
            r_u = UnityAdapter().extract(p_u, str(g_u))
        self.assertEqual(r_u["ui_items"], 0)
        self.assertFalse(r_u["unitypy_available"])
        self.assertIn("发现 Unity 资产", r_u["reason"])
        self.assertIn("离线读取组件不可用", r_u["reason"])
        for advice in ("UnityPy", "BepInEx", "OCR", "Alt+Q", "机翻"):
            self.assertNotIn(advice, r_u["reason"])


if __name__ == "__main__":
    unittest.main()
