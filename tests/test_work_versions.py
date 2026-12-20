"""专项 B 第一期单元测试：多段目录名标准化、版本号解析、防续作误合并与同作品多版本共存切换。"""
import http.client
import http.server
import json
import os
import shutil
import tempfile
import threading
import unittest

import core.common as common_mod
import core.identity as identity_mod
import core.project as project_mod
from core.library.name_parser import parse_release_name
import server.app as server_app


class TestWorkVersions(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kotodeck_work_")
        self.old_projects_dir = common_mod.PROJECTS_DIR
        self.old_proj_mod_dir = project_mod.PROJECTS_DIR
        common_mod.PROJECTS_DIR = self.tmp
        project_mod.PROJECTS_DIR = self.tmp

    def tearDown(self):
        common_mod.PROJECTS_DIR = self.old_projects_dir
        project_mod.PROJECTS_DIR = self.old_proj_mod_dir
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_parse_release_name_scarlet_law_variants_and_sequel_safety(self):
        p1 = parse_release_name("ScarletLaw-standard-0.4.2-pc")
        p2 = parse_release_name("ScarletLaw-0.4.1-pc")
        p3 = parse_release_name("【PC】Scarlet Law")
        p4 = parse_release_name("[RJ01234567] 魔法少女 v1.2.3 [汉化]")
        seq1 = parse_release_name("Scarlet Law")
        seq2 = parse_release_name("Scarlet Law 2")

        self.assertEqual(p1["canonical_name"], "Scarlet Law")
        self.assertEqual(p1["normalized_key"], "scarletlaw")
        self.assertEqual(p1["version"], "0.4.2")
        self.assertEqual(p1["edition"], "Standard")
        self.assertEqual(p1["platform"], "PC")

        self.assertEqual(p2["normalized_key"], "scarletlaw")
        self.assertEqual(p2["version"], "0.4.1")
        self.assertEqual(p2["platform"], "PC")

        self.assertEqual(p3["canonical_name"], "Scarlet Law")
        self.assertEqual(p3["normalized_key"], "scarletlaw")
        self.assertEqual(p3["version"], "")
        self.assertEqual(p3["platform"], "PC")

        self.assertEqual(p4["rj_code"], "RJ01234567")
        self.assertEqual(p4["version"], "1.2.3")
        self.assertEqual(p4["canonical_name"], "魔法少女")

        # 独立续作编号不能被当作版本号剥离，避免误合并
        self.assertNotEqual(seq1["normalized_key"], seq2["normalized_key"])
        self.assertEqual(seq2["normalized_key"], "scarletlaw2")

        # 实测回归：保护 NTRaholic 不被拆成 NT Raholic；V1.3.1(内层) 不再截断为 1.3 + .1(内层)
        p_ntr = parse_release_name("NTRaholic")
        self.assertEqual(p_ntr["canonical_name"], "NTRaholic")
        p_ver = parse_release_name("出会い朝霧煙草の残り香と夜明けの君 V1.3.1(内层)")
        self.assertEqual(p_ver["version"], "1.3.1")
        self.assertEqual(p_ver["canonical_name"], "出会い朝霧煙草の残り香と夜明けの君")

    def test_multi_version_identification_coexistence_and_switching(self):
        games_root = os.path.join(self.tmp, "_games")
        d1 = os.path.join(games_root, "ScarletLaw-0.4.1-pc")
        d2 = os.path.join(games_root, "ScarletLaw-standard-0.4.2-pc")
        d3 = os.path.join(games_root, "【PC】Scarlet Law")
        for d in (d1, d2, d3):
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "Game.exe"), "wb") as f:
                f.write(b"MZ")

        # 1) 首次导入 0.4.1，自动解析规范作品名与版本信息
        proj = project_mod.open_or_create_project(d1, "generic")
        proj.save_meta(title_zh="猩红法则")
        st1 = proj.stats()
        self.assertEqual(st1["name"], "Scarlet Law")
        self.assertEqual(st1["title_zh"], "猩红法则")
        self.assertEqual(st1["version_count"], 1)
        self.assertEqual(st1["installations"][0]["version"], "0.4.1")

        # 2) 识别 0.4.2 与 【PC】Scarlet Law，均应归类命中同一作品
        m2 = identity_mod.match_existing_project(d2, "generic", [proj])
        self.assertTrue(m2["matched"])
        self.assertEqual(m2["project"].id, proj.id)
        self.assertEqual(m2["parsed"]["version"], "0.4.2")

        m3 = identity_mod.match_existing_project(d3, "generic", [proj])
        self.assertTrue(m3["matched"])
        self.assertEqual(m3["project"].id, proj.id)

        # 3) 将 0.4.2 与未知版本作为新版本挂载到同一作品，三个版本共存且共享词库
        inst2 = proj.add_or_update_installation(d2, engine="generic", activate=True)
        inst3 = proj.add_or_update_installation(d3, engine="generic", activate=False)
        st_all = proj.stats()
        self.assertEqual(st_all["version_count"], 3)
        self.assertEqual(st_all["active_installation_id"], inst2["id"])
        self.assertEqual(os.path.abspath(st_all["game_dir"]), os.path.abspath(d2))

        # 三个目录都应通过 find_project_by_dir 定位到同一作品
        self.assertEqual(project_mod.find_project_by_dir(d1).id, proj.id)
        self.assertEqual(project_mod.find_project_by_dir(d2).id, proj.id)
        self.assertEqual(project_mod.find_project_by_dir(d3).id, proj.id)

        # 4) 切换回 0.4.1，并移除第三个未知版本
        inst1_id = st1["installations"][0]["id"]
        proj.activate_installation(inst1_id)
        self.assertEqual(os.path.abspath(proj.meta["game_dir"]), os.path.abspath(d1))
        proj.remove_installation(inst3["id"])
        self.assertEqual(proj.stats()["version_count"], 2)

    def test_http_open_attach_and_installations_api(self):
        games_root = os.path.join(self.tmp, "_http_games")
        d1 = os.path.join(games_root, "ScarletLaw-0.4.1-pc")
        d2 = os.path.join(games_root, "ScarletLaw-standard-0.4.2-pc")
        for d in (d1, d2):
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "Game.exe"), "wb") as f:
                f.write(b"MZ")

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), server_app.Handler)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            headers = {"Content-Type": "application/json", "X-NT-Token": server_app.API_TOKEN}

            # 1) 打开 0.4.1
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("POST", "/api/projects/open", body=json.dumps({"game_dir": d1}), headers=headers)
            res1 = json.loads(conn.getresponse().read().decode("utf-8"))
            conn.close()
            pid = res1["project"]["id"]

            # 2) 打开 0.4.2 应触发 need_confirm 并返回 parsed.version == 0.4.2
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("POST", "/api/projects/open", body=json.dumps({"game_dir": d2}), headers=headers)
            res2 = json.loads(conn.getresponse().read().decode("utf-8"))
            conn.close()
            self.assertTrue(res2.get("need_confirm"))
            self.assertEqual(res2["matched_project"]["id"], pid)
            self.assertEqual(res2["parsed"]["version"], "0.4.2")

            # 3) 通过 attach_to_project_id 归入同一作品
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request(
                "POST",
                "/api/projects/open",
                body=json.dumps({"game_dir": d2, "attach_to_project_id": pid}),
                headers=headers,
            )
            res3 = json.loads(conn.getresponse().read().decode("utf-8"))
            conn.close()
            self.assertTrue(res3.get("attached"))
            self.assertEqual(res3["project"]["version_count"], 2)

            # 4) 更新中文译名与别名
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request(
                "POST",
                f"/api/projects/{pid}/update-meta",
                body=json.dumps({"title_zh": "猩红法则", "aliases": ["ScarletLaw"]}),
                headers=headers,
            )
            res4 = json.loads(conn.getresponse().read().decode("utf-8"))
            conn.close()
            self.assertEqual(res4["project"]["title_zh"], "猩红法则")
            self.assertIn("ScarletLaw", res4["project"]["aliases"])
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
