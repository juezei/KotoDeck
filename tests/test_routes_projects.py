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


if __name__ == "__main__":
    unittest.main()
