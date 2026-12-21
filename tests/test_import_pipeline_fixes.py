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
                self.assertEqual(fname, "cover.png")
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
            bad_url = _u("cdn.ymgal.games", "/tiny_256x90.png")
            good_url = _u("cdn.steam.example", "/hd_460x215.png")
            fake_agg = {
                "results": [
                    {"source": "ymgal", "external_id": "1", "original_title": "Scarlet Law", "title_zh": "绯红之律", "cover_url": bad_url},
                    {"source": "steam", "external_id": "2", "original_title": "Scarlet Law", "title_zh": "绯红之律", "cover_url": good_url},
                ],
                "errors": {},
            }
            bad_bytes = _make_rich_png((256, 90))
            good_bytes = _make_rich_png((460, 215))

            def _fake_read(req, **kwargs):
                if "tiny_256x90" in req.full_url:
                    return bad_bytes, "image/png", req.full_url
                return good_bytes, "image/png", req.full_url

            with (
                patch("core.library.title_translator.search_metadata", return_value=fake_agg),
                patch.object(scraper_mod, "_urlopen_read", side_effect=_fake_read),
            ):
                res2 = resolve_chinese_titles([p2], settings_cfg={}, use_online_db=True)
                self.assertEqual(res2.get("covers_updated"), 1)
                self.assertEqual(p2.meta.get("cover_url_remote"), good_url)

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
                target_meta={"name": "Scarlet Law", "original_title": "Scarlet Law"},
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
        g1 = self.tmp / "Unknown Indie RPG"
        g2 = self.tmp / "Known Game"
        g1.mkdir()
        g2.mkdir()
        bing_url = _u("images.example.com", "/cover.png")
        good_png = _make_rich_png((460, 215))

        with patch.object(common_mod, "PROJECTS_DIR", str(proj_root)), patch.object(project_mod, "PROJECTS_DIR", str(proj_root)):
            p1 = project_mod.open_or_create_project(str(g1), "rpgmaker")
            p2 = project_mod.open_or_create_project(str(g2), "unity")

            with (
                patch("core.library.title_translator.search_metadata", return_value={"results": [], "errors": {}}),
                patch("core.library.extra_scrapers.scrape_bing_images", return_value=[{"source": "bing_img", "cover_url": bing_url, "title_zh": "不应写入的噪声标题"}]) as mock_bing,
                patch.object(scraper_mod, "_urlopen_read", return_value=(good_png, "image/png", bing_url)),
            ):
                res = resolve_chinese_titles([p1], settings_cfg={}, use_online_db=True, bing_cover_fallback=True)
                self.assertEqual(res["covers_updated"], 1)
                mock_bing.assert_called_once()
                self.assertEqual(p1.meta.get("cover_url_remote"), bing_url)
                self.assertFalse(p1.meta.get("title_zh"))

            # 权威库命中且下载封面成功时，不应触发 Bing 兜底
            auth_url = _u("cdn.steam.example", "/known.png")
            auth_agg = {
                "results": [{"source": "steam", "external_id": "9", "original_title": "Known Game", "title_zh": "已知游戏", "cover_url": auth_url}],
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

        http_client._conn_pool.clear()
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
            http_client._conn_pool.clear()
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
