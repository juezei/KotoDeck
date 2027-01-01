"""刮削来源查找、熔断与连接池回归测试。"""
from http.server import ThreadingHTTPServer
import threading
import time
import unittest
from unittest.mock import patch

from core.library import metadata_scraper as scraper_mod
from core.library.http_client import source_circuit
from tests.import_pipeline_support import (
    ImportPipelineFixture,
    source_url as _u,
)


class MetadataSourcesTests(ImportPipelineFixture, unittest.TestCase):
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
