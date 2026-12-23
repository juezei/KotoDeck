"""游戏身份识别与批量归并防污染测试（回归问题 60：不同名游戏严禁自动归并，低置信进入待确认队列）。"""
from __future__ import annotations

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
from core.library.fingerprints import compute_content_signature_from_dir, compute_hard_fingerprint
from core.library.identity import compute_title_path_similarity, match_existing_project
import core.library.project as project_mod
from server import app as server_app


def _make_tyrano_game(root: Path, folder: str, *, config_tjs: str, scenario_ks: str = "") -> Path:
    gdir = root / folder
    (gdir / "data" / "system").mkdir(parents=True, exist_ok=True)
    (gdir / "data" / "scenario").mkdir(parents=True, exist_ok=True)
    (gdir / "tyrano").mkdir(parents=True, exist_ok=True)
    (gdir / "index.html").write_text("<html><script src='tyrano/libs.js'></script></html>", encoding="utf-8")
    (gdir / "data" / "system" / "Config.tjs").write_text(config_tjs, encoding="utf-8")
    if scenario_ks:
        (gdir / "data" / "scenario" / "scene1.ks").write_text(scenario_ks, encoding="utf-8")
    return gdir


class IdentityMergeGuardTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.projects_dir = self.tmp / "projects"
        self.projects_dir.mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        self._tmp.cleanup()

    def test_tyrano_default_template_fingerprint_and_iscript_never_collide(self):
        """两款不同 Tyrano 游戏共用默认模板 Config.tjs 与 [iscript] 脚手架时不得撞指纹或误归并。"""
        shared_cfg = ';projectID = "tyranoproject";\n;System.title = "ティラノスクリプト";\n'
        shared_ks = (
            "[iscript]\n"
            "var configMenu = { lang: 'en', volume: 80 };\n"
            "function initEngineDefaults() { return true; }\n"
            "console.log('Tyrano engine initialized');\n"
            "[endscript]\n"
        )
        g_xmas = _make_tyrano_game(self.tmp, "Wordless Christmas Eve", config_tjs=shared_cfg, scenario_ks=shared_ks)
        g_sky = _make_tyrano_game(self.tmp, "The Sky Above (PT-BR)", config_tjs=shared_cfg, scenario_ks=shared_ks)

        fp_xmas = compute_hard_fingerprint(str(g_xmas), "tyrano")
        fp_sky = compute_hard_fingerprint(str(g_sky), "tyrano")
        self.assertIn(":dir:", fp_xmas)
        self.assertIn(":dir:", fp_sky)
        self.assertNotEqual(fp_xmas, fp_sky)
        self.assertEqual(compute_content_signature_from_dir(str(g_xmas), "tyrano"), [])
        self.assertEqual(compute_content_signature_from_dir(str(g_sky), "tyrano"), [])

        with patch.object(common_mod, "PROJECTS_DIR", str(self.projects_dir)), patch.object(project_mod, "PROJECTS_DIR", str(self.projects_dir)):
            p_xmas = project_mod.open_or_create_project(str(g_xmas), "tyrano")
            m = match_existing_project(str(g_sky), "tyrano", [p_xmas])
            self.assertFalse(m["matched"])
            self.assertFalse(m["auto_merge"])

    def test_different_titles_with_same_custom_fingerprint_block_auto_merge_and_queue_confirm(self):
        """即使两款不同名游戏意外共享同一非默认内部指纹，batch-open 必须禁止自动归并并转入待确认队列。"""
        custom_cfg = ';projectID = "studio_vn_engine_99";\n'
        g_xmas = _make_tyrano_game(self.tmp, "Wordless Christmas Eve", config_tjs=custom_cfg)
        g_sky = _make_tyrano_game(self.tmp, "The Sky Above (PT-BR)", config_tjs=custom_cfg)
        g_sky_en = _make_tyrano_game(self.tmp, "The Sky Above (EN)", config_tjs=custom_cfg)

        with patch.object(common_mod, "PROJECTS_DIR", str(self.projects_dir)), patch.object(project_mod, "PROJECTS_DIR", str(self.projects_dir)):
            p_xmas = project_mod.open_or_create_project(str(g_xmas), "tyrano")
            sim = compute_title_path_similarity(str(g_sky), {"canonical_name": "The Sky Above"}, p_xmas)
            self.assertLess(sim, 0.35)

            m_diff = match_existing_project(str(g_sky), "tyrano", [p_xmas])
            self.assertTrue(m_diff["matched"])
            self.assertFalse(m_diff["auto_merge"])
            self.assertTrue(m_diff["needs_confirm"])
            self.assertLess(m_diff["confidence"], 0.70)
            self.assertIn("禁止自动归并", m_diff["reason"])

            # 通过 HTTP /api/library/batch-open 批量导入：The Sky Above 绝不能自动合并到 Wordless Christmas Eve
            srv = ThreadingHTTPServer(("127.0.0.1", 0), server_app.Handler)
            port = srv.server_address[1]
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            self.addCleanup(lambda: (srv.shutdown(), srv.server_close()))

            def post_batch(payload):
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                headers = {"Content-Type": "application/json", "X-NT-Token": server_app.API_TOKEN}
                conn.request("POST", "/api/library/batch-open", json.dumps(payload).encode("utf-8"), headers)
                resp = conn.getresponse()
                data = json.loads(resp.read().decode("utf-8"))
                conn.close()
                return resp.status, data

            st1, d1 = post_batch({
                "auto_group_versions": True,
                "items": [{"game_dir": str(g_sky), "engine": "tyrano"}],
            })
            self.assertEqual(st1, 200)
            self.assertEqual(d1["imported"], 0)
            self.assertEqual(d1["merged"], 0)
            self.assertEqual(len(d1["pending_confirmations"]), 1)
            pend = d1["pending_confirmations"][0]
            self.assertEqual(pend["matched_project_id"], p_xmas.id)
            self.assertLess(pend["title_similarity"], 0.35)
            # p_xmas 仍只有 1 个版本，未遭污染
            p_xmas_reloaded = project_mod.Project(p_xmas.id)
            self.assertEqual(len(p_xmas_reloaded.get_installations()), 1)
            self.assertEqual(os.path.normcase(p_xmas_reloaded.meta["game_dir"]), os.path.normcase(str(g_xmas)))

            # 用户确认「单独入库」后，再批量导入同名英文版 The Sky Above (EN) 应正常高置信自动归并到 The Sky Above
            st2, d2 = post_batch({
                "auto_group_versions": True,
                "items": [{"game_dir": str(g_sky), "engine": "tyrano", "force_new": True}],
            })
            self.assertEqual(st2, 200)
            self.assertEqual(d2["imported"], 1)
            self.assertEqual(d2["pending_confirmations"], [])

            p_sky = next(p for p in project_mod.list_project_objects() if p.id != p_xmas.id)
            m_same = match_existing_project(str(g_sky_en), "tyrano", [p_sky])
            self.assertTrue(m_same["matched"])
            self.assertTrue(m_same["auto_merge"])
            self.assertFalse(m_same["needs_confirm"])
            self.assertGreaterEqual(m_same["title_similarity"], 0.85)


if __name__ == "__main__":
    unittest.main()
