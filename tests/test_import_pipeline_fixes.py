"""游戏入库与刮削补全链路根因修复回归测试。"""
import http.client
from http.server import ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import urllib.parse

from PIL import Image, ImageDraw

import core.common as common_mod
from core.library import metadata_scraper as scraper_mod
from core.library.fingerprints import compute_hard_fingerprint
from core.library.http_client import source_circuit
from core.library.identity import match_existing_project
from core.library.import_hygiene import unwrap_single_game_dir
import core.library.project as project_mod
from core.library.title_translator import resolve_chinese_titles
from server import app as server_app


def _u(host: str, path: str, query: str = "") -> str:
    return urllib.parse.urlunsplit(("https", host, path, query, ""))


def _make_rich_png(size: tuple[int, int]) -> bytes:
    """生成带多色渐变/图形的 PNG，确保通过 inspect_cover_quality 的纯色检测。"""
    img = Image.new("RGB", size, (30, 50, 90))
    draw = ImageDraw.Draw(img)
    w, h = size
    for i in range(0, w, max(1, w // 12)):
        draw.rectangle([i, 0, i + w // 12, h], fill=((i * 19) % 240, (i * 37 + 60) % 240, (i * 53 + 90) % 240))
    draw.ellipse([w // 4, h // 4, 3 * w // 4, 3 * h // 4], fill=(240, 200, 80))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class ImportPipelineFixesTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self._orig_dlsite_until = scraper_mod._DLSITE_GEO_BLOCKED_UNTIL
        scraper_mod._DLSITE_GEO_BLOCKED_UNTIL = 0.0
        source_circuit.reset()

    def tearDown(self):
        scraper_mod._DLSITE_GEO_BLOCKED_UNTIL = self._orig_dlsite_until
        source_circuit.reset()
        self._tmp.cleanup()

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

    def test_dlsite_same_domain_restricted_notice_triggers_circuit_breaker(self):
        """DLsite 同域跳转到 restricted-access-notice 或返回 HTML 时必须触发熔断。"""
        notice_url = _u("www.dlsite.com", "/home/restricted-access-notice")
        suggest_url = _u("www.dlsite.com", "/suggest/", "term=test&site=adult-jp")
        fake_resp = (b"<html>Restricted</html>", "text/html; charset=utf-8", notice_url)
        with patch.object(scraper_mod, "_urlopen_read", return_value=fake_resp) as mock_open:
            res = scraper_mod._http_get_json(suggest_url)
            self.assertIsNone(res)
            self.assertGreater(scraper_mod._DLSITE_GEO_BLOCKED_UNTIL, time.monotonic())
            mock_open.assert_called_once()

            # 熔断期间 scrape_dlsite 应立即短路返回空列表，不再发起网络请求
            items = scraper_mod.scrape_dlsite("RJ01234567", timeout=2.0)
            self.assertEqual(items, [])
            mock_open.assert_called_once()

    def test_remote_cover_quality_gate_and_steam_capsule_upgrade(self):
        """reject_low_quality=True 拦截 256x90 窄条并保留旧封面；Steam 缩略图自动升级 header。"""
        proj_root = self.tmp / "projects_cov"
        proj_root.mkdir()
        gdir = self.tmp / "Scarlet Law"
        gdir.mkdir()
        with patch.object(common_mod, "PROJECTS_DIR", str(proj_root)), patch.object(project_mod, "PROJECTS_DIR", str(proj_root)):
            proj = project_mod.open_or_create_project(str(gdir), "renpy")
            orig_png = _make_rich_png((300, 300))
            (Path(proj.dir) / "cover.png").write_bytes(orig_png)
            proj.save_meta(cover="cover.png", cover_is_icon=True)

            bad_url = _u("cdn.ymgal.games", "/bad.png")
            bad_banner = _make_rich_png((256, 90))
            with patch.object(scraper_mod, "_urlopen_read", return_value=(bad_banner, "image/png", bad_url)):
                with self.assertRaises(ValueError):
                    scraper_mod.download_cover_to_project(proj, bad_url, reject_low_quality=True)
            wide_banner = _make_rich_png((1920, 675))
            with patch.object(scraper_mod, "_urlopen_read", return_value=(wide_banner, "image/png", bad_url)):
                with self.assertRaises(ValueError):
                    scraper_mod.download_cover_to_project(proj, bad_url, reject_low_quality=True)
            # 原封面应完好无损
            self.assertEqual((Path(proj.dir) / "cover.png").read_bytes(), orig_png)
            self.assertTrue(proj.meta.get("cover_is_icon"))

            # Steam capsule_231x87 应按需升级为高清 header_image
            tiny_url = _u("shared.akamai.steamstatic.com", "/store_item_assets/steam/apps/3668560/deadbeef/capsule_231x87.jpg")
            hd_url = _u("shared.akamai.steamstatic.com", "/store_item_assets/steam/apps/3668560/abcdef/header.jpg")
            good_hd = _make_rich_png((460, 215))
            with (
                patch.object(scraper_mod, "_fetch_steam_header_image", return_value=hd_url) as mock_hdr,
                patch.object(scraper_mod, "_urlopen_read", return_value=(good_hd, "image/png", hd_url)),
            ):
                fname = scraper_mod.download_cover_to_project(proj, tiny_url, reject_low_quality=True)
                self.assertRegex(fname, r"^cover\.[0-9a-f]{32}\.png$")
                self.assertEqual(proj.meta["cover"], fname)
                self.assertEqual(Path(proj.cover_path()), Path(proj.dir) / fname)
                with Image.open(proj.cover_path()) as cover:
                    self.assertEqual(cover.size, (460, 215))
                mock_hdr.assert_called_once_with("3668560", timeout=5.0)
                self.assertEqual(proj.meta.get("cover_url_remote"), hd_url)
                self.assertFalse(proj.meta.get("cover_is_icon"))

    def test_title_translator_retryable_ids_and_secondary_cover_fallback(self):
        """瞬时网络错误应返回 retryable_ids；主候选封面质检失败时自动回退次候选高清封面。"""
        proj_root = self.tmp / "projects_retry"
        proj_root.mkdir()
        g1 = self.tmp / "Happy Island Fantasy"
        g2 = self.tmp / "Scarlet Law"
        g1.mkdir()
        g2.mkdir()
        with patch.object(common_mod, "PROJECTS_DIR", str(proj_root)), patch.object(project_mod, "PROJECTS_DIR", str(proj_root)):
            p1 = project_mod.open_or_create_project(str(g1), "unity")
            p2 = project_mod.open_or_create_project(str(g2), "renpy")

            # 1) 瞬时超时 -> 返回 retryable_ids
            with patch("core.library.title_translator.search_metadata", return_value={"results": [], "errors": {"steam": "TLS handshake timed out"}}):
                res1 = resolve_chinese_titles([p1], settings_cfg={}, use_online_db=True)
                self.assertIn(p1.id, res1.get("retryable_ids") or [])

            # 2) 主候选封面 256x90 拒收，回退第二条 same 候选的 460x215 封面成功
            identity = {"original_title": "Scarlet Law", "developer": "Test Studio"}
            p2.save_meta(**identity, steam_app_id="2")
            bad_url = _u("shared.akamai.steamstatic.com", "/store_item_assets/steam/apps/2/header.jpg")
            good_url = _u("cdn.ymgal.games", "/hd_460x215.png")
            fake_agg = {
                "results": [
                    {**identity, "source": "steam", "external_id": "2", "cover_url": bad_url},
                    {**identity, "source": "ymgal", "external_id": "1", "cover_url": good_url},
                ],
                "errors": {},
            }
            bad_bytes = _make_rich_png((256, 90))
            good_bytes = _make_rich_png((460, 215))

            def _fake_read(req, **kwargs):
                if req.full_url == bad_url:
                    return bad_bytes, "image/png", req.full_url
                return good_bytes, "image/png", req.full_url

            with (
                patch("core.library.title_translator.search_metadata", return_value=fake_agg),
                patch.object(scraper_mod, "_urlopen_read", side_effect=_fake_read) as mock_read,
            ):
                res2 = resolve_chinese_titles([p2], settings_cfg={}, use_online_db=True)
                self.assertEqual(res2.get("covers_updated"), 1)
                self.assertEqual(p2.meta.get("cover_url_remote"), good_url)
                self.assertEqual([call.args[0].full_url for call in mock_read.call_args_list], [bad_url, good_url])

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

    def test_source_circuit_breaker_trips_and_short_circuits(self):
        """多源熔断器连续失败 5 次后应自动短路，并在成功后重置状态。"""
        with patch.object(scraper_mod, "scrape_vndb", side_effect=TimeoutError("timeout")) as mock_vndb:
            for _ in range(5):
                r = scraper_mod.search_metadata(query="Test Game", sources=["vndb"])
                self.assertIn("vndb", r["errors"])
            self.assertTrue(source_circuit.is_open("vndb"))
            self.assertEqual(mock_vndb.call_count, 5)

            # 第 6 次应直接短路，不再调用底层抓取
            r6 = scraper_mod.search_metadata(query="Test Game", sources=["vndb"])
            self.assertEqual(r6["errors"].get("vndb"), "circuit_open")
            self.assertEqual(mock_vndb.call_count, 5)

        source_circuit.record_success("vndb")
        self.assertFalse(source_circuit.is_open("vndb"))

    def test_tiered_search_short_circuits_tier2_on_tier1_hit(self):
        """tiered=True 时第一梯队已命中带中文名与封面的同一作品，应跳过第二梯队慢源。"""
        hit = [{
            "source": "steam", "external_id": "100",
            "original_title": "Scarlet Law", "title_zh": "绯红之律",
            "developer": "Test Studio", "title_zh_kind": "official", "title_zh_locale": "zh-CN",
            "cover_url": _u("cdn.steam.example", "/header.jpg"),
        }]
        with (
            patch.object(scraper_mod, "scrape_steam", return_value=hit) as mock_steam,
            patch.object(scraper_mod, "scrape_bangumi", return_value=[]),
            patch("core.library.extra_scrapers.scrape_ymgal", return_value=[]),
            patch.object(scraper_mod, "scrape_vndb", return_value=[]) as mock_vndb,
            patch("core.library.extra_scrapers.scrape_booth", return_value=[]) as mock_booth,
            patch("core.library.extra_scrapers.scrape_itchio", return_value=[]) as mock_itch,
        ):
            res = scraper_mod.search_metadata(
                query="Scarlet Law",
                sources=["steam", "bangumi", "ymgal", "vndb", "booth", "itchio"],
                target_meta={"original_title": "Scarlet Law", "developer": "Test Studio"},
                tiered=True,
            )
            self.assertEqual(len(res["results"]), 1)
            mock_steam.assert_called_once()
            mock_vndb.assert_not_called()
            mock_booth.assert_not_called()
            mock_itch.assert_not_called()

        # 第一梯队未命中时应继续落入第二梯队
        with (
            patch.object(scraper_mod, "scrape_steam", return_value=[]),
            patch.object(scraper_mod, "scrape_bangumi", return_value=[]),
            patch("core.library.extra_scrapers.scrape_ymgal", return_value=[]),
            patch.object(scraper_mod, "scrape_vndb", return_value=[]) as mock_vndb2,
        ):
            scraper_mod.search_metadata(
                query="Obscure Indie Game",
                sources=["steam", "bangumi", "ymgal", "vndb"],
                target_meta={"name": "Obscure Indie Game"},
                tiered=True,
            )
            mock_vndb2.assert_called_once()

    def test_bing_cover_fallback_only_updates_cover_never_title(self):
        """bing_cover_fallback=True 在权威库未命中时仅兜底封面，不篡改标题/开发商；命中权威库则不调 Bing。"""
        proj_root = self.tmp / "projects_bing"
        proj_root.mkdir()
        g1 = self.tmp / "Dusk City"
        g2 = self.tmp / "Known Game"
        g1.mkdir()
        g2.mkdir()
        # 「封面名字对照」2026-12-23 报告 #04，测试输出 projects 的 Dusk City meta.json。
        # AppID 从记录的 cover_url_remote 取出。https://store.steampowered.com/app/2973120/
        bing_url = _u("shared.akamai.steamstatic.com", "/store_item_assets/steam/apps/2973120/capsule_616x353.jpg")
        good_png = _make_rich_png((616, 353))

        with patch.object(common_mod, "PROJECTS_DIR", str(proj_root)), patch.object(project_mod, "PROJECTS_DIR", str(proj_root)):
            p1 = project_mod.open_or_create_project(str(g1), "rpgmaker")
            p1.save_meta(original_title="Dusk City", steam_app_id="2973120")
            p2 = project_mod.open_or_create_project(str(g2), "unity")
            p2.save_meta(original_title="Known Game", steam_app_id="9")

            with (
                patch("core.library.title_translator.search_metadata", return_value={"results": [], "errors": {}}),
                patch(
                    "core.library.extra_scrapers.scrape_bing_images",
                    return_value=[{
                        "source": "bing_img", "cover_url": bing_url,
                        "title_zh": "不应写入的噪声标题", "developer": "Ignored Studio",
                    }],
                ) as mock_bing,
                patch.object(scraper_mod, "_urlopen_read", return_value=(good_png, "image/png", bing_url)),
            ):
                res = resolve_chinese_titles([p1], settings_cfg={}, use_online_db=True, bing_cover_fallback=True)
                self.assertEqual(res["covers_updated"], 1)
                mock_bing.assert_called_once()
                self.assertEqual(p1.meta.get("cover_url_remote"), bing_url)
                self.assertEqual(p1.meta.get("cover_source"), "bing_cdn")
                self.assertFalse(p1.meta.get("title_zh"))
                self.assertFalse(p1.meta.get("developer"))

            # 权威库命中且下载封面成功时，不应触发 Bing 兜底
            auth_url = _u("cdn.steam.example", "/known.png")
            auth_agg = {
                "results": [{
                    "source": "steam", "external_id": "9", "original_title": "Known Game",
                    "title_zh": "已知游戏", "title_zh_kind": "official", "title_zh_locale": "zh-CN",
                    "cover_url": auth_url,
                }],
                "errors": {},
            }
            with (
                patch("core.library.title_translator.search_metadata", return_value=auth_agg),
                patch("core.library.extra_scrapers.scrape_bing_images") as mock_bing2,
                patch.object(scraper_mod, "_urlopen_read", return_value=(good_png, "image/png", auth_url)),
            ):
                res2 = resolve_chinese_titles([p2], settings_cfg={}, use_online_db=True, bing_cover_fallback=True)
                self.assertEqual(res2["covers_updated"], 1)
                self.assertEqual(p2.meta.get("title_zh"), "已知游戏")
                mock_bing2.assert_not_called()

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

    def test_extra_scrapers_reuse_pooled_http_client_and_recover_stale_conn(self):
        """extra_scrapers 走 Keep-Alive 连接池，且复用连接被对端关闭时自动新建连接并回填池。"""
        from http.server import BaseHTTPRequestHandler
        from core.library import extra_scrapers, http_client

        class _KAHandler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            def log_message(self, *a): pass
            def do_GET(self):
                body = b"<html>ok</html>"
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        def _drain_pool():
            for bucket in list(http_client._conn_pool.values()):
                for conn, _ in bucket:
                    try:
                        conn.close()
                    except Exception:
                        pass
            http_client._conn_pool.clear()

        _drain_pool()
        srv = ThreadingHTTPServer(("127.0.0.1", 0), _KAHandler)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with patch("urllib.request.getproxies", return_value={}):
                url = f"http://127.0.0.1:{srv.server_address[1]}/page"
                self.assertIn("ok", extra_scrapers._http_get_text_retry(url, timeout=3.0))
                key = ("http", "127.0.0.1", srv.server_address[1])
                self.assertEqual(len(http_client._conn_pool.get(key) or []), 1)
                # 模拟对端空闲断开 socket，下一次请求应无感重连并重新回填连接池
                http_client._conn_pool[key][0][0].close()
                self.assertIn("ok", extra_scrapers._http_get_text_retry(url, timeout=3.0))
                self.assertEqual(len(http_client._conn_pool.get(key) or []), 1)
        finally:
            _drain_pool()
            srv.shutdown()
            srv.server_close()

    def test_dlsite_fsr_html_keyword_search(self):
        """DLsite 关键词搜索优先解析 FSR 结果区 RJ 号，忽略侧边栏推荐且不因 HTML 触发熔断。"""
        from core.library import metadata_scraper as ms

        fake_html = (
            '<div id="sidebar"><a href="/maniax/work/=/product_id/RJ99999999.html">侧边栏</a></div>'
            '<div id="search_result_list">'
            '<li data-list_item_product_id="RJ01437470"><a href="/maniax/work/=/product_id/RJ01437470.html">清掃員伝説</a></li>'
            '<li data-list_item_product_id="RJ01760920"><a href="/maniax/work/=/product_id/RJ01760920.html">清掃員伝説EX</a></li>'
            '</div>'
        )
        codes = ms._extract_dlsite_codes_from_html(fake_html, limit=4)
        self.assertEqual(codes, ["RJ01437470", "RJ01760920"])

        with (
            patch.object(ms, "_http_get_dlsite_html", return_value=fake_html) as m_html,
            patch.object(ms, "_http_get_json") as m_json,
            patch.object(
                ms,
                "scrape_dlsite",
                side_effect=lambda code, timeout=6.0: [{"source": "dlsite", "rj_code": code, "original_title": "清掃員伝説"}],
            ),
        ):
            res = ms.search_dlsite_by_keyword("清掃員伝説", timeout=2.0, limit=2)
            self.assertEqual([r["rj_code"] for r in res], ["RJ01437470", "RJ01760920"])
            m_html.assert_called()
            m_json.assert_not_called()

    def test_bing_images_blocks_noise_domains_and_ranks_preferred(self):
        """Bing 搜图拦截社区公告/B站/棋牌/PPT 噪声域名与零相关项，并置顶权威商店域名。"""
        import urllib.parse
        from core.library import extra_scrapers as es

        def _card(host, path, t):
            u = urllib.parse.urlunsplit(("https", host, path, "", ""))
            raw = f'{{"murl":"{u}","t":"{t}","purl":""}}'.replace('"', "&quot;")
            return f'<a class="iusc" m="{raw}"></a>'

        blocked_clan = es._BING_BLOCKED_HOST_SUFFIXES[0]
        blocked_chess = es._BING_BLOCKED_HOST_SUFFIXES[2]
        blocked_bili = es._BING_BLOCKED_HOST_SUFFIXES[6]
        pref_dlsite = es._BING_PREFERRED_HOST_SUFFIXES[0]

        html_body = "".join([
            _card(blocked_bili, "/noise.png", "清掃員伝説 动态"),
            _card(blocked_clan, "/announce.png", "清掃員伝説 公告"),
            _card(blocked_chess, "/foo.png", "Chess"),
            _card("unrelated.test", "/scenery.jpg", "完全无关的风景图"),
            _card("blog.test", "/cleaner.jpg", "清掃員伝説 游戏介绍"),
            _card(pref_dlsite, "/RJ01437470_img_main.jpg", "清掃員伝説"),
        ])
        with patch("core.library.extra_scrapers._http_get_text_retry", return_value=html_body):
            res = es.scrape_bing_images("清掃員伝説", timeout=2.0, limit=5)
            urls = [r["cover_url"] for r in res]
            self.assertEqual(len(urls), 2)
            self.assertIn(pref_dlsite, urls[0])
            self.assertIn("blog.test", urls[1])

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

    def test_cover_source_persisted_and_three_track_priority(self):
        """显式 cover_source 持久化，且三轨封面源优先级与中文标题源解耦。"""
        from core.library.dlsite_cover_upgrader import pick_best_zh_title
        from core.library.scrape_matcher import evaluate_scrape_candidates
        from core.library.title_translator import _download_best_cover

        proj_root = self.tmp / "projects_3track"
        proj_root.mkdir()
        g_jp = self.tmp / "あまえんぼ"
        g_en = self.tmp / "Amber Horizon"
        g_jp.mkdir()
        g_en.mkdir()
        good_png = _make_rich_png((460, 215))
        u_steam = _u("shared.akamai.steamstatic.com", "/s.png")
        u_dlsite = _u("img.dlsite.jp", "/d.png")
        rows = [
            {
                "source": "steam", "external_id": "12", "title_zh": "Steam简中名", "cover_url": u_steam,
                "title_zh_kind": "official", "title_zh_locale": "zh-CN",
            },
            {
                "source": "dlsite", "external_id": "RJ01000001", "title_zh": "DLsite译名", "cover_url": u_dlsite,
                "title_zh_kind": "official", "title_zh_locale": "zh-CN",
            },
        ]
        with (
            patch.object(common_mod, "PROJECTS_DIR", str(proj_root)),
            patch.object(project_mod, "PROJECTS_DIR", str(proj_root)),
            patch.object(scraper_mod, "_urlopen_read", side_effect=lambda req, **kw: (good_png, "image/png", req.full_url)),
        ):
            for game_dir, engine, expected_source, expected_url in (
                (g_jp, "rpgmaker", "dlsite", u_dlsite),
                (g_en, "renpy", "steam", u_steam),
            ):
                with self.subTest(game=game_dir.name):
                    proj = project_mod.open_or_create_project(str(game_dir), engine)
                    identity = {"original_title": game_dir.name, "developer": "Test Studio"}
                    proj.save_meta(**identity)
                    ev = evaluate_scrape_candidates(proj.meta, [{**row, **identity} for row in rows])
                    self.assertEqual(ev["status"], "matched")
                    self.assertTrue(_download_best_cover(proj, ev["best"]["cover_url"], ev, timeout=2.0))
                    self.assertEqual(proj.meta.get("cover_source"), expected_source)
                    self.assertEqual(proj.meta.get("cover_url_remote"), expected_url)
                    self.assertEqual(pick_best_zh_title(ev), ("Steam简中名", "steam"))

    def test_bing_layered_fallback_respects_local_cover_quality(self):
        """Bing 商店主图仅在发行编号相同且本地图缺失、为图标或信息量过低时兜底。"""
        from core.library import extra_scrapers as es
        from core.library.title_translator import _try_bing_layered

        self.assertNotIn("img.itch.zone", es._BING_PREFERRED_HOST_SUFFIXES)
        self.assertNotIn("patreonusercontent.com", es._BING_PREFERRED_HOST_SUFFIXES)

        proj_root = self.tmp / "projects_layered"
        proj_root.mkdir()
        g_norm = self.tmp / "Normal Local Game"
        g_low = self.tmp / "Low Info Local Game"
        g_icon = self.tmp / "Icon Only Game"
        g_norm.mkdir()
        g_low.mkdir()
        g_icon.mkdir()
        rich_png = _make_rich_png((640, 360))
        flat_img = Image.new("RGB", (800, 600), (15, 15, 15))
        flat_buf = io.BytesIO()
        flat_img.save(flat_buf, format="PNG")
        flat_png = flat_buf.getvalue()

        u_blog = _u("blog.example.com", "/cover.png")
        rj = "RJ01000001"
        u_cdn = _u("img.dlsite.jp", f"/{rj}_img_main.png")
        u_other_rj = _u("img.dlsite.jp", "/RJ01000002_img_main.png")
        u_sample = _u("img.dlsite.jp", f"/{rj}_img_smp1.png")

        with (
            patch.object(common_mod, "PROJECTS_DIR", str(proj_root)),
            patch.object(project_mod, "PROJECTS_DIR", str(proj_root)),
            patch.object(scraper_mod, "_urlopen_read", side_effect=lambda req, **kw: (rich_png, "image/png", req.full_url)) as mock_read,
        ):
            p_norm = project_mod.open_or_create_project(str(g_norm), "generic")
            (Path(p_norm.dir) / "cover.png").write_bytes(rich_png)
            p_norm.save_meta(rj_code=rj, cover="cover.png", cover_is_icon=False, cover_source="local")

            p_low = project_mod.open_or_create_project(str(g_low), "generic")
            (Path(p_low.dir) / "cover.png").write_bytes(flat_png)
            p_low.save_meta(rj_code=rj, cover="cover.png", cover_is_icon=False, cover_source="local")

            p_icon = project_mod.open_or_create_project(str(g_icon), "generic")
            (Path(p_icon.dir) / "cover.png").write_bytes(rich_png)
            p_icon.save_meta(cover="cover.png", cover_is_icon=True, cover_source="icon")

            # 即使 Bing 能找到同 RJ 主图，已有正常本地图也不搜图。
            with patch("core.library.extra_scrapers.scrape_bing_images", return_value=[{"cover_url": u_cdn, "preferred": True, "relevance": 3}]) as mock_bing:
                self.assertFalse(_try_bing_layered(p_norm, "Normal Local Game", timeout=2.0))
                self.assertFalse(_try_bing_layered(p_icon, "Icon Only Game", timeout=2.0))
                mock_bing.assert_not_called()
            self.assertEqual(p_norm.meta.get("cover_source"), "local")

            unverified = [{"cover_url": url, "relevance": 3} for url in (u_blog, u_other_rj, u_sample)]
            with patch("core.library.extra_scrapers.scrape_bing_images", return_value=unverified):
                self.assertFalse(_try_bing_layered(p_low, "Low Info Local Game", timeout=2.0))
                self.assertEqual(p_low.meta.get("cover_source"), "local")
                mock_read.assert_not_called()

            p_icon.save_meta(rj_code=rj)
            with patch("core.library.extra_scrapers.scrape_bing_images", return_value=[{"cover_url": u_cdn, "preferred": True, "relevance": 2}]):
                self.assertTrue(_try_bing_layered(p_low, "Low Info Local Game", timeout=2.0))
                self.assertTrue(_try_bing_layered(p_icon, "Icon Only Game", timeout=2.0))
                for proj in (p_low, p_icon):
                    self.assertEqual(proj.meta.get("cover_source"), "bing_cdn")
                    self.assertEqual(proj.meta.get("cover_url_remote"), u_cdn)

    def test_cover_source_stats_local_auto_upgrade_cooldown_and_manual_guard(self):
        """stats() 透出 cover_source；local 封面可自动升至高置信权威库，未命中写冷却，manual 绝不覆盖。"""
        from core.library.batch_scrape import auto_apply_best_online_match, compute_safe_meta_patch

        proj_root = self.tmp / "projects_cov_prio"
        proj_root.mkdir()
        g_jp = self.tmp / "【魔改版】あまえんぼ"
        g_jp2 = self.tmp / "あまえんぼ_单款"
        g_miss = self.tmp / "Unlisted Local VN"
        g_man = self.tmp / "Manual Cover Game"
        for d in (g_jp, g_jp2, g_miss, g_man):
            d.mkdir()
        rich_png = _make_rich_png((560, 420))
        dl_url = _u("img.dlsite.jp", "/RJ258362_img_main.png")
        dl_agg = {
            "results": [{
                "source": "dlsite",
                "external_id": "RJ258362",
                "rj_code": "RJ258362",
                "original_title": "あまえんぼ",
                "title_zh": "夏日狂想曲",
                "cover_url": dl_url,
            }],
            "errors": {},
        }

        with (
            patch.object(common_mod, "PROJECTS_DIR", str(proj_root)),
            patch.object(project_mod, "PROJECTS_DIR", str(proj_root)),
            patch.object(scraper_mod, "_urlopen_read", return_value=(rich_png, "image/png", dl_url)),
            patch.dict(os.environ, {"KOTODECK_DISABLE_AUTO_SCRAPE": "0"}),
        ):
            p_jp = project_mod.open_or_create_project(str(g_jp), "rpgmaker")
            (Path(p_jp.dir) / "cover.png").write_bytes(rich_png)
            p_jp.save_meta(rj_code="RJ258362", cover="cover.png", cover_is_icon=False, cover_source="local", title_zh="夏日狂想曲")
            self.assertEqual(p_jp.stats().get("cover_source"), "local")

            p_jp2 = project_mod.open_or_create_project(str(g_jp2), "rpgmaker")
            (Path(p_jp2.dir) / "cover.png").write_bytes(rich_png)
            p_jp2.save_meta(rj_code="RJ258362", cover="cover.png", cover_is_icon=False, title_zh="夏日狂想曲")
            # 存量未显式写 cover_source 的正常本地图在 stats() 中兼容推导为 local
            self.assertEqual(p_jp2.stats().get("cover_source"), "local")

            p_miss = project_mod.open_or_create_project(str(g_miss), "renpy")
            (Path(p_miss.dir) / "cover.png").write_bytes(rich_png)
            p_miss.save_meta(cover="cover.png", cover_is_icon=False, cover_source="local", title_zh="未收录作品")

            p_man = project_mod.open_or_create_project(str(g_man), "renpy")
            (Path(p_man.dir) / "cover.png").write_bytes(rich_png)
            p_man.save_meta(cover="cover.png", cover_is_icon=False, cover_source="manual", title_zh="手动封面")
            self.assertEqual(p_man.stats().get("cover_source"), "manual")

            # 1) resolve_chinese_titles 升级 local -> dlsite，且保护 manual 不动
            with patch("core.library.title_translator.search_metadata", return_value=dl_agg) as mock_search:
                res = resolve_chinese_titles([p_jp, p_man], settings_cfg={}, use_online_db=True)
                self.assertEqual(res["covers_updated"], 1)
                self.assertEqual(p_jp.meta.get("cover_source"), "dlsite")
                self.assertEqual(p_jp.stats().get("cover_source"), "dlsite")
                self.assertEqual(p_man.meta.get("cover_source"), "manual")
                mock_search.assert_called_once()

            # compute_safe_meta_patch 即使 allow_upgrade_local=True 也不得覆盖 manual
            man_patch = compute_safe_meta_patch(p_man, dl_agg["results"][0], apply_cover=True, allow_upgrade_local=True)
            self.assertEqual(man_patch["cover_url"], "")

            # 2) 单款后台自动补全 auto_apply_best_online_match 同样可升级 local -> dlsite
            with patch("core.library.batch_scrape.search_metadata", return_value=dl_agg):
                self.assertTrue(auto_apply_best_online_match(p_jp2, timeout=2.0))
                self.assertEqual(p_jp2.meta.get("cover_source"), "dlsite")

            # 3) 权威库无匹配且无瞬时错误 -> 记录冷却，非 force 跳过，force=True 重新查询
            with (
                patch("core.library.title_translator.search_metadata", return_value={"results": [], "errors": {}}) as mock_miss,
                patch("core.library.extra_scrapers.scrape_bing_images", return_value=[{"cover_url": dl_url, "preferred": True, "relevance": 3}]) as mock_bing,
            ):
                resolve_chinese_titles([p_miss], settings_cfg={}, use_online_db=True, bing_cover_fallback=True)
                self.assertEqual(mock_miss.call_count, 1)
                mock_bing.assert_not_called()
                self.assertGreater(float(p_miss.meta.get("auth_cover_checked_at") or 0.0), 0.0)
                self.assertEqual(p_miss.meta.get("cover_source"), "local")

                # 冷却期内非 force 不再重复查询
                resolve_chinese_titles([p_miss], settings_cfg={}, use_online_db=True, force=False)
                self.assertEqual(mock_miss.call_count, 1)

                # force=True 忽略冷却重新查询
                resolve_chinese_titles([p_miss], settings_cfg={}, use_online_db=True, force=True)
                self.assertEqual(mock_miss.call_count, 2)

    def test_bing_blocks_profile_images_and_short_single_token(self):
        """Bing 搜图拦截 /profile_images/ 等非封面路径，并对剔除通用词后仅剩短单词元的标题限权 rel<=1。"""
        import urllib.parse
        from core.library import extra_scrapers as es

        def _card(host, path, t):
            u = urllib.parse.urlunsplit(("https", host, path, "", ""))
            raw = f'{{"murl":"{u}","t":"{t}","purl":""}}'.replace('"', "&quot;")
            return f'<a class="iusc" m="{raw}"></a>'

        html_body = "".join([
            _card("cdn.test", "/profile_images/12345/avatar_400x400.jpg", "Some Long Game Title"),
            _card("cdn.test", "/covers/some_long_game_title.jpg", "Some Long Game Title"),
        ])
        with patch("core.library.extra_scrapers._http_get_text_retry", return_value=html_body):
            res = es.scrape_bing_images("Some Long Game Title", timeout=2.0, limit=5)
            self.assertEqual(len(res), 1)
            self.assertIn("/covers/", res[0]["cover_url"])

        # 单短词元（Ria game -> ["ria"]）不得给 rel >= 2
        self.assertLessEqual(
            es._bing_candidate_relevance(["Ria game"], "https://cdn.test/ria.jpg", "Ria capybara", ""),
            1,
        )

    def test_jp_cover_upgrades_from_steam_to_dlsite_preserving_zh(self):
        """先用 Steam 展示后，DLsite 命中精确 same 时自动换用 DLsite 封面并保留既有 Steam 中文标题。"""
        from core.library.title_translator import upgrade_jp_covers_from_dlsite

        proj_root = self.tmp / "projects_dl_up"
        proj_root.mkdir()
        g_jp = self.tmp / "あまえんぼ"
        g_en = self.tmp / "Amber Horizon"
        g_jp.mkdir()
        g_en.mkdir()
        good_png = _make_rich_png((560, 420))
        dl_url = _u("img.dlsite.jp", "/RJ01000002_img_main.png")
        identity = {"original_title": "あまえんぼ", "developer": "Test Studio"}

        with (
            patch.object(common_mod, "PROJECTS_DIR", str(proj_root)),
            patch.object(project_mod, "PROJECTS_DIR", str(proj_root)),
            patch.object(scraper_mod, "_urlopen_read", return_value=(good_png, "image/png", dl_url)),
            patch(
                "core.library.metadata_scraper.search_dlsite_by_keyword",
                return_value=[{
                    **identity,
                    "source": "dlsite",
                    "external_id": "RJ01000002",
                    "rj_code": "RJ01000002",
                    "title_zh": "DLsite译名",
                    "title_zh_kind": "official",
                    "title_zh_locale": "zh-CN",
                    "cover_url": dl_url,
                }],
            ) as mock_dl,
        ):
            p_jp = project_mod.open_or_create_project(str(g_jp), "rpgmaker")
            p_jp.save_meta(
                **identity, title_zh="Steam简中名", title_zh_source="steam", title_zh_kind="official",
                cover_source="steam", cover_url_remote=_u("shared.akamai.steamstatic.com", "/s.png"),
            )
            p_en = project_mod.open_or_create_project(str(g_en), "renpy")
            p_en.save_meta(title_zh="琥珀地平线", cover_source="steam", cover_url_remote=_u("shared.akamai.steamstatic.com", "/e.png"))

            res = upgrade_jp_covers_from_dlsite([p_jp, p_en], timeout=5.0)
            self.assertEqual(res["checked"], 1)
            self.assertEqual(res["upgraded"], 1)
            self.assertEqual(p_jp.meta.get("cover_source"), "dlsite")
            self.assertEqual(p_jp.meta.get("rj_code"), "RJ01000002")
            self.assertEqual(p_jp.meta.get("title_zh"), "Steam简中名")
            self.assertEqual(p_jp.meta.get("title_zh_source"), "steam")
            self.assertEqual(p_en.meta.get("cover_source"), "steam")
            mock_dl.assert_called_once()

            # 手动封面保护与 7 天冷却期跳过
            p_man = project_mod.open_or_create_project(str(self.tmp / "あまえんぼ2"), "rpgmaker")
            (Path(p_man.dir) / "cover.png").write_bytes(good_png)
            p_man.save_meta(cover="cover.png", cover_source="manual")
            p_cool = project_mod.open_or_create_project(str(self.tmp / "あまえんぼ3"), "rpgmaker")
            p_cool.save_meta(cover_source="steam", dlsite_upgrade_checked_at=time.time())
            res2 = upgrade_jp_covers_from_dlsite([p_man, p_cool], timeout=5.0)
            self.assertEqual(res2["checked"], 0)
            self.assertEqual(res2["skipped_manual"], 1)
            self.assertEqual(res2["skipped_cooldown"], 1)
            self.assertEqual(p_man.meta.get("cover_source"), "manual")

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
