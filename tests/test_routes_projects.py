"""项目路由 URL 解码与扫盘状态字段回归测试。"""
import http.server
import json
import os
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from unittest import mock

import core.common as common_mod
import core.library.project as project_mod
import server.app as app_mod
from core.identity import scan_games_root
from core.project import Project


class TestProjectRouteUrlDecoding(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.projects_dir = os.path.join(self.tmp.name, "projects")
        os.makedirs(self.projects_dir, exist_ok=True)
        self.p1 = mock.patch.object(common_mod, "PROJECTS_DIR", self.projects_dir)
        self.p2 = mock.patch.object(project_mod, "PROJECTS_DIR", self.projects_dir)
        self.p1.start()
        self.p2.start()

        self.srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), app_mod.Handler)
        self.port = self.srv.server_address[1]
        self.th = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.th.start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        self.p2.stop()
        self.p1.stop()
        self.tmp.cleanup()

    def _request(self, method: str, path: str, payload: dict | None = None, *, auth: bool = True):
        url = f"http://127.0.0.1:{self.port}{path}"
        headers = {}
        if auth:
            headers["X-NT-Token"] = app_mod.API_TOKEN
        data = None
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    def test_percent_encoded_cjk_project_id_get_and_post(self):
        pid = "神彩_乙女_売_彩視_商人_9f8b09"
        proj = Project(pid)
        proj.save_meta(name="神彩乙女", engine="renpy", game_dir=self.tmp.name)
        cover_file = os.path.join(proj.dir, "cover.png")
        with open(cover_file, "wb") as f:
            f.write(b"\x89PNG\r\n\x1a\nfake")
        proj.save_meta(cover="cover.png")

        encoded = urllib.parse.quote(pid, safe="")
        self.assertEqual(
            encoded,
            "%E7%A5%9E%E5%BD%A9_%E4%B9%99%E5%A5%B3_%E5%A3%B2_%E5%BD%A9%E8%A6%96_%E5%95%86%E4%BA%BA_9f8b09",
        )

        # 公开 GET 封面（无需 token）
        code, body = self._request("GET", f"/api/projects/{encoded}/cover", auth=False)
        self.assertEqual(code, 200)
        self.assertTrue(body.startswith(b"\x89PNG"))

        # 鉴权 GET 接口
        code, body = self._request("GET", f"/api/projects/{encoded}/save-dirs")
        self.assertEqual(code, 200)

        # 鉴权 POST 接口（更新元数据）
        code, body = self._request("POST", f"/api/projects/{encoded}/update-meta", {"note": "中文ID正常访问"})
        self.assertEqual(code, 200)
        data = json.loads(body.decode("utf-8"))
        self.assertEqual(data["project"]["note"], "中文ID正常访问")

    def test_percent_encoded_path_traversal_still_rejected(self):
        for bad in ("%2e%2e", "..%2Fsecret", "a%2Fb"):
            code, body = self._request("GET", f"/api/projects/{bad}/save-dirs")
            self.assertEqual(code, 400, f"expected 400 for {bad}, got {code}: {body!r}")

            code, body = self._request("POST", f"/api/projects/{bad}/update-meta", {"note": "x"})
            self.assertEqual(code, 400, f"expected 400 for POST {bad}, got {code}: {body!r}")

    def test_scan_games_root_includes_matched_flag(self):
        root = os.path.join(self.tmp.name, "games")
        g1 = os.path.join(root, "Scarlet Law v1.0")
        g2 = os.path.join(root, "Scarlet Law v2.0")
        for g in (g1, g2):
            os.makedirs(os.path.join(g, "game"), exist_ok=True)
            with open(os.path.join(g, "game", "script.rpy"), "w", encoding="utf-8") as f:
                f.write('label start:\n    "Hello Scarlet"\n')

        proj = Project("scarlet_v1")
        proj.save_meta(name="Scarlet Law", engine="renpy", game_dir=g1)

        found = scan_games_root(root, [proj], max_depth=3)
        by_dir = {os.path.normcase(os.path.abspath(x["game_dir"])): x for x in found}
        item1 = by_dir[os.path.normcase(os.path.abspath(g1))]
        item2 = by_dir[os.path.normcase(os.path.abspath(g2))]
        self.assertTrue(item1["matched"])
        self.assertEqual(item1["status"], "installed")
        self.assertTrue(item2["matched"])
        self.assertEqual(item2["status"], "upgrade_candidate")
        self.assertEqual(item2["matched_project_id"], "scarlet_v1")

    def test_auto_cover_extracts_renpy_rpa_and_rpgmaker_encrypted_png(self):
        import pickle
        import zlib
        from core.library.cover_extractor import (
            PNG_FIXED_HEADER_16,
            RPGM_ENC_MAGIC,
            extract_and_save_auto_cover,
        )

        # 1. Ren'Py RPA-3.0 归档提取 gui/main_menu.png
        renpy_dir = os.path.join(self.tmp.name, "renpy_rpa_game")
        os.makedirs(os.path.join(renpy_dir, "game"), exist_ok=True)
        fake_png = PNG_FIXED_HEADER_16 + b"\x00" * 1200
        key = 0x12345678
        header_stub = b"RPA-3.0 0000000000000000 12345678\n"
        data_offset = len(header_stub)
        idx_offset = data_offset + len(fake_png)
        header_real = f"RPA-3.0 {idx_offset:016x} {key:08x}\n".encode("ascii")
        index = {"gui/main_menu.png": [(data_offset ^ key, len(fake_png) ^ key, b"")]}
        with open(os.path.join(renpy_dir, "game", "archive.rpa"), "wb") as f:
            f.write(header_real + fake_png + zlib.compress(pickle.dumps(index)))

        p_renpy = Project("renpy_rpa_cov")
        p_renpy.save_meta(name="RenPyRPA", engine="renpy", game_dir=renpy_dir)
        fname = extract_and_save_auto_cover(p_renpy, renpy_dir)
        self.assertEqual(fname, "cover.png")
        with open(os.path.join(p_renpy.dir, fname), "rb") as f:
            self.assertEqual(f.read(), fake_png)

        # 2. RPG Maker MV/MZ 加密 .rpgmvp 标题图免密钥还原
        rpgm_dir = os.path.join(self.tmp.name, "rpgm_enc_game")
        tdir = os.path.join(rpgm_dir, "www", "img", "titles1")
        os.makedirs(tdir, exist_ok=True)
        enc_blob = RPGM_ENC_MAGIC + b"\x00" * 8 + b"\xff" * 16 + b"REST_OF_PNG_DATA" * 80
        with open(os.path.join(tdir, "Castle.rpgmvp"), "wb") as f:
            f.write(enc_blob)

        p_rpgm = Project("rpgm_enc_cov")
        p_rpgm.save_meta(name="RpgmEnc", engine="rpgmaker", game_dir=rpgm_dir)
        fname2 = extract_and_save_auto_cover(p_rpgm, rpgm_dir)
        self.assertEqual(fname2, "cover.png")
        with open(os.path.join(p_rpgm.dir, fname2), "rb") as f:
            restored = f.read()
        self.assertTrue(restored.startswith(PNG_FIXED_HEADER_16))
        self.assertIn(b"REST_OF_PNG_DATA", restored)

    def test_batch_scrape_preview_cleans_query_and_surfaces_source_errors(self):
        from core.library.batch_scrape import preview_batch_scrape

        p = Project("clean_query_test")
        p.save_meta(
            name="Scarlet Law [v1.2][DL版]",
            original_title="Scarlet Law [v1.2][DL版]",
            engine="renpy",
            game_dir=self.tmp.name,
        )
        seen_queries = []

        def fake_search(*, query, rj_code, sources, catalog, timeout):
            seen_queries.append((query, rj_code))
            return {"results": [], "errors": {"vndb": "timed out"}}

        res = preview_batch_scrape([p], search_fn=fake_search)
        self.assertEqual(seen_queries[0][0], "Scarlet Law")
        self.assertEqual(res["source_errors"].get("vndb"), "timed out")
        self.assertIn("vndb", res["items"][0]["reason"])


if __name__ == "__main__":
    unittest.main()
