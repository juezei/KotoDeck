"""封面质量和下载回退回归测试。"""
import io
from pathlib import Path
import unittest
from unittest.mock import patch

from PIL import Image

import core.common as common_mod
from core.library import metadata_scraper as scraper_mod
import core.library.project as project_mod
from core.library.title_translator import resolve_chinese_titles
from tests.import_pipeline_support import (
    ImportPipelineFixture,
    make_rich_png as _make_rich_png,
    source_url as _u,
)


class CoverFallbackTests(ImportPipelineFixture, unittest.TestCase):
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
