"""封面与译名抓取增强回归测试：本地精确锚点、Steam 616x353 优先与回退、DLsite 样品图、LLM 隐藏检索词、框选截屏设封面。"""
import http.client
from http.server import ThreadingHTTPServer
import io
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.error
import urllib.parse

from PIL import Image, ImageDraw

import core.common as common_mod
from core.library import metadata_scraper as scraper_mod
import core.library.project as project_mod
from core.library.chinese_detector import is_polluted_dir_title
from core.library.http_client import source_circuit
from core.library.local_anchors import extract_local_game_anchors
from core.library.scrape_matcher import evaluate_scrape_candidates
from core.library.title_translator import resolve_chinese_titles
from server import app as server_app


def _make_rich_png(size: tuple[int, int]) -> bytes:
    img = Image.new("RGB", size, (35, 55, 95))
    draw = ImageDraw.Draw(img)
    w, h = size
    for i in range(0, w, max(1, w // 10)):
        draw.rectangle([i, 0, i + w // 10, h], fill=((i * 29) % 240, (i * 43 + 40) % 240, (i * 61 + 70) % 240))
    draw.ellipse([w // 4, h // 4, 3 * w // 4, 3 * h // 4], fill=(240, 195, 75))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _u(host: str, path: str, query: str = "") -> str:
    return urllib.parse.urlunsplit(("https", host, path, query, ""))


class ScrapeEnhancementsTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.proj_root = self.tmp / "projects"
        self.proj_root.mkdir()
        self._orig_dlsite_until = scraper_mod._DLSITE_GEO_BLOCKED_UNTIL
        scraper_mod._DLSITE_GEO_BLOCKED_UNTIL = 0.0
        source_circuit.reset()

    def tearDown(self):
        scraper_mod._DLSITE_GEO_BLOCKED_UNTIL = self._orig_dlsite_until
        source_circuit.reset()
        self._tmp.cleanup()

    def test_local_anchors_extract_steam_appid_rj_and_unity_app_info(self):
        """入库只读挖掘 steam_appid.txt、README 中 RJ 号与 Unity app.info 真实开发商/原名。"""
        gdir = self.tmp / "RenamedFolder"
        (gdir / "Game_Data").mkdir(parents=True)
        (gdir / "steam_appid.txt").write_text("2495450\n", encoding="utf-8")
        (gdir / "README.txt").write_text("作品页：RJ01234567\n", encoding="utf-8")
        (gdir / "Game_Data" / "app.info").write_text("Dojin Otome\nWinter Memories\n", encoding="utf-8")

        anchors = extract_local_game_anchors(str(gdir), "unity")
        self.assertEqual(anchors["steam_app_id"], "2495450")
        self.assertEqual(anchors["rj_code"], "RJ01234567")
        self.assertEqual(anchors["developer"], "Dojin Otome")
        self.assertEqual(anchors["internal_title"], "Winter Memories")

        with (
            patch.object(common_mod, "PROJECTS_DIR", str(self.proj_root)),
            patch.object(project_mod, "PROJECTS_DIR", str(self.proj_root)),
        ):
            proj = project_mod.open_or_create_project(str(gdir), "unity")
            self.assertEqual(proj.meta.get("steam_app_id"), "2495450")
            self.assertEqual(proj.meta.get("rj_code"), "RJ01234567")
            self.assertEqual(proj.meta.get("developer"), "Dojin Otome")
            self.assertIn("Winter Memories", proj.meta.get("aliases") or [])
            self.assertEqual(proj.stats().get("steam_app_id"), "2495450")

    def test_steam_appid_direct_lookup_and_capsule_616x353_404_fallback(self):
        """携带 steam_app_id 时直查 AppDetails 并按 AppID 精准匹配；616x353 遇 404 自动回退 header.jpg。"""
        def _fake_get_json(url: str, timeout: float = 6.0, headers=None):
            if "l=schinese" in url:
                return {
                    "2495450": {
                        "success": True,
                        "data": {
                            "name": "冬日狂想曲",
                            "developers": ["Dojin Otome"],
                            "header_image": _u("shared.akamai.steamstatic.com", "/store_item_assets/steam/apps/2495450/header.jpg"),
                        },
                    }
                }
            return {
                "2495450": {
                    "success": True,
                    "data": {"name": "Winter Memories"},
                }
            }

        with patch.object(scraper_mod, "_http_get_json", side_effect=_fake_get_json):
            agg = scraper_mod.search_metadata(
                query="TotallyUnrelatedFolder",
                sources=["steam"],
                target_meta={"name": "TotallyUnrelatedFolder", "steam_app_id": "2495450"},
            )
        self.assertEqual(len(agg["results"]), 1)
        cand = agg["results"][0]
        self.assertEqual(cand["title_zh"], "冬日狂想曲")
        self.assertEqual(cand["developer"], "Dojin Otome")
        self.assertTrue(cand["cover_url"].endswith("/capsule_616x353.jpg"))

        ev = evaluate_scrape_candidates({"name": "TotallyUnrelatedFolder", "steam_app_id": "2495450"}, agg["results"])
        self.assertEqual(ev["status"], "matched")
        self.assertEqual(ev["candidates"][0]["score"], 100)

        # 下载 capsule_616x353.jpg 遇到 404 时应无缝回退至 header.jpg
        gdir = self.tmp / "SteamFallback"
        gdir.mkdir()
        good_png = _make_rich_png((460, 215))
        cap_url = _u("shared.akamai.steamstatic.com", "/store_item_assets/steam/apps/2495450/capsule_616x353.jpg")
        hdr_url = _u("shared.akamai.steamstatic.com", "/store_item_assets/steam/apps/2495450/header.jpg")

        def _fake_read(req, **kwargs):
            if "capsule_616x353.jpg" in req.full_url:
                raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)
            return good_png, "image/png", req.full_url

        with (
            patch.object(common_mod, "PROJECTS_DIR", str(self.proj_root)),
            patch.object(project_mod, "PROJECTS_DIR", str(self.proj_root)),
            patch.object(scraper_mod, "_urlopen_read", side_effect=_fake_read),
            patch.object(scraper_mod, "_fetch_steam_header_image", return_value=""),
        ):
            proj = project_mod.open_or_create_project(str(gdir), "unity")
            fname = scraper_mod.download_cover_to_project(proj, cap_url, reject_low_quality=True, cover_source="steam")
            self.assertRegex(fname, r"^cover\.[0-9a-f]{32}\.png$")
            self.assertEqual(proj.meta.get("cover_url_remote"), hdr_url)
            self.assertEqual(proj.meta.get("cover_source"), "steam")

    def test_dlsite_returns_sample_covers_for_gallery(self):
        """scrape_dlsite 透出最多 4 张去重后的官方样品图 sample_covers。"""
        fake_json = [{
            "work_name": "あまえんぼ",
            "maker_name": "Dojin Otome",
            "image_main": {"url": "//cdn.example.test/main.jpg"},
            "image_samples": [
                {"url": "//cdn.example.test/main.jpg"},
                {"url": "//cdn.example.test/smp1.jpg"},
                {"url": "//cdn.example.test/smp2.jpg"},
                {"url": "//cdn.example.test/smp3.jpg"},
                {"url": "//cdn.example.test/smp4.jpg"},
                {"url": "//cdn.example.test/smp5.jpg"},
            ],
        }]
        with patch.object(scraper_mod, "_http_get_json", return_value=fake_json):
            items = scraper_mod.scrape_dlsite("RJ01000001")
        self.assertEqual(len(items), 1)
        self.assertEqual(len(items[0]["sample_covers"]), 4)
        self.assertEqual(items[0]["sample_covers"][0], _u("cdn.example.test", "/smp1.jpg"))

    def test_hidden_search_title_prefers_llm_over_google_when_configured(self):
        """配置了可用 LLM 时，隐藏检索词优先走一次批量 LLM 润色，不触发 Google 翻译，且绝不写入 title_zh。"""
        gdir = self.tmp / "YARISUTEMESUBUTA"
        gdir.mkdir()
        with (
            patch.object(common_mod, "PROJECTS_DIR", str(self.proj_root)),
            patch.object(project_mod, "PROJECTS_DIR", str(self.proj_root)),
        ):
            proj = project_mod.open_or_create_project(str(gdir), "rpgmaker")
            cfg = {"api_key": "sk-test-valid", "api_base": _u("api.example.test", "/v1"), "model": "gpt-4o-mini"}
            llm_reply = json.dumps({proj.id: "用完就丢的雌猪 催眠母猪"}, ensure_ascii=False)
            with (
                patch("core.library.title_translator.search_metadata", return_value={"results": [], "errors": {}}),
                patch("core.library.title_translator.call_llm", return_value=llm_reply) as mock_llm,
                patch("core.library.title_translator.google_translate") as mock_gt,
            ):
                res = resolve_chinese_titles(
                    [proj],
                    settings_cfg=cfg,
                    use_online_db=True,
                    allow_machine_translate=False,
                    fill_search_title_zh=True,
                )
            mock_llm.assert_called_once()
            mock_gt.assert_not_called()
            self.assertEqual(res["updated"], 0)
            self.assertEqual(res["search_titles_updated"], 1)
            self.assertEqual(proj.meta.get("title_zh", ""), "")
            self.assertEqual(proj.meta.get("search_title_zh"), "用完就丢的雌猪 催眠母猪")

    def test_capture_cover_and_update_search_title_zh_http_routes(self):
        """POST /capture-cover 落盘并标 manual；支持取消；POST /update-meta 支持保存 search_title_zh。"""
        gdir = self.tmp / "CaptureCoverGame"
        gdir.mkdir()
        with (
            patch.object(common_mod, "PROJECTS_DIR", str(self.proj_root)),
            patch.object(project_mod, "PROJECTS_DIR", str(self.proj_root)),
        ):
            proj = project_mod.open_or_create_project(str(gdir), "generic")
            srv = ThreadingHTTPServer(("127.0.0.1", 0), server_app.Handler)
            port = srv.server_address[1]
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                hdrs = {"Content-Type": "application/json", "X-NT-Token": server_app.API_TOKEN}
                with patch("core.ocr.screen_ocr.capture_screen_region_detailed", return_value={"status": "cancelled", "image_bytes": None}):
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                    conn.request("POST", f"/api/projects/{proj.id}/capture-cover", body=b"{}", headers=hdrs)
                    r_cancel = conn.getresponse()
                    d_cancel = json.loads(r_cancel.read().decode("utf-8"))
                    conn.close()
                    self.assertEqual(r_cancel.status, 200)
                    self.assertTrue(d_cancel["result"]["cancelled"])

                png_bytes = _make_rich_png((800, 450))
                with patch("core.ocr.screen_ocr.capture_screen_region_detailed", return_value={"status": "ok", "image_bytes": png_bytes}):
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                    conn.request("POST", f"/api/projects/{proj.id}/capture-cover", body=b"{}", headers=hdrs)
                    r_ok = conn.getresponse()
                    d_ok = json.loads(r_ok.read().decode("utf-8"))
                    conn.close()
                    self.assertEqual(r_ok.status, 200)
                    self.assertFalse(d_ok["result"]["cancelled"])
                    self.assertEqual(d_ok["project"]["cover_source"], "manual")
                    self.assertTrue(bool(project_mod.Project(proj.id).cover_path()))

                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
                conn.request(
                    "POST",
                    f"/api/projects/{proj.id}/update-meta",
                    body=json.dumps({"search_title_zh": "隐藏检索别名", "steam_app_id": "123456"}).encode("utf-8"),
                    headers=hdrs,
                )
                r_upd = conn.getresponse()
                d_upd = json.loads(r_upd.read().decode("utf-8"))
                conn.close()
                self.assertEqual(r_upd.status, 200)
                self.assertEqual(d_upd["project"]["search_title_zh"], "隐藏检索别名")
                self.assertEqual(d_upd["project"]["steam_app_id"], "123456")
            finally:
                srv.shutdown()
                srv.server_close()

    def test_container_dir_regex_does_not_clobber_normal_titles_like_test_work(self):
        """收紧容器目录正则：拦截「KotoDeck测试」「测试目录」，但不误伤「测试作品」「心理测试」。"""
        self.assertFalse(is_polluted_dir_title("测试作品", ""))
        self.assertFalse(is_polluted_dir_title("恋爱心理测试", ""))
        self.assertTrue(is_polluted_dir_title("KotoDeck测试", ""))
        self.assertTrue(is_polluted_dir_title("测试目录", ""))
        self.assertTrue(is_polluted_dir_title("中文测试样本", ""))

    def test_hidden_search_title_batches_google_and_falls_back_to_youdao_and_mymemory_on_429(self):
        """无 LLM 时合并批量请求；Google 429 触发熔断并自动回退有道 -> MyMemory 补全 search_title_zh。"""
        from core.library import search_title_helper as sth

        g1 = self.tmp / "Agent 17"
        g2 = self.tmp / "The Pet Whisperer"
        g3 = self.tmp / "あ、幽霊"
        for d in (g1, g2, g3):
            d.mkdir()
        with (
            patch.object(common_mod, "PROJECTS_DIR", str(self.proj_root)),
            patch.object(project_mod, "PROJECTS_DIR", str(self.proj_root)),
        ):
            p1 = project_mod.open_or_create_project(str(g1), "renpy")
            p2 = project_mod.open_or_create_project(str(g2), "rpgmaker")
            p3 = project_mod.open_or_create_project(str(g3), "rpgmaker")

            # 1) Google 返回 429 -> 立即熔断并无感回退有道批量翻译
            err_429 = urllib.error.HTTPError("https://example.invalid", 429, "Too Many Requests", {}, None)
            youdao_map = {
                "Agent 17": "特工17",
                "The Pet Whisperer": "宠物语者",
                "あ、幽霊": "啊，幽灵",
            }

            def _fake_youdao_read(req, **kw):
                body = (req.data or b"").decode("utf-8", errors="ignore")
                qs = urllib.parse.parse_qs(body)
                lines = [ln.strip() for ln in (qs.get("inputtext") or [""])[0].splitlines() if ln.strip()]
                translated = "\n".join(youdao_map.get(ln, ln) for ln in lines)
                raw_html = f'<ul id="translateResult"><li>{translated}</li></ul>'.encode("utf-8")
                return raw_html, "text/html", req.full_url

            with (
                patch("core.library.title_translator.search_metadata", return_value={"results": [], "errors": {}}),
                patch("core.library.title_translator.google_translate", side_effect=err_429) as mock_gt,
                patch.object(sth, "urlopen_read_with_retry", side_effect=_fake_youdao_read) as mock_http,
            ):
                res = resolve_chinese_titles(
                    [p1, p2, p3],
                    settings_cfg={},
                    use_online_db=True,
                    allow_machine_translate=False,
                    fill_search_title_zh=True,
                )
            # 遇 429 后熔断，仅调用 1 次 Google 即跳过后续语种的 Google 调用
            self.assertEqual(mock_gt.call_count, 1)
            self.assertTrue(source_circuit.is_open("google_translate"))
            self.assertEqual(mock_http.call_count, 2)
            self.assertEqual(res["updated"], 0)
            self.assertEqual(res["search_titles_updated"], 3)
            self.assertEqual(p1.meta.get("title_zh", ""), "")
            self.assertEqual(p1.meta.get("search_title_zh"), "特工17")
            self.assertEqual(p2.meta.get("search_title_zh"), "宠物语者")
            self.assertEqual(p3.meta.get("search_title_zh"), "啊，幽灵")

            # 2) 有道失败时继续回退 MyMemory 批量翻译
            source_circuit.reset()
            g4 = self.tmp / "Mystery Manor"
            g4.mkdir()
            p4 = project_mod.open_or_create_project(str(g4), "renpy")
            mm_json = json.dumps({"responseStatus": 200, "responseData": {"translatedText": "神秘庄园"}}, ensure_ascii=False).encode("utf-8")

            def _fake_youdao_fail_mm_ok(req, **kw):
                if "youdao" in req.full_url:
                    raise TimeoutError("youdao timeout")
                return mm_json, "application/json", req.full_url

            with (
                patch.object(sth, "urlopen_read_with_retry", side_effect=_fake_youdao_fail_mm_ok),
            ):
                got = sth.fill_hidden_search_title_zh(p4, "Mystery Manor", google_translate_fn=lambda *a, **k: (_ for _ in ()).throw(err_429))
            self.assertEqual(got, "神秘庄园")
            self.assertEqual(p4.meta.get("search_title_zh"), "神秘庄园")


if __name__ == "__main__":
    unittest.main()
