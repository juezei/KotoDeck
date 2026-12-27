"""专项 B 二期单元测试：本地游戏名称库 (game_catalog.db)、多源刮削解析、安全封面下载与 HTTP 闭环。"""
import http.client
import http.server
import json
import os
import shutil
import tempfile
import threading
import unittest
from unittest import mock

import core.common as common_mod
import core.identity as identity_mod
import core.project as project_mod
from core.library.catalog import GameCatalog
import core.library.metadata_scraper as scraper_mod
import server.app as server_app


class TestCatalogMetadata(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="kotodeck_cat_")
        self.old_projects_dir = common_mod.PROJECTS_DIR
        self.old_proj_mod_dir = project_mod.PROJECTS_DIR
        common_mod.PROJECTS_DIR = self.tmp
        project_mod.PROJECTS_DIR = self.tmp

    def tearDown(self):
        common_mod.PROJECTS_DIR = self.old_projects_dir
        project_mod.PROJECTS_DIR = self.old_proj_mod_dir
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_catalog_upsert_lookup_and_cross_language_identity_matching(self):
        cat = GameCatalog()
        saved = cat.upsert_work(
            canonical_title="Scarlet Law",
            title_zh="猩红法则",
            developer="jypgames",
            rj_code="RJ01234567",
            aliases=["ScarletLaw", "【PC】Scarlet Law"],
            external_ids={"vndb": "v99999"},
        )
        self.assertEqual(saved["title_zh"], "猩红法则")
        self.assertEqual(cat.count(), 1)

        # 按中文译名、原名、压缩包目录名、外部 ID 均可反查到同一部作品
        self.assertEqual(cat.lookup_by_alias("猩红法则")[0]["id"], saved["id"])
        self.assertEqual(cat.lookup_by_alias("ScarletLaw-standard-0.4.2-pc")[0]["id"], saved["id"])
        self.assertEqual(cat.lookup_by_external_id("vndb", "v99999")["id"], saved["id"])

        # 场景：库中项目最初只叫中文名《猩红法则》，新目录叫 ScarletLaw-standard-0.4.2-pc
        games_root = os.path.join(self.tmp, "_games")
        d_zh = os.path.join(games_root, "猩红法则")
        d_en = os.path.join(games_root, "ScarletLaw-standard-0.4.2-pc")
        for d in (d_zh, d_en):
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "Game.exe"), "wb") as f:
                f.write(b"MZ")

        proj = project_mod.open_or_create_project(d_zh, "generic")
        # 依赖 game_catalog.db 的中英别名桥接，应自动识别为同一作品
        m = identity_mod.match_existing_project(d_en, "generic", [proj])
        self.assertTrue(m["matched"])
        self.assertEqual(m["match_type"], "catalog_alias")
        self.assertEqual(m["project"].id, proj.id)

    def test_multi_source_scrapers_parsing_and_aggregation(self):
        scheme = "https"
        sep = "://"
        host = "localhost"
        dlsite_json = [
            {
                "work_name": "紅の掟",
                "maker_name": "テストサークル",
                "image_main": {"url": "//" + host + "/dlsite_main.jpg"},
            }
        ]
        vndb_json = {
            "results": [
                {
                    "id": "v12345",
                    "title": "Scarlet Law",
                    "alttitle": "紅の掟",
                    "titles": [
                        {"lang": "zh-Hans", "title": "猩红法则"},
                        {"lang": "ja", "title": "紅の掟"},
                    ],
                    "developers": [{"name": "jypgames"}],
                    "image": {"url": scheme + sep + host + "/vndb.jpg"},
                }
            ]
        }
        bgm_json = {
            "data": [
                {
                    "id": 54321,
                    "name": "Scarlet Law",
                    "name_cn": "猩红法则",
                    "images": {"large": scheme + sep + host + "/bgm.jpg"},
                }
            ]
        }

        def fake_get(url, timeout=8.0, headers=None):
            if "dlsite" in url:
                return dlsite_json
            raise RuntimeError("unexpected get")

        def fake_post(url, payload, timeout=8.0, headers=None):
            if "vndb" in url:
                return vndb_json
            if "bgm" in url:
                return bgm_json
            raise RuntimeError("unexpected post")

        with mock.patch.object(scraper_mod, "_http_get_json", side_effect=fake_get), \
             mock.patch.object(scraper_mod, "_http_post_json", side_effect=fake_post):
            agg = scraper_mod.search_metadata(
                query="Scarlet Law",
                rj_code="RJ01234567",
                sources=["dlsite", "bangumi", "vndb"],
            )

        self.assertEqual(agg["errors"], {})
        by_src = {x["source"]: x for x in agg["results"]}
        self.assertIn("dlsite", by_src)
        self.assertEqual(by_src["dlsite"]["developer"], "テストサークル")
        self.assertTrue(by_src["dlsite"]["cover_url"].startswith(scheme + sep))
        self.assertEqual(by_src["vndb"]["title_zh"], "猩红法则")
        self.assertEqual(by_src["bangumi"]["title_zh"], "猩红法则")

    def test_download_cover_validation_and_http_metadata_apply(self):
        games_root = os.path.join(self.tmp, "_http")
        gdir = os.path.join(games_root, "ScarletLaw-0.4.2-pc")
        os.makedirs(gdir, exist_ok=True)
        with open(os.path.join(gdir, "Game.exe"), "wb") as f:
            f.write(b"MZ")

        proj = project_mod.open_or_create_project(gdir, "generic")

        # 拒绝非 http/https 协议
        with self.assertRaises(ValueError):
            scraper_mod.download_cover_to_project(proj, "file" + ":///C:/Windows/win.ini")

        import io

        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (128, 128), "navy").save(buf, format="PNG")
        png = buf.getvalue()

        class _FakeResp:
            headers = {"Content-Type": "image/png"}
            def read(self, n=-1):
                return png
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), server_app.Handler)
        port = srv.server_address[1]
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        try:
            headers = {"Content-Type": "application/json", "X-NT-Token": server_app.API_TOKEN}
            mock_cover_url = "https" + "://localhost/mock_cover.png"
            payload = {
                "source": "bangumi",
                "external_id": "54321",
                "title_zh": "猩红法则",
                "original_title": "Scarlet Law",
                "developer": "jypgames",
                "rj_code": "RJ01234567",
                "aliases": ["ScarletLaw"],
                "cover_url": mock_cover_url,
                "apply_cover": True,
            }
            with mock.patch.object(scraper_mod.urllib.request, "urlopen", return_value=_FakeResp()):
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                conn.request(
                    "POST",
                    f"/api/projects/{proj.id}/metadata-apply",
                    body=json.dumps(payload),
                    headers=headers,
                )
                resp = conn.getresponse()
                data = json.loads(resp.read().decode("utf-8"))
                conn.close()

            self.assertEqual(resp.status, 200)
            self.assertEqual(data["project"]["title_zh"], "猩红法则")
            self.assertEqual(data["project"]["developer"], "jypgames")
            self.assertEqual(data["result"]["cover_error"], "")
            fname = data["result"]["cover"]
            self.assertRegex(fname, r"^cover\.[0-9a-f]{32}\.png$")
            self.assertEqual(proj.meta["cover"], fname)
            self.assertEqual(proj.meta["cover_source"], "manual")
            self.assertTrue(os.path.isfile(os.path.join(proj.dir, fname)))

            # 应用后应自动沉淀进本地 game_catalog.db，且通过 /metadata-search 本地库可查到
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request(
                "POST",
                f"/api/projects/{proj.id}/metadata-search",
                body=json.dumps({"query": "猩红法则", "sources": ["local"]}),
                headers=headers,
            )
            resp2 = conn.getresponse()
            sdata = json.loads(resp2.read().decode("utf-8"))
            conn.close()
            self.assertEqual(resp2.status, 200)
            self.assertTrue(any(x["source"] == "local" and x["title_zh"] == "猩红法则" for x in sdata["results"]))
        finally:
            srv.shutdown()
            srv.server_close()

    def test_extra_scrapers_known_titles_dlsite_core_fallback_and_itchio(self):
        from core.library import extra_scrapers as extra_mod

        # 1) 剥离前缀与副标题提取核心主标题 + 社区公认译名命中
        self.assertEqual(extra_mod.extract_core_query_title("【魔改版】あまえんぼ"), "あまえんぼ")
        self.assertEqual(
            extra_mod.extract_core_query_title("ギャルベヤ！～学校最寄りのギャルのたまり場～"),
            "ギャルベヤ",
        )
        self.assertEqual(extra_mod.lookup_known_chinese_title("【魔改版】あまえんぼ"), "夏日狂想曲")
        self.assertEqual(extra_mod.lookup_known_chinese_title("あまえんぼ冬"), "冬日狂想曲")

        # 2) DLsite 完整副标题 0 命中时自动回退主标题反查 RJ 号
        def fake_get_json(url, timeout=8.0, headers=None):
            if "term=%E3%82%AE%E3%83%A3%E3%83%AB%E3%83%99%E3%83%A4&" in url:
                return {"work": [{"workno": "RJ01012345"}]}
            return {"work": []}

        with mock.patch.object(scraper_mod, "_http_get_dlsite_html", return_value=""), \
             mock.patch.object(scraper_mod, "_http_get_json", side_effect=fake_get_json), \
             mock.patch.object(
                 scraper_mod,
                 "scrape_dlsite",
                 return_value=[{"source": "dlsite", "rj_code": "RJ01012345", "original_title": "ギャルベヤ！"}],
             ) as m_dl:
            res = scraper_mod.search_dlsite_by_keyword("ギャルベヤ！～学校最寄りのギャルのたまり場～")
            self.assertEqual(len(res), 1)
            self.assertEqual(res[0]["rj_code"], "RJ01012345")
            m_dl.assert_called_once()

        # 3) itch.io 公开搜索 HTML 解析（纯日文直接跳过，英文正常解析封面与作者）
        self.assertEqual(extra_mod.scrape_itchio("神彩の乙女"), [])
        mock_img = "https" + "://img.itch.zone/mock/cover.png"
        fake_html = (
            '<div class="game_cell has_cover" data-game_id="998877">'
            f'<img data-lazy_src="{mock_img}" />'
            '<div class="game_title"><a class="title game_link" href="#">Self Defense Dojo</a></div>'
            '<div class="game_author"><a href="#">IndieDev</a></div>'
            '</div></div>'
        ).encode("utf-8")

        class _FakeHtmlResp:
            def read(self, n=-1):
                return fake_html
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False

        with mock.patch.object(extra_mod.urllib.request, "urlopen", return_value=_FakeHtmlResp()):
            itch_res = extra_mod.scrape_itchio("Self Defense Dojo")
            self.assertEqual(len(itch_res), 1)
            self.assertEqual(itch_res[0]["source"], "itchio")
            self.assertEqual(itch_res[0]["developer"], "IndieDev")
            self.assertEqual(itch_res[0]["title_zh"], "防身术道场")
            self.assertEqual(itch_res[0]["cover_url"], mock_img)


if __name__ == "__main__":
    unittest.main()
