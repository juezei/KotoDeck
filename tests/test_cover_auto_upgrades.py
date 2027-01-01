"""封面来源、自动升级和人工保护回归测试。"""
import os
from pathlib import Path
import time
import unittest
from unittest.mock import patch

import core.common as common_mod
from core.library import metadata_scraper as scraper_mod
import core.library.project as project_mod
from core.library.title_translator import resolve_chinese_titles
from tests.import_pipeline_support import (
    ImportPipelineFixture,
    make_rich_png as _make_rich_png,
    source_url as _u,
)


class CoverAutoUpgradeTests(ImportPipelineFixture, unittest.TestCase):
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
