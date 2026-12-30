"""离线回放 2026-12-23「封面名字对照」的项目与名称库快照。

样本编号见该目录的《接口测试对照报告》。项目字段摘自
测试输出/projects 下按 original_title 或作品编号定位的 meta.json，
名称库字段摘自测试输出/cache/catalog/game_catalog.db。候选字典按
刮削器的格式整理，原始站点响应未归档。公共条目仅用于人工复核。
"""

from contextlib import closing
from copy import deepcopy
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from core.library.batch_scrape_helpers import apply_safe_meta_patch
from core.library.catalog import GameCatalog
from core.library.dlsite_cover_upgrader import pick_best_zh_title
from core.library.metadata_scraper import search_metadata
from core.library.metadata_selection import is_anchored_store_image
from core.library.name_parser import normalize_title_key
from core.library.project import Project
from core.library.scrape_matcher import evaluate_scrape_candidates
from core.library.title_translator import resolve_chinese_titles
from core.library.title_candidates import adopt_title, manual_title_patch, remember_title_rows, title_revision
from server.routes_project_media import handle_project_media_post


# #43 洗脳学園。两个编号、开发商、译名和 DLsite 主图均来自同一项目快照。
# https://www.dlsite.com/maniax/work/=/product_id/RJ318008.html
# https://store.steampowered.com/app/3773380/
_BRAINWASHING_ACADEMY = {
    "original_title": "洗脳学園 ~呪人の壺~",
    "developer": "U-ROOM",
    "rj_code": "RJ318008",
    "steam_app_id": "3773380",
}
_BRAINWASHING_ACADEMY_CANDIDATE = {
    **_BRAINWASHING_ACADEMY,
    "source": "dlsite",
    "external_id": "RJ318008",
    "title_zh": "洗脑学园 ～咒人之壶～",
    "cover_url": "https://img.dlsite.jp/modpub/images2/work/doujin/RJ319000/RJ318008_img_main.jpg",
}

# #34 与 #36 的独立发行条目，字段来自两份项目快照。
# https://www.dlsite.com/maniax/work/=/product_id/RJ258362.html
# https://www.dlsite.com/maniax/work/=/product_id/RJ01043101.html
_SUMMER = {
    "original_title": "【魔改版】あまえんぼ",
    "developer": "ドージンオトメ",
    "rj_code": "RJ258362",
}
_WINTER = {
    "original_title": "あまえんぼ冬",
    "source": "dlsite",
    "external_id": "RJ01043101",
    "rj_code": "RJ01043101",
    "title_zh": "冬日狂想曲",
    "cover_url": "https://img.dlsite.jp/modpub/images2/work/doujin/RJ01044000/RJ01043101_img_main.jpg",
}


class MetadataRecordedSampleTests(unittest.TestCase):
    def test_recorded_bully_title_survives_background_lookups(self):
        # Local project PC_My_Bully_is_My_Lover_18d2e8, from the read-only metadata snapshot.
        project = Project("bully", projects_dir=self.enterContext(TemporaryDirectory()))
        project.save_meta(name="My Bully is My Lover", original_title="My Bully is My Lover", title_zh="我的爱人是霸凌女")
        with patch("core.library.title_translator.search_metadata", return_value={"results": [], "errors": {}}):
            result = resolve_chinese_titles([project])
        self.assertEqual(project.stats()["title_zh"], "我的爱人是霸凌女")
        self.assertEqual(result["title_report"]["matched"], 1)

    def test_verified_release_title_only_adoption_and_late_clear(self):
        root = self.enterContext(TemporaryDirectory())
        project = Project("academy", projects_dir=root)
        project.save_meta(**_BRAINWASHING_ACADEMY, note="保留", cover_source="manual")
        # Use the recorded DLsite name and treat this lookup as the explicitly selected edition.
        rows = [{**_BRAINWASHING_ACADEMY_CANDIDATE, "relation": "same", "title_zh_kind": "official",
                 "title_zh_locale": "zh-CN"}]
        candidate, = remember_title_rows(project, project.meta, rows)
        with self.assertRaisesRegex(ValueError, "译名已变化"):
            adopt_title(project, candidate["id"], "stale")
        adopt_title(project, candidate["id"], title_revision(project.meta))
        fresh = Project(project.id, projects_dir=root)
        self.assertEqual(fresh.meta["title_zh"], rows[0]["title_zh"])
        self.assertEqual(fresh.meta["title_candidates"], [{**candidate, "confirmed": True}])
        self.assertEqual((fresh.meta["note"], fresh.meta["cover_source"], fresh.meta["steam_app_id"]),
                         ("保留", "manual", "3773380"))
        self.assertNotIn("external_ids", fresh.meta)

        revision = title_revision(fresh.meta)
        fresh.save_meta(**manual_title_patch(fresh.meta, ""))
        apply_safe_meta_patch(fresh, rows[0], apply_cover=False)
        self.assertEqual(fresh.stats()["title_zh"], "")
        self.assertTrue(fresh.stats()["title_zh_confirmed"])
        with self.assertRaisesRegex(ValueError, "译名已变化"):
            adopt_title(fresh, candidate["id"], revision)

    def test_pending_store_response_cannot_apply_after_installation_switch(self):
        root = self.enterContext(TemporaryDirectory())
        project = Project("winter", projects_dir=root)
        project.save_meta(name="Winter Memories", original_title="あまえんぼ冬", rj_code="RJ01043101",
                          active_installation_id="winter-store")

        def late_search(**_kwargs):
            project.save_meta(active_installation_id="winter-local")
            return {"results": [{**_WINTER, "title_zh_kind": "official", "title_zh_locale": "zh-CN"}], "errors": {}}

        with patch("core.library.title_translator.search_metadata", side_effect=late_search):
            result = resolve_chinese_titles([project])
        self.assertFalse(project.stats()["title_zh"])
        self.assertEqual(project.stats()["title_candidates"], [])
        self.assertIn("发行版已变化", result["title_report"]["items"][0]["reason"])

    def test_old_adoption_request_cannot_change_display_title_after_revision_changes(self):
        root = self.enterContext(TemporaryDirectory())
        row = {**_BRAINWASHING_ACADEMY_CANDIDATE, "relation": "same", "title_zh_kind": "official"}
        changes = (
            {"title_zh": "官方新譯名", "title_zh_kind": "official"},
            {"active_installation_id": "different-installation"},
            {"release_id": "r2"},
        )
        for index, change in enumerate(changes):
            with self.subTest(change=change):
                project = Project(f"title-{index}", projects_dir=root)
                project.save_meta(**_BRAINWASHING_ACADEMY, active_installation_id="original", release_id="r1")
                candidate, = remember_title_rows(project, project.meta, [row])
                revision = title_revision(project.meta)
                project.save_meta(**change)
                before = project.meta
                handler = Mock()
                handle_project_media_post(handler, project, "", "adopt-title", {"candidate_id": candidate["id"],
                                          "title_revision": revision})
                self.assertEqual(handler._send_json.call_args.args[0], 409)
                self.assertEqual(project.meta, before)
                self.assertEqual(project.stats()["title_zh"], change.get("title_zh", ""))

    def test_historical_machine_titles_require_review_except_when_confirmed(self):
        root = self.enterContext(TemporaryDirectory())
        title = "冬日狂想曲"
        review = Project("legacy", projects_dir=root)
        accepted = Project("confirmed", projects_dir=root)
        for project, confirmed in ((review, False), (accepted, True)):
            project.save_meta(original_title="Winter Memories", title_zh=title, title_zh_kind="machine",
                              title_zh_source="llm", title_zh_confirmed=confirmed)
        self.assertTrue(review.stats()["title_machine_review"])
        self.assertFalse(review.stats()["title_zh"])
        self.assertEqual(review.meta["title_zh"], title)
        candidate, = review.stats()["title_candidates"]
        adopt_title(review, candidate["id"], title_revision(review.meta))
        self.assertEqual(review.stats()["title_zh"], title)
        self.assertEqual(accepted.stats()["title_zh"], title)
        self.assertFalse(accepted.stats()["title_machine_review"])

    def test_verified_store_ids_survive_project_reload_catalog_and_direct_lookup(self):
        root = self.enterContext(TemporaryDirectory())
        catalog = GameCatalog(str(Path(root) / "game_catalog.db"))
        project = Project("academy", projects_dir=root)
        # 旧项目只有 RJ，先命中 DLsite，第二个已核验的 Steam 条目补充 AppID。
        target = dict(_BRAINWASHING_ACADEMY)
        appid = target.pop("steam_app_id")
        project.save_meta(**target)
        dlsite = {**target, "source": "dlsite", "external_id": target["rj_code"]}
        steam = {"source": "steam", "external_id": appid, "original_title": target["original_title"],
                 "developer": target["developer"], "external_ids": {"steam": appid}}
        with (
            patch("core.library.title_translator.get_default_catalog", return_value=catalog),
            patch("core.library.title_translator.search_metadata", return_value={"results": [dlsite, steam]}),
        ):
            resolve_chinese_titles([project])
        meta = Project(project.id, projects_dir=root).meta
        self.assertEqual(meta["steam_app_id"], appid)
        self.assertEqual(meta["external_ids"], {"steam": appid, "dlsite": target["rj_code"]})
        sources = meta["id_sources"]
        self.assertEqual(sources["steam_app_id"]["source"], "steam")
        self.assertEqual(sources["rj_code"]["source"], "dlsite")
        self.assertEqual(sources["steam_app_id"]["method"], "verified")
        self.assertEqual(catalog.lookup_by_external_id("steam", appid)["id_sources"], sources)
        self.assertEqual(catalog.lookup_by_external_id("steam", appid)["rj_code"], target["rj_code"])
        with patch("core.library.metadata_scraper.scrape_steam_by_appid", return_value=[steam]) as direct:
            search_metadata(query=target["original_title"], sources=["steam"], target_meta=meta)
            direct.assert_called_once_with(appid, timeout=8.0)

    def test_conflicting_store_map_and_late_id_change_block_patch(self):
        project = Project("academy", projects_dir=self.enterContext(TemporaryDirectory()))
        candidate = {**_BRAINWASHING_ACADEMY_CANDIDATE, "external_ids": {"steam": "2973120"}}
        result = evaluate_scrape_candidates(_BRAINWASHING_ACADEMY, [candidate])
        self.assertIsNone(result["best"])
        project.save_meta(**_BRAINWASHING_ACADEMY)
        project.save_meta(steam_app_id="2973120")
        before = project.meta
        with self.assertRaisesRegex(ValueError, "编号冲突"):
            apply_safe_meta_patch(project, _BRAINWASHING_ACADEMY_CANDIDATE)
        self.assertEqual(project.meta, before)

    def test_bing_fallback_requires_the_same_store_main_image(self):
        url = _BRAINWASHING_ACADEMY_CANDIDATE["cover_url"]
        self.assertTrue(is_anchored_store_image(_BRAINWASHING_ACADEMY, url))
        for bad in (
            _WINTER["cover_url"],
            url.replace("_img_main", "_img_smp1"),
            url.replace("img.dlsite.jp", "img.dlsite.jp.example.com"),
        ):
            with self.subTest(url=bad):
                self.assertFalse(is_anchored_store_image(_BRAINWASHING_ACADEMY, bad))

    def test_dual_id_match_preserves_raw_candidate(self):
        candidate = deepcopy(_BRAINWASHING_ACADEMY_CANDIDATE)
        raw = deepcopy(candidate)

        result = evaluate_scrape_candidates(_BRAINWASHING_ACADEMY, [candidate], has_rj=True)

        self.assertEqual(result["status"], "matched")
        self.assertEqual(result["accepted"], [raw])
        self.assertEqual(candidate, raw)
        self.assertEqual(result["best"]["steam_app_id"], raw["steam_app_id"])
        self.assertEqual(result["best"]["rj_code"], raw["rj_code"])
        self.assertEqual(result["best"]["cover_url"], raw["cover_url"])
        self.assertFalse(result["best"].get("title_zh"))  # 快照未记录译名证据。

    def test_matching_one_id_does_not_override_conflicting_other_id(self):
        # 互斥组合是刻意构造的。替换 ID 取自 #36 和 #04 的真实快照。
        # #04 AppID 取自 capsule_616x353.jpg 的 URL。https://store.steampowered.com/app/2973120/
        same_rj = {**_BRAINWASHING_ACADEMY_CANDIDATE, "steam_app_id": "2973120"}
        same_steam = {
            **_BRAINWASHING_ACADEMY_CANDIDATE,
            "source": "steam",
            "external_id": "3773380",
            "rj_code": _WINTER["rj_code"],
        }

        for candidate in (same_rj, same_steam):
            with self.subTest(candidate=candidate["external_id"]):
                result = evaluate_scrape_candidates(_BRAINWASHING_ACADEMY, [candidate], has_rj=True)

                self.assertIsNone(result["best"])
                self.assertEqual(result["accepted"], [])
                self.assertEqual(result["conflicts"][0]["relation"], "conflict")

    def test_same_series_does_not_share_cover_or_title(self):
        summer = {
            **_SUMMER,
            "source": "dlsite",
            "external_id": "RJ258362",
            "cover_url": "https://img.dlsite.jp/modpub/images2/work/doujin/RJ259000/RJ258362_img_main.jpg",
        }

        # 留空本篇的中文名，验证合并过程也不会借用续作的中文名。
        result = evaluate_scrape_candidates(_SUMMER, [_WINTER, summer], has_rj=True)

        self.assertEqual(result["accepted"], [summer])
        self.assertEqual(result["best"]["cover_url"], summer["cover_url"])
        self.assertFalse(result["best"].get("title_zh"))
        self.assertEqual(pick_best_zh_title(result, result["best"]), ("", ""))
        self.assertEqual(result["conflicts"][0]["external_id"], _WINTER["external_id"])

    def test_exact_title_without_developer_or_shared_id_needs_confirmation(self):
        # #25 HOME。项目使用本地图，公开条目号来自记录过的 Bangumi 图片 URL。
        # https://bgm.tv/subject/667509
        target = {"original_title": "HOME", "search_title_zh": "首页"}
        candidate = {
            "original_title": "HOME",
            "source": "bangumi",
            "external_id": "667509",
            "cover_url": "https://lain.bgm.tv/pic/cover/l/75/47/667509_EmnjJ.jpg",
        }

        result = evaluate_scrape_candidates(target, [candidate])

        self.assertEqual(result["status"], "needs_confirm")
        self.assertIsNone(result["best"])
        self.assertEqual(result["accepted"], [])
        self.assertEqual(result["candidates"][0]["external_id"], "667509")

    def test_unverified_han_title_stays_in_review_with_or_without_dlsite_cover(self):
        # #42 项目与 catalog_games 的 RJ01442791 行。中文名字段原样等于日文原名。
        # https://www.dlsite.com/maniax/work/=/product_id/RJ01442791.html
        target = {"original_title": "時姦勇者", "rj_code": "RJ01442791"}
        local = {
            **target,
            "source": "local",
            "external_id": "work_b0df906f7231",
            "developer": "めめめ大牧場",
            "title_zh": "時姦勇者",
            "cover_url": "https://img.dlsite.jp/modpub/images2/work/doujin/RJ01443000/RJ01442791_img_main.jpg",
        }
        dlsite = {
            **target,
            "source": "dlsite",
            "external_id": target["rj_code"],
            "developer": "めめめ大牧場",
            # 项目快照另存的 DLsite 主图。原始中文字段未归档。
            "cover_url": "https://img.dlsite.jp/modpub/images2/work/doujin/RJ01443000/RJ01442791_img_main.jpg",
        }
        raw_local = deepcopy(local)
        raw_dlsite = deepcopy(dlsite)

        local_only = evaluate_scrape_candidates(target, [local], has_rj=True)
        self.assertEqual(local_only["status"], "needs_confirm")
        self.assertIsNone(local_only["best"])
        self.assertEqual(local_only["accepted"], [])
        self.assertEqual(local_only["candidates"][0]["external_id"], raw_local["external_id"])
        self.assertEqual(pick_best_zh_title(local_only), ("", ""))

        result = evaluate_scrape_candidates(target, [local, dlsite], has_rj=True)
        self.assertEqual(result["status"], "matched")
        self.assertEqual(result["accepted"], [raw_dlsite])
        self.assertEqual(local, raw_local)
        self.assertEqual(dlsite, raw_dlsite)
        self.assertEqual(result["best"]["cover_url"], raw_dlsite["cover_url"])
        self.assertEqual(result["best"]["cover_source"], "dlsite")
        self.assertFalse(result["best"].get("title_zh"))
        self.assertEqual(pick_best_zh_title(result, result["best"]), ("", ""))

    def test_legacy_catalog_conflict_cannot_supply_cover_or_title(self):
        # #57 旧库 catalog_external_ids 的 RJ01738056、RJ01362137 都指向下列行。
        # 音声素材标题取自该行的 catalog_aliases。两个方向都应在生成候选前隔离。
        # https://www.dlsite.com/maniax/work/=/product_id/RJ01738056.html
        # https://www.dlsite.com/maniax/work/=/product_id/RJ01362137.html
        audio_title = "格安!商用利用も可能なR18音声素材第13弾:大神楓 Full ver"
        target = {"original_title": audio_title, "rj_code": "RJ01738056"}
        work_id = "work_859a9c328e80"
        main_rj = "RJ01362137"
        original_title = "ヒプノワーカー～催◯アプリでやりたい放題～"
        title_zh = "催眠打工人～用催眠 App 为所欲为～"
        cover_url = "https://img.dlsite.jp/modpub/images2/work/doujin/RJ01363000/RJ01362137_img_main.jpg"

        with TemporaryDirectory() as temp_dir:
            catalog = GameCatalog(str(Path(temp_dir) / "game_catalog.db"))
            self.assertEqual(catalog.count(), 0)
            # 用当前 schema 重放旧行及其两个外部 ID，保留旧库的污染状态。
            with closing(sqlite3.connect(catalog.db_path)) as conn, conn:
                conn.execute(
                    "INSERT INTO catalog_games "
                    "(id, canonical_title, title_zh, developer, rj_code, cover_url, source, updated_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, 'local_project', 0)",
                    (work_id, original_title, title_zh, "hekoverse", main_rj, cover_url),
                )
                conn.executemany(
                    "INSERT INTO catalog_external_ids (source, external_id, game_id) VALUES ('dlsite', ?, ?)",
                    [(main_rj, work_id), (target["rj_code"], work_id)],
                )
                conn.execute(
                    "INSERT INTO catalog_aliases (norm_key, alias, game_id, alias_type) VALUES (?, ?, ?, 'alias')",
                    (normalize_title_key(audio_title), audio_title, work_id),
                )

            for query, code in ((audio_title, target["rj_code"]), (original_title, main_rj)):
                with self.subTest(code=code):
                    self.assertIsNone(catalog.lookup_by_external_id("dlsite", code.lower()))
                    self.assertEqual(catalog.lookup_by_alias(query), [])
                    found = search_metadata(query=query, rj_code=code, sources=["local"], catalog=catalog)
                    self.assertEqual(found["errors"], {})
                    self.assertEqual(found["results"], [])
                    result = evaluate_scrape_candidates({"original_title": query, "rj_code": code}, found["results"], has_rj=True)
                    self.assertIsNone(result["best"])
                    self.assertEqual(result["accepted"], [])
                    self.assertEqual(result["candidates"], [])
                    self.assertEqual(pick_best_zh_title(result), ("", ""))
                    with self.assertRaisesRegex(ValueError, "编号冲突"):
                        catalog.upsert_work(canonical_title=query, rj_code=code)
            self.assertEqual(catalog.count(), 1)
            self.assertEqual(catalog.list_conflicts(), [{
                "id": work_id, "canonical_title": original_title,
                "conflicts": [{"source": "dlsite", "external_ids": [main_rj, target["rj_code"]], "other_work_ids": []}],
            }])
