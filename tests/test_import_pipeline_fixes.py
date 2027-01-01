"""游戏入库、目录识别和合并回归测试。"""
import http.client
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

import core.common as common_mod
from core.library.fingerprints import compute_hard_fingerprint
from core.library.identity import match_existing_project
from core.library.import_hygiene import unwrap_single_game_dir
import core.library.project as project_mod
from server import app as server_app
from tests.import_pipeline_support import (
    ImportPipelineFixture,
    make_rich_png as _make_rich_png,
)


class ImportPipelineFixesTests(ImportPipelineFixture, unittest.TestCase):
    def test_structural_data_subdir_never_false_merges(self):
        """不同游戏下的同名结构子目录（data）不得因 basename=='data' 触发 L3 误合并。"""
        proj_root = self.tmp / "projects"
        proj_root.mkdir()
        g1 = self.tmp / "Zixuan's Defeat Chess" / "data"
        g2 = self.tmp / "YARISUTEMESUBUTA" / "data"
        g1.mkdir(parents=True)
        g2.mkdir(parents=True)
        (g1 / "FemdomChess.exe").write_bytes(b"MZ" + b"\x00" * 64)
        (g2 / "YARISUTEMESUBUTA.exe").write_bytes(b"MZ" + b"\x00" * 64)

        with patch.object(common_mod, "PROJECTS_DIR", str(proj_root)), patch.object(project_mod, "PROJECTS_DIR", str(proj_root)):
            p1 = project_mod.open_or_create_project(str(g1), "generic")
            self.assertNotIn("data_", p1.id.lower())
            self.assertIn("zixuan", p1.id.lower())

            fp1 = compute_hard_fingerprint(str(g1), "generic")
            fp2 = compute_hard_fingerprint(str(g2), "generic")
            self.assertNotEqual(fp1, fp2)

            matched = match_existing_project(str(g2), "generic", [p1])
            self.assertFalse(matched["matched"])
            self.assertIsNone(matched["project"])

            insts = p1.get_installations()
            self.assertEqual(len(insts), 1)
            self.assertNotEqual(insts[0]["label"].lower(), "data")

    def test_unwrap_nested_dir_and_auto_fill_replaces_unusable_cover(self):
        """POST /api/projects/open 自动解包套娃目录；auto-fill-covers 清理不可用的 256x90 旧封面。"""
        outer = self.tmp / "AV Director Life"
        inner = outer / "AV Director Life" / "AV Director Life"
        inner.mkdir(parents=True)
        (inner / "AVDirector.exe").write_bytes(b"MZ" + b"\x00" * 64)
        self.assertEqual(os.path.normcase(unwrap_single_game_dir(str(outer))), os.path.normcase(str(inner)))

        proj_root = self.tmp / "projects_http"
        proj_root.mkdir()
        with patch.object(common_mod, "PROJECTS_DIR", str(proj_root)), patch.object(project_mod, "PROJECTS_DIR", str(proj_root)):
            srv = ThreadingHTTPServer(("127.0.0.1", 0), server_app.Handler)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                hdrs = {"Content-Type": "application/json", "X-NT-Token": server_app.API_TOKEN}
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                body = json.dumps({"game_dir": str(outer)}).encode("utf-8")
                conn.request("POST", "/api/projects/open", body=body, headers=hdrs)
                resp = conn.getresponse()
                data = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(resp.status, 200)
                self.assertEqual(os.path.normcase(data["project"]["game_dir"]), os.path.normcase(str(inner)))

                # 写入一张 256x90 坏封面，触发 auto-fill-covers 清理
                pid = data["project"]["id"]
                p = project_mod.Project(pid)
                bad_cov = Path(p.dir) / "cover.png"
                bad_cov.write_bytes(_make_rich_png((256, 90)))
                p.save_meta(cover="cover.png", cover_is_icon=False)

                conn.request("POST", "/api/library/auto-fill-covers", body=b"{}", headers=hdrs)
                resp2 = conn.getresponse()
                self.assertEqual(resp2.status, 200)
                resp2.read()
                self.assertFalse(bad_cov.exists())
                conn.close()
            finally:
                srv.shutdown()
                srv.server_close()

    def test_batch_open_endpoint_imports_merges_and_saves_settings_once(self):
        """POST /api/library/batch-open 一次请求完成批量并发建项、版本归并，且只写一次 settings。"""
        proj_root = self.tmp / "projects_batch"
        proj_root.mkdir()
        g_existing = self.tmp / "Hero Quest v1.0"
        g_upgrade = self.tmp / "Hero Quest v1.2"
        g_new1 = self.tmp / "Star Blade"
        g_new2 = self.tmp / "Moon Garden"
        for d, exe in ((g_existing, "HeroQuest.exe"), (g_upgrade, "HeroQuest.exe"), (g_new1, "StarBlade.exe"), (g_new2, "MoonGarden.exe")):
            d.mkdir(parents=True)
            (d / exe).write_bytes(b"MZ" + b"\x00" * 64)

        save_calls = []
        with (
            patch.object(common_mod, "PROJECTS_DIR", str(proj_root)),
            patch.object(project_mod, "PROJECTS_DIR", str(proj_root)),
            patch.object(server_app, "_save_settings", side_effect=lambda patch_d: save_calls.append(patch_d)),
        ):
            existing_proj = project_mod.open_or_create_project(str(g_existing), "generic")
            srv = ThreadingHTTPServer(("127.0.0.1", 0), server_app.Handler)
            port = srv.server_address[1]
            t = threading.Thread(target=srv.serve_forever, daemon=True)
            t.start()
            try:
                hdrs = {"Content-Type": "application/json", "X-NT-Token": server_app.API_TOKEN}
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
                payload = {
                    "auto_group_versions": True,
                    "items": [
                        {"game_dir": str(g_existing), "engine": "generic"},
                        {"game_dir": str(g_upgrade), "engine": "generic", "attach_to_project_id": existing_proj.id},
                        {"game_dir": str(g_new1), "engine": "generic"},
                        {"game_dir": str(g_new2), "engine": "generic"},
                    ],
                }
                conn.request("POST", "/api/library/batch-open", body=json.dumps(payload).encode("utf-8"), headers=hdrs)
                resp = conn.getresponse()
                data = json.loads(resp.read().decode("utf-8"))
                self.assertEqual(resp.status, 200)
                self.assertEqual(data["imported"], 2)
                self.assertEqual(data["merged"], 1)
                self.assertEqual(data["skipped"], 1)
                self.assertEqual(data["failed"], 0)
                self.assertEqual(len(data["touched_ids"]), 3)
                self.assertEqual(len(data["projects"]), 3)
                self.assertEqual(len(save_calls), 1)
                conn.close()
            finally:
                srv.shutdown()
                srv.server_close()

    def test_generic_exe_and_title_prefix_groups_dlc_versions(self):
        """通用引擎共享特征 EXE 名且标题为衍生后缀（如 EX）时自动归组，不误合通用 Game.exe 或数字续作。"""
        from core.library.identity import match_existing_project
        from core.project import open_or_create_project

        with tempfile.TemporaryDirectory() as td:
            pdir = os.path.join(td, "projects")
            base_dir = os.path.join(td, "清掃員伝説")
            ex_dir = os.path.join(td, "清掃員伝説EX")
            seq2_dir = os.path.join(td, "清掃員伝説2")
            gen_a = os.path.join(td, "GameAlpha")
            gen_b = os.path.join(td, "GameAlphaEX")
            for d, exe in [
                (base_dir, "Cleaner_Densetsu.exe"),
                (ex_dir, "Cleaner_Densetsu.exe"),
                (seq2_dir, "Cleaner_Densetsu.exe"),
                (gen_a, "Game.exe"),
                (gen_b, "Game.exe"),
            ]:
                os.makedirs(d, exist_ok=True)
                with open(os.path.join(d, exe), "wb") as f:
                    f.write(b"MZ" + b"\x00" * 64)

            with patch.object(common_mod, "PROJECTS_DIR", pdir), patch.object(project_mod, "PROJECTS_DIR", pdir):
                p_base = open_or_create_project(base_dir, "generic", exe_path=os.path.join(base_dir, "Cleaner_Densetsu.exe"))
                m_ex = match_existing_project(ex_dir, "generic", [p_base])
                self.assertTrue(m_ex["matched"])
                self.assertEqual(m_ex["match_type"], "generic_exe_title")
                self.assertEqual(m_ex["project"].id, p_base.id)

                # 纯数字续作不误合并
                m_seq2 = match_existing_project(seq2_dir, "generic", [p_base])
                self.assertFalse(m_seq2["matched"])

                # 通用 Game.exe 不触发该规则
                p_ga = open_or_create_project(gen_a, "generic", exe_path=os.path.join(gen_a, "Game.exe"))
                m_gb = match_existing_project(gen_b, "generic", [p_ga])
                self.assertFalse(m_gb["matched"])

    def test_version_detector_filters_godot_and_nwjs_runtime_versions(self):
        """PE 版本号提取应过滤 Godot 引擎后缀及 NW.js/Electron 外壳版本号，保留真实游戏版本号。"""
        from core.library.version_detector import _extract_pe_product_version

        def _fake_pe(prod_name: str, prod_ver: str) -> bytes:
            s = f"ProductName\x00\x00{prod_name}\x00\x00ProductVersion\x00\x00{prod_ver}\x00\x00"
            return b"\x00" * 64 + s.encode("utf-16le")

        for name, prod, ver, expected in [
            ("godot.exe", "MyGame", "4.1.2.stable.official", ""),
            ("nw_game.exe", "nw.js", "0.48.4", ""),
            ("electron_app.exe", "Electron", "28.1.0", ""),
            ("placeholder.exe", "SomeGame", "0.1.0.0", ""),
            ("real_game.exe", "RealGame", "1.2.3", "1.2.3"),
        ]:
            p = self.tmp / name
            p.write_bytes(_fake_pe(prod, ver))
            self.assertEqual(_extract_pe_product_version(str(p)), expected, name)


if __name__ == "__main__":
    unittest.main()
