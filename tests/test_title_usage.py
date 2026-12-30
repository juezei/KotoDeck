"""Offline project route replay. The repo has title fields, no archived third-party articles."""

import unittest
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from core.library.project import Project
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
