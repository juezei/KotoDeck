"""Offline project route replay. Recorded metadata and short attributed excerpts with simulated transport."""

import json
import unittest
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from core.library import metadata_scraper as scraper
from core.library.batch_scrape_helpers import apply_safe_meta_patch, rank_metadata_results_for_project
from core.library.project import Project
from core.library.scrape_matcher import evaluate_scrape_candidates
from core.library.title_candidates import remember_title_rows, title_revision
from core.library.title_translator import resolve_chinese_titles
from server.routes_project_media import handle_project_media_post

# 2026-12-28 增强方案 §5、2026-12-26 测试报告 #72 的原句。报告仅用于录入回放。
BUTTERFLY = {
    "source": "bangumi",
    "external_id": "242738",
    "original_title": "Butterfly Soup",
    "title_zh": "蝴蝶汤",
    "title_zh_kind": "community",
    "title_zh_locale": "zh-CN",
}
VNDB = dict(
    BUTTERFLY,
    source="vndb",
    external_id="v21875",
    title_zh="蝴蝶湯",
    title_zh_locale="zh-Hant",
)
CITATION = {
    "category": "discussion",
    "locale": "zh",
    "url": "https://github.com/juezei/KotoDeck/blob/ad67896/测试/KotoDeck-v0.20.12-全面测试报告-2026-12-26.md#L36",
    "excerpt": "切换主窗选 Butterfly 后再开伴随窗，绑定变为「蝴蝶汤」。",
}


class CommunityTitleTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(TemporaryDirectory())
        self.project = Project("butterfly", projects_dir=self.root)
        self.project.save_meta(
            original_title="Butterfly Soup", active_installation_id="first"
        )

    def request(self, action="title-usage", status=200, **body):
        handler = Mock()
        body.setdefault("title_revision", title_revision(self.project.meta))
        self.assertTrue(
            handle_project_media_post(handler, self.project, "", action, body)
        )
        code, result = handler._send_json.call_args.args
        self.assertEqual(code, status, result)
        return result

    def search(self):
        with (
            patch("server.routes_project_media.get_default_catalog"),
            patch(
                "server.routes_project_media.search_metadata",
                return_value={"results": [BUTTERFLY, VNDB]},
            ),
        ):
            return {
                row["text"]: row
                for row in self.request("metadata-search")["title_candidates"]
            }

    def replay_butterfly(self):
        # Real title/ID pair and report sentence. The listing, author match and links
        # are transport doubles, not archived Bangumi posts.
        report = Path(__file__).parents[1] / "测试/archive/KotoDeck-v0.20.12-全面测试报告-2026-12-26.md"
        self.assertIn(CITATION["excerpt"], report.read_text(encoding="utf-8"))
        self.project.save_meta(developer="Sample Author")
        response = {"data": [{"id": 242738, "name": "Butterfly Soup", "name_cn": "蝴蝶汤", "type": 4}]}
        detail = {"id": 242738, "type": 4, "infobox": [{"key": "开发", "value": "Sample Author"}]}
        self.enterContext(patch.object(scraper, "_http_post_json", return_value=response))
        self.enterContext(patch.object(scraper, "_http_get_json", return_value=detail))
        self.enterContext(patch("server.routes_project_media.get_default_catalog"))

        def read(req, **kwargs):
            url = req.full_url
            if url.endswith("/reviews"):
                html = '<a href="/blog/43">《蝴蝶汤 II》攻略</a><a href="/blog/44">《蝴蝶汤》</a>'
            else:
                html = f'''
                <a href="/subject/242738">《蝴蝶汤》资料</a>
                <a href="https://other.example/subject/topic/42">《蝴蝶汤》攻略</a>
                <a href="/subject/topic/43">转载：《蝴蝶汤》攻略</a>
                <a href="/subject/topic/44">《蝴蝶汤 2》评测</a>
                <a href="/subject/topic/45">{CITATION["excerpt"]}</a>
                <a href="/subject/topic/46">{CITATION["excerpt"].replace("切换主窗", "切换主窗口")}</a>'''
            return html.encode(), "text/html", url

        return self.enterContext(patch.object(scraper, "_urlopen_read", side_effect=read))

    def test_metadata_search_collects_mentions_and_honors_removal_on_replay(self):
        transport = self.replay_butterfly()
        self.project.save_meta(title_zh="", title_zh_kind="manual", title_zh_confirmed=True)
        revision = title_revision(self.project.meta)
        result = self.request("metadata-search", sources=["bangumi"])
        self.assertEqual(result["errors"], {})
        self.assertCountEqual([call.args[0].full_url for call in transport.call_args_list], [
            "https://bgm.tv/subject/242738/board", "https://bgm.tv/subject/242738/reviews",
        ])
        item, = result["title_candidates"]
        evidence, = item["usage_evidence"]
        self.assertEqual(len(evidence["mirror_keys"]), 1)
        self.assertEqual({k: v for k, v in evidence.items() if k != "mirror_keys"},
                         dict(CITATION, url="https://bgm.tv/subject/topic/45", locale="zh-Hans", collected=True))
        self.assertEqual(self.project.stats()["title_candidates"], [item])
        self.assertEqual(self.request("metadata-search", sources=["bangumi"])["title_candidates"], [item])
        self.assertEqual(title_revision(self.project.meta), revision)
        self.assertFalse(self.project.stats()["title_zh"])
        self.assertNotIn("external_ids", self.project.meta)
        self.request(candidate_id=item["id"], remove_url=evidence["url"])
        self.project = Project(self.project.id, projects_dir=self.root)
        refreshed, = self.request("metadata-search", sources=["bangumi"])["title_candidates"]
        self.assertFalse(refreshed["usage_evidence"])
        self.assertTrue(self.project.stats()["title_zh_confirmed"])

    def test_background_lookup_merges_with_manual_and_preserves_adoption(self):
        self.replay_butterfly()
        candidate = self.search()["蝴蝶汤"]
        args = dict(candidate_id=candidate["id"], confirm_identity=True)
        manual = dict(CITATION, excerpt="《蝴蝶汤》攻略", category="guide", locale="zh-SG")
        self.request(**args, evidence=manual)
        with (patch("core.library.title_translator.get_default_catalog"),
              patch("core.library.title_translator.search_metadata", partial(scraper.search_metadata, sources=["bangumi"]))):
            result = resolve_chinese_titles([self.project], allow_machine_translate=True)
        self.assertEqual(result["failed"], 0)
        self.assertEqual(result["title_report"]["needs_confirm"], 1)
        self.assertFalse(self.project.stats()["title_zh"])
        item = next(row for row in self.project.stats()["title_candidates"] if row["id"] == candidate["id"])
        self.assertEqual(item["usage_evidence"][0], manual)
        self.assertEqual(item["usage_evidence"][1]["excerpt"], CITATION["excerpt"])
        self.request("adopt-title", **args)
        self.request("metadata-search", sources=["bangumi"])
        self.assertEqual(self.project.stats()["title_zh"], "蝴蝶汤")
        self.assertTrue(self.project.stats()["title_zh_confirmed"])

    def test_recorded_summer_pockets_review_heading(self):
        # https://bgm.tv/subject/200763/reviews, excerpt of the 2025-05-01
        # review link. Preserve its title and numeric destination only.
        from core.library.community_usage import collect_usage
        heading = '夏日口袋，一部盛夏必玩作品'
        listing = f'<a href="/blog/354064"></a><a href="/blog/354064">{heading}</a>'
        row = dict(BUTTERFLY, external_id='200763', original_title='Summer Pockets',
                   title_zh='夏日口袋', developer='VISUAL ARTS / Key')
        meta = dict(original_title=row['original_title'], developer=row['developer'])
        errors = {}
        with patch('core.library.community_usage._read', return_value=listing):
            collect_usage(meta, [row], errors, 3)
        self.assertFalse(errors)
        [mention] = row['title_candidates'][0]['usage_evidence']
        self.assertEqual(mention['excerpt'], heading)
        self.assertEqual(mention['url'], 'https://bgm.tv/blog/354064')
        self.assertEqual(mention['category'], 'review')

    def test_explicit_region_guide_and_translation_headings(self):
        transport = self.replay_butterfly()
        def read(req, **kwargs):
            html = '''<a lang="zh-Hans-SG" href="/blog/21">《蝴蝶汤》攻略</a>
                      <a href="/subject/topic/22">《蝴蝶汤》汉化发布</a>
                      <a href="/subject/topic/23">《蝴蝶汤：REFLECTION BLUE》评测</a>'''
            return html.encode(), "text/html", req.full_url
        transport.side_effect = read
        item, = self.request("metadata-search", sources=["bangumi"])["title_candidates"]
        self.assertEqual([(r["category"], r["locale"]) for r in item["usage_evidence"]],
                         [("guide", "zh-SG"), ("translation", "zh-Hans")])

    def test_manual_undeclared_rewrite_does_not_inflate_evidence(self):
        args = {"candidate_id": self.search()["蝴蝶汤"]["id"], "confirm_identity": True}
        self.request(**args, evidence=CITATION)
        rewrite = dict(CITATION, url="https://copy.example/report/72",
                       excerpt=CITATION["excerpt"].replace("再开伴随窗", "重新开伴随窗"))
        self.assertIn("疑似", self.request(**args, evidence=rewrite, status=409)["error"])
        self.assertEqual(self.search()["蝴蝶汤"]["usage_evidence"], [CITATION])

    def test_wrong_number_unknown_identity_and_late_installation_do_not_import_usage(self):
        transport = self.replay_butterfly()
        self.project.save_meta(external_ids={"bangumi": "200763"})
        row, = self.request("metadata-search", sources=["bangumi"])["title_candidates"]
        self.assertEqual(row["relation"], "conflict")
        self.assertEqual(self.project.meta["external_ids"], {"bangumi": "200763"})
        self.project.save_meta(developer="", external_ids={})
        self.request("metadata-search", sources=["bangumi"])
        transport.assert_not_called()
        self.project.save_meta(developer="Sample Author")
        snapshot = self.project.meta
        results = scraper.search_metadata("Butterfly Soup", sources=["bangumi"], target_meta=snapshot)["results"]
        self.project.save_meta(installation_revision=1)
        rows = remember_title_rows(self.project, snapshot, rank_metadata_results_for_project(snapshot, results))
        self.assertTrue(all(not row.get("usage_evidence") for row in rows))

    def test_summer_pockets_scoped_steam_reviews_and_partial_failure(self):
        # 2026-12-28 增强方案 §4.4 and archived Steam appdetails. Review bodies are simulated.
        archived = Path(__file__).with_name("fixtures") / "metadata/summer_pockets_cover.json"
        steam = json.loads(archived.read_text(encoding="utf-8"))["steam"]
        developer = "VISUAL ARTS / Key"
        base = steam["897220"]["data"]
        base["developers"] = [developer]
        self.project.save_meta(original_title=base["name"], developer=developer, external_ids={"steam": "897220"})
        bangumi = {"data": [{"id": 200763, "name": base["name"], "name_cn": "夏日口袋"},
                            {"id": 295957, "name": "Summer Pockets REFLECTION BLUE", "name_cn": "夏日口袋"}]}
        detail = {"id": 200763, "type": 4, "infobox": [{"key": "开发", "value": developer}]}

        def read(req, **kwargs):
            url = req.full_url
            if "bgm.tv" in url:
                raise TimeoutError("offline replay")
            review = dict(author={"steamid": "76561198000000000"}, language="tchinese", review="通關《夏日口袋》後的感想")
            rejected = dict(review, appid=3418570, review="另一本《夏日口袋》心得")
            data = json.dumps(dict(success=1, reviews=[rejected, review])).encode()
            return data, "application/json", url

        with (patch("server.routes_project_media.get_default_catalog"),
              patch.object(scraper, "_http_get_json", side_effect=lambda url, **kw: detail if "bgm.tv" in url else steam),
              patch.object(scraper, "_http_post_json", return_value=bangumi),
              patch.object(scraper, "_urlopen_read", side_effect=read) as transport):
            result = self.request("metadata-search", sources=["steam", "bangumi"])
        self.assertEqual(set(result["errors"]), {"bangumi_board", "bangumi_reviews"})
        self.assertEqual(transport.call_count, 4)
        main, enhanced = result["title_candidates"]
        self.assertEqual(main["external_id"], "200763")
        evidence, = main["usage_evidence"]
        self.assertEqual(evidence["locale"], "zh-Hant")
        self.assertEqual(evidence["excerpt"], "通關《夏日口袋》後的感想")
        self.assertTrue(evidence["url"].endswith("/recommended/897220/"))
        self.assertEqual(enhanced["relation"], "conflict")
        self.assertNotIn("usage_evidence", enhanced)
        # Background processing applies the merged Steam row after recording individual hits.
        best = evaluate_scrape_candidates(self.project.meta, result["results"])["best"]
        self.assertEqual(best["source"], "steam")
        apply_safe_meta_patch(self.project, best, apply_cover=False)
        saved = [row for row in self.project.stats()["title_candidates"] if row["external_id"] == "200763"]
        self.assertEqual([row["id"] for row in saved], [main["id"]])
        self.assertEqual(saved[0]["usage_evidence"], [evidence])
        self.assertFalse(self.project.stats()["title_zh"])

    def test_unconfirmed_historical_community_title_stays_off_card(self):
        self.project.save_meta(title_zh="蝴蝶汤", title_zh_kind="community", title_zh_source="bangumi",
                               external_ids={"bangumi": "242738"})
        stats = self.project.stats()
        self.assertFalse(stats["title_zh"])
        item, = stats["title_candidates"]
        self.assertEqual(item["text"], "蝴蝶汤")
        self.request("adopt-title", candidate_id=item["id"], confirm_identity=True)
        self.assertEqual(self.project.stats()["title_zh"], "蝴蝶汤")

    def test_recorded_spellings_usage_refresh_and_manual_adoption(self):
        results = self.search()
        self.assertEqual(
            {name: row["external_id"] for name, row in results.items()},
            {"蝴蝶汤": "242738", "蝴蝶湯": "v21875"},
        )
        self.assertTrue(all(not row.get("usage_evidence") for row in results.values()))
        candidate = results["蝴蝶汤"]
        self.assertEqual(candidate["relation"], "uncertain")
        self.request(candidate_id=candidate["id"], evidence=CITATION, status=409)
        args = {"candidate_id": candidate["id"], "confirm_identity": True}
        response = self.request(**args, evidence=CITATION)["project"]
        self.assertFalse(response["title_zh"])
        self.assertFalse(response["title_zh_confirmed"])
        self.project = Project(self.project.id, projects_dir=self.root)
        refreshed = self.search()
        self.assertEqual(refreshed["蝴蝶汤"]["usage_evidence"], [CITATION])
        self.assertNotIn("usage_evidence", refreshed["蝴蝶湯"])
        self.assertNotIn("external_ids", self.project.meta)
        adopted = self.request("adopt-title", **args)["project"]
        self.assertEqual(adopted["title_zh"], "蝴蝶汤")
        self.assertEqual(adopted["title_zh_kind"], "community")
        self.assertEqual(self.search()["蝴蝶汤"]["usage_evidence"], [CITATION])
        self.request(**args, remove_url=CITATION["url"])
        self.assertEqual(self.search()["蝴蝶汤"]["usage_evidence"], [])
        self.assertEqual(self.project.stats()["title_zh"], "蝴蝶汤")

    def test_background_refresh_keeps_checked_usage_off_card_and_across_candidate_limit(
        self,
    ):
        item = self.search()["蝴蝶汤"]
        self.request(candidate_id=item["id"], confirm_identity=True, evidence=CITATION)
        with (
            patch("core.library.title_translator.get_default_catalog"),
            patch(
                "core.library.title_translator.search_metadata",
                return_value={"results": [BUTTERFLY, VNDB]},
            ),
        ):
            result = resolve_chinese_titles([self.project])
        self.assertEqual(result["title_report"]["needs_confirm"], 1)
        self.assertFalse(self.project.stats()["title_zh"])
        overflow = [dict(BUTTERFLY, external_id=str(i)) for i in range(85)]
        rows = remember_title_rows(self.project, self.project.meta, overflow)
        self.assertEqual(len(rows), 81)
        self.assertEqual(
            [row["id"] for row in rows if row.get("usage_evidence")], [item["id"]]
        )

    def test_repost_origin_tracking_variants_and_retry_do_not_multiply(self):
        args = {"candidate_id": self.search()["蝴蝶汤"]["id"], "confirm_identity": True}
        repost = dict(
            CITATION,
            url="https://mirror.example/copy",
            origin_url=CITATION["url"].split("#")[0] + "?utm_source=copy",
        )
        self.request(**args, evidence=repost)
        self.request(**args, evidence=repost)
        for duplicate in (
            CITATION,
            dict(repost, url="https://other.example/item"),
            dict(CITATION, url="http://www.mirror.example/copy/?spm=1#first"),
        ):
            self.assertIn(
                "同一出处",
                self.request(**args, evidence=duplicate, status=409)["error"],
            )
        self.assertEqual(self.search()["蝴蝶汤"]["usage_evidence"], [repost])

    def test_catalog_pages_wrong_name_and_invalid_urls_are_not_usage(self):
        args = {"candidate_id": self.search()["蝴蝶汤"]["id"], "confirm_identity": True}
        before = self.project.meta
        for invalid in [
            {"url": "https://chii.in/subject/242738"},
            {"url": "https://vndb.org/v21875"},
            {"url": "javascript:void(0)"},
            {"url": "https://a:b@notes.example/report/72"},
            {"category": "catalog"},
            {"locale": "en"},
            {"repost": True},
            {"excerpt": "《蝴蝶汤 2》"},
            {"excerpt": "蝴蝶汤"},
            {"excerpt": "《蝴蝶汤 II》攻略"},
            {"excerpt": "《蝴蝶湯》"},
            {"excerpt": "《夏日口袋》"},
            {"excerpt": "蝴蝶汤" * 81},
        ]:
            with self.subTest(invalid=invalid):
                self.request(**args, evidence={**CITATION, **invalid}, status=409)
        self.assertEqual(before, self.project.meta)

    def test_old_revision_switched_install_and_machine_title_rejected(self):
        self.project.save_meta(search_title_zh="蝴蝶汤", search_title_zh_kind="auto")
        records = remember_title_rows(
            self.project, self.project.meta, [dict(BUTTERFLY, relation="same")]
        )
        ids = {row["kind"]: row["id"] for row in records}
        self.request(candidate_id=ids["machine"], evidence=CITATION, status=409)
        old = title_revision(self.project.meta)
        self.request(candidate_id=ids["community"], evidence=CITATION)
        self.request(
            candidate_id=ids["community"],
            title_revision=old,
            remove_url=CITATION["url"],
            status=409,
        )
        self.project.save_meta(active_installation_id="second")
        self.request(
            candidate_id=ids["community"],
            evidence=CITATION,
            confirm_identity=True,
            status=409,
        )
        self.assertEqual(
            self.project.meta["title_candidates"][0]["usage_evidence"], [CITATION]
        )
        self.assertFalse(self.project.stats()["title_zh"])

    def test_summer_pockets_enhanced_edition_cannot_claim_main_entry(self):
        self.project.save_meta(
            original_title="Summer Pockets", external_ids={"bangumi": "200763"}
        )
        enhanced = {
            "source": "bangumi",
            "external_id": "295957",
            "original_title": "Summer Pockets REFLECTION BLUE",
            "title_zh": "夏日口袋",
            "title_zh_kind": "community",
            "relation": "uncertain",
        }
        (item,) = remember_title_rows(self.project, self.project.meta, [enhanced])
        response = self.request(
            candidate_id=item["id"],
            confirm_identity=True,
            status=409,
            evidence=dict(CITATION, excerpt="本篇别名“夏日口袋”"),
        )
        self.assertIn("冲突", response["error"])
        self.assertEqual(self.project.meta["external_ids"], {"bangumi": "200763"})
