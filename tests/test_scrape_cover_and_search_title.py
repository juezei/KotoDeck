"""入库封面与译名抓取修复及隐藏式 Google 翻译检索名（search_title_zh）回归测试。"""
import http.client
from http.server import ThreadingHTTPServer
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.parse

from PIL import Image, ImageDraw

import core.common as common_mod
from core.library import dlsite_cover_upgrader as dl_up_mod
from core.library import extra_scrapers as extra_mod
from core.library import metadata_scraper as scraper_mod
import core.library.project as project_mod
from core.library.analytics import batch_scrape_projects
from core.library.catalog import GameCatalog
from core.library.collections import match_project_rules
from core.library.cover_extractor import extract_and_save_auto_cover
from core.library.game_inspector import (
    is_confirmed_local_chinese_title,
    is_likely_japanese_title,
)
from core.library.http_client import source_circuit
from core.library.title_translator import resolve_chinese_titles
from server import app as server_app


def _make_rich_png(size: tuple[int, int]) -> bytes:
    img = Image.new("RGB", size, (25, 45, 85))
    draw = ImageDraw.Draw(img)
    w, h = size
    for i in range(0, w, max(1, w // 10)):
        draw.rectangle([i, 0, i + w // 10, h], fill=((i * 23) % 240, (i * 41 + 50) % 240, (i * 59 + 80) % 240))
    draw.ellipse([w // 4, h // 4, 3 * w // 4, 3 * h // 4], fill=(235, 190, 70))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class ScrapeCoverAndSearchTitleTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.proj_root = self.tmp / "projects"
        self.proj_root.mkdir()
        self._orig_dlsite_until = scraper_mod._DLSITE_GEO_BLOCKED_UNTIL
        scraper_mod._DLSITE_GEO_BLOCKED_UNTIL = 0.0
        source_circuit.reset()

    def tearDown(self):
        dl_up_mod._DLSITE_IDLE_EVENT.wait(timeout=5.0)
        scraper_mod._DLSITE_GEO_BLOCKED_UNTIL = self._orig_dlsite_until
        source_circuit.reset()
        self._tmp.cleanup()

    def test_hidden_google_search_title_zh_stored_only_for_search(self):
        """权威库无译名时默认不写 title_zh，但用 Google 翻译生成隐藏 search_title_zh 供中文检索且不入库。"""
        gdir = self.tmp / "Unknown Shadow Chronicle"
        gdir.mkdir()
        with (
            patch.object(common_mod, "PROJECTS_DIR", str(self.proj_root)),
            patch.object(project_mod, "PROJECTS_DIR", str(self.proj_root)),
        ):
            proj = project_mod.open_or_create_project(str(gdir), "renpy")
            srv = ThreadingHTTPServer(("127.0.0.1", 0), server_app.Handler)
            port = srv.server_address[1]
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                hdrs = {"Content-Type": "application/json", "X-NT-Token": server_app.API_TOKEN}
                body = json.dumps({
                    "project_ids": [proj.id],
                    "use_online_db": True,
                    "allow_machine_translate": False,
                    "bing_cover_fallback": False,
                    "dlsite_bg_upgrade": False,
                }).encode("utf-8")
                with (
                    patch("core.library.title_translator.search_metadata", return_value={"results": [], "errors": {}}),
                    patch("core.library.title_translator.google_translate", return_value="未知暗影编年史") as mock_gt,
                ):
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                    conn.request("POST", "/api/library/translate-titles", body=body, headers=hdrs)
                    resp = conn.getresponse()
                    data = json.loads(resp.read().decode("utf-8"))
                    conn.close()
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(data["result"]["updated"], 0)
                    self.assertEqual(data["result"]["search_titles_updated"], 1)
                    mock_gt.assert_called_once()

                    # 二次请求时已有 search_title_zh，不再重复调用 Google 翻译
                    conn2 = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                    conn2.request("POST", "/api/library/translate-titles", body=body, headers=hdrs)
                    resp2 = conn2.getresponse()
                    resp2.read()
                    conn2.close()
                    self.assertEqual(mock_gt.call_count, 1)

                fresh = project_mod.Project(proj.id)
                self.assertEqual(fresh.meta.get("title_zh", ""), "")
                self.assertEqual(fresh.meta.get("search_title_zh", ""), "未知暗影编年史")
                self.assertNotIn("未知暗影编年史", fresh.meta.get("aliases") or [])
                stats = fresh.stats()
                self.assertEqual(stats["title_zh"], "")
                self.assertEqual(stats["search_title_zh"], "未知暗影编年史")
                # 智能合集 keyword 规则能通过隐藏中文名命中
                self.assertTrue(match_project_rules(stats, {"keyword": "暗影编年史"}))
                # 绝不污染本地名称库 game_catalog.db
                cat = GameCatalog()
                self.assertEqual(cat.search(query="未知暗影编年史"), [])
            finally:
                srv.shutdown()
                srv.server_close()

    def test_pure_kanji_japanese_title_routes_to_l2_and_dlsite_priority(self):
        """纯汉字日文（如「時姦勇者」）不误判为已确认中文名，正常走 L2 与 DLsite 优先轨。"""
        self.assertFalse(is_confirmed_local_chinese_title("時姦勇者"))
        self.assertFalse(is_confirmed_local_chinese_title("清掃員伝説"))
        self.assertTrue(is_likely_japanese_title("時姦勇者"))
        self.assertTrue(is_confirmed_local_chinese_title("苍色之光与魔剑锻造师"))
        self.assertFalse(is_likely_japanese_title("苍色之光与魔剑锻造师"))

        gdir = self.tmp / "時姦勇者"
        gdir.mkdir()
        dl_url = urllib.parse.urlunsplit(("https", "img.dlsite.jp", "/RJ01000099_img_main.png", "", ""))
        st_url = urllib.parse.urlunsplit(("https", "shared.akamai.steamstatic.com", "/s.png", "", ""))
        good_png = _make_rich_png((560, 420))
        agg = {
            "results": [
                {"source": "steam", "external_id": "10", "original_title": "時姦勇者", "title_zh": "时停勇者", "cover_url": st_url},
                {"source": "dlsite", "external_id": "RJ01000099", "rj_code": "RJ01000099", "original_title": "時姦勇者", "title_zh": "", "cover_url": dl_url},
            ],
            "errors": {},
        }
        with (
            patch.object(common_mod, "PROJECTS_DIR", str(self.proj_root)),
            patch.object(project_mod, "PROJECTS_DIR", str(self.proj_root)),
            patch("core.library.title_translator.search_metadata", return_value=agg) as mock_search,
            patch.object(scraper_mod, "_urlopen_read", side_effect=lambda req, **kw: (good_png, "image/png", req.full_url)),
        ):
            proj = project_mod.open_or_create_project(str(gdir), "rpgmaker")
            self.assertEqual(proj.meta.get("title_zh", ""), "")
            res = resolve_chinese_titles([proj], settings_cfg={}, use_online_db=True)
            mock_search.assert_called_once()
            self.assertEqual(res["updated"], 1)
            self.assertEqual(proj.meta.get("title_zh"), "时停勇者")
            self.assertEqual(proj.meta.get("cover_source"), "dlsite")

    def test_manual_gallery_cover_marked_manual_and_protected_from_dlsite_upgrade(self):
        """在线画廊选图（metadata-apply 与 cover_url）必须标记 cover_source='manual' 且不被 DLsite 自动覆盖。"""
        gdir = self.tmp / "あまえんぼ"
        gdir.mkdir()
        good_png = _make_rich_png((560, 420))
        picked_url = urllib.parse.urlunsplit(("https", "cdn.example.test", "/picked.png", "", ""))
        with (
            patch.object(common_mod, "PROJECTS_DIR", str(self.proj_root)),
            patch.object(project_mod, "PROJECTS_DIR", str(self.proj_root)),
            patch.object(scraper_mod, "_urlopen_read", return_value=(good_png, "image/png", picked_url)),
        ):
            p1 = project_mod.open_or_create_project(str(gdir), "rpgmaker")
            gdir2 = self.tmp / "あまえんぼ冬"
            gdir2.mkdir()
            p2 = project_mod.open_or_create_project(str(gdir2), "rpgmaker")

            srv = ThreadingHTTPServer(("127.0.0.1", 0), server_app.Handler)
            port = srv.server_address[1]
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                hdrs = {"Content-Type": "application/json", "X-NT-Token": server_app.API_TOKEN}
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                conn.request(
                    "POST",
                    f"/api/projects/{urllib.parse.quote(p1.id)}/metadata-apply",
                    body=json.dumps({"source": "steam", "original_title": "あまえんぼ", "cover_url": picked_url, "apply_cover": True}).encode("utf-8"),
                    headers=hdrs,
                )
                r1 = conn.getresponse()
                r1.read()
                self.assertEqual(r1.status, 200)

                conn.request(
                    "POST",
                    f"/api/projects/{urllib.parse.quote(p2.id)}/cover",
                    body=json.dumps({"cover_url": picked_url}).encode("utf-8"),
                    headers=hdrs,
                )
                r2 = conn.getresponse()
                r2.read()
                self.assertEqual(r2.status, 200)
                conn.close()
            finally:
                srv.shutdown()
                srv.server_close()

            self.assertEqual(project_mod.Project(p1.id).meta.get("cover_source"), "manual")
            self.assertEqual(project_mod.Project(p2.id).meta.get("cover_source"), "manual")
            with patch("core.library.metadata_scraper.search_dlsite_by_keyword") as mock_dl:
                up = dl_up_mod.upgrade_jp_covers_from_dlsite([project_mod.Project(p1.id), project_mod.Project(p2.id)], force=True)
                self.assertEqual(up["skipped_manual"], 2)
                mock_dl.assert_not_called()

    def test_scrape_itchio_parses_nested_divs_with_browser_ua(self):
        """itch.io 真实嵌套 div 结构可准确解析多条游戏封面，且不覆写浏览器 UA。"""
        img1 = urllib.parse.urlunsplit(("https", "img.itch.zone", "/aW1nLzEucG5n/original/1.png", "", ""))
        img2 = urllib.parse.urlunsplit(("https", "img.itch.zone", "/aW1nLzIucG5n/original/2.png", "", ""))
        nested_html = (
            '<div class="game_grid_widget">'
            '<div data-game_id="1001" class="game_cell has_cover">'
            f'<div class="game_thumb"><a class="thumb_link"><img data-lazy_src="{img1}" /></a></div>'
            '<div class="game_cell_data">'
            '<div class="game_title"><a href="#scarlet" class="title game_link">Scarlet Law</a></div>'
            '<div class="game_text">Desc</div>'
            '<div class="game_author"><a href="#author-a">Studio A</a></div>'
            '</div></div>'
            '<div class="game_cell has_cover" data-game_id="1002">'
            f'<div class="game_thumb"><img src="{img2}" /></div>'
            '<div class="game_cell_data">'
            '<div class="game_title"><a class="game_link title" href="#a17">Agent 17</a></div>'
            '<div class="game_author"><a href="#author-b">Studio B</a></div>'
            '</div></div></div>'
        )
        seen_headers = []

        def _fake_get(url, timeout=6.0, max_bytes=256 * 1024, headers=None):
            seen_headers.append(headers)
            return nested_html

        with patch.object(extra_mod, "_http_get_text_retry", side_effect=_fake_get):
            items = extra_mod.scrape_itchio("Scarlet Law", limit=5)
        self.assertEqual(len(items), 2)
        self.assertEqual(items[0]["original_title"], "Scarlet Law")
        self.assertEqual(items[0]["developer"], "Studio A")
        self.assertEqual(items[0]["cover_url"], img1)
        self.assertEqual(items[1]["original_title"], "Agent 17")
        self.assertEqual(items[1]["cover_url"], img2)
        self.assertEqual(seen_headers, [None])

    def test_dlsite_bg_upgrade_queue_processes_multiple_chunks_without_dropping(self):
        """分片连续入队时 DLsite 后台升级工作线程排队处理全部批次，不因锁占用丢弃后续批次。"""
        g1 = self.tmp / "あまえんぼ"
        g2 = self.tmp / "時姦勇者"
        g1.mkdir()
        g2.mkdir()
        started_first = threading.Event()
        release_first = threading.Event()
        processed_ids: list[str] = []

        def _fake_upgrade(projs, timeout=10.0, force=False):
            for p in projs:
                if not processed_ids:
                    started_first.set()
                    release_first.wait(timeout=3.0)
                processed_ids.append(p.id)
            return {"checked": len(projs), "upgraded": 0}

        with (
            patch.object(common_mod, "PROJECTS_DIR", str(self.proj_root)),
            patch.object(project_mod, "PROJECTS_DIR", str(self.proj_root)),
            patch.object(dl_up_mod, "upgrade_jp_covers_from_dlsite", side_effect=_fake_upgrade),
        ):
            p1 = project_mod.open_or_create_project(str(g1), "rpgmaker")
            p2 = project_mod.open_or_create_project(str(g2), "rpgmaker")

            self.assertTrue(dl_up_mod.enqueue_dlsite_bg_upgrade([p1]))
            self.assertTrue(started_first.wait(timeout=3.0))
            # 第一批运行期间第二批到达，必须成功入队而非被非阻塞锁静默丢弃
            self.assertTrue(dl_up_mod.enqueue_dlsite_bg_upgrade([p2]))
            release_first.set()
            self.assertTrue(dl_up_mod._DLSITE_IDLE_EVENT.wait(timeout=5.0))
            self.assertEqual(processed_ids, [p1.id, p2.id])

    def test_rgss_local_title_extraction_and_batch_scrape_targets_icon_covers(self):
        """RGSS Graphics/Titles1 裸图可提取为本地封面；batch_scrape_projects 覆盖仅图标兜底项目。"""
        g_rgss = self.tmp / "RGSS_Sample"
        (g_rgss / "Graphics" / "Titles1").mkdir(parents=True)
        (g_rgss / "Graphics" / "Titles1" / "MainTitle.png").write_bytes(_make_rich_png((640, 480)))

        g_icon = self.tmp / "IconGame"
        g_icon.mkdir()

        with (
            patch.object(common_mod, "PROJECTS_DIR", str(self.proj_root)),
            patch.object(project_mod, "PROJECTS_DIR", str(self.proj_root)),
        ):
            p_rgss = project_mod.open_or_create_project(str(g_rgss), "rpgmaker_rgss")
            fname = extract_and_save_auto_cover(p_rgss, str(g_rgss))
            self.assertEqual(fname, "cover.png")
            self.assertFalse(p_rgss.meta.get("cover_is_icon"))
            self.assertEqual(p_rgss.meta.get("cover_source"), "local")

            p_icon = project_mod.open_or_create_project(str(g_icon), "unity")
            (Path(p_icon.dir) / "cover.png").write_bytes(_make_rich_png((256, 256)))
            p_icon.save_meta(cover="cover.png", cover_is_icon=True, title_zh="已有译名")

            good_url = urllib.parse.urlunsplit(("https", "cdn.steam.example", "/hd.png", "", ""))
            fake_search = {
                "results": [{"source": "steam", "original_title": "IconGame", "title_zh": "已有译名", "cover_url": good_url}],
                "errors": {},
            }
            with (
                patch("core.library.analytics.search_metadata", return_value=fake_search) as m_search,
                patch.object(scraper_mod, "_urlopen_read", return_value=(_make_rich_png((460, 215)), "image/png", good_url)),
            ):
                res = batch_scrape_projects([p_icon], only_missing=True, apply_cover=True)
                self.assertEqual(res["total"], 1)
                self.assertEqual(res["updated"], 1)
                m_search.assert_called_once()
                self.assertFalse(p_icon.meta.get("cover_is_icon"))
                self.assertEqual(p_icon.meta.get("cover_source"), "steam")


if __name__ == "__main__":
    unittest.main()
