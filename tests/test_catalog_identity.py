"""Regression tests for catalog identity and project metadata ingestion."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
import sqlite3
import tempfile
import unittest

from core.library.catalog import GameCatalog


class TestCatalogIdentity(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory(prefix="kotodeck_catalog_identity_"))
        self.db_path = str(Path(folder) / "catalog.db")
        self.catalog = GameCatalog(self.db_path)

    def test_alias_collisions_keep_identified_works_separate(self):
        first = self.catalog.upsert_work(canonical_title="Moon", rj_code="RJ100001", aliases=["月亮"])
        second = self.catalog.upsert_work(canonical_title="Moon", rj_code="RJ100002", title_zh="月亮")
        third = self.catalog.upsert_work(canonical_title="月亮", steam_app_id="123", cover_url="steam-cover")
        unidentified = self.catalog.upsert_work(canonical_title="Moon", aliases=["月亮"])
        ids = {work["id"] for work in (first, second, third, unidentified)}
        self.assertEqual(len(ids), 4)
        self.assertEqual({work["id"] for work in self.catalog.lookup_by_alias("月亮")}, ids)
        self.assertEqual(self.catalog.lookup_by_external_id("dlsite", "rj100001")["id"], first["id"])
        self.assertEqual(self.catalog.lookup_by_external_id("dlsite", "RJ100002")["id"], second["id"])
        self.assertEqual(self.catalog.lookup_by_external_id("steam", "123")["id"], third["id"])
        self.assertEqual(self.catalog.upsert_work(canonical_title="Moon")["id"], unidentified["id"])

    def test_conflicting_ids_fail_without_touching_either_work(self):
        first = self.catalog.upsert_work(canonical_title="Moon", rj_code="RJ100001", steam_app_id="123")
        second = self.catalog.upsert_work(canonical_title="Sun", steam_app_id="456")
        for ids in (
            {"rj_code": "RJ100001", "steam_app_id": "456"},
            {"rj_code": "RJ100001", "steam_app_id": "789"},
            {"rj_code": "RJ100001", "external_ids": {"DLsite": "RJ100002"}},
            {"steam_app_id": "123", "external_ids": {" Steam ": "456"}},
        ):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                self.catalog.upsert_work(canonical_title="Wrong Title", cover_url="wrong-cover", **ids)
        self.assertEqual(self.catalog.lookup_by_external_id("dlsite", "RJ100001"), first)
        self.assertEqual(self.catalog.lookup_by_external_id("steam", "456"), second)
        self.assertIsNone(self.catalog.lookup_by_external_id("steam", "789"))
        self.assertEqual(self.catalog.lookup_by_alias("Wrong Title"), [])
        self.assertEqual(self.catalog.count(), 2)

    def test_backfills_provisional_work_and_adds_compatible_ids(self):
        first = self.catalog.upsert_work(canonical_title="Moon", developer="Studio A", title_zh="月亮")
        other = self.catalog.upsert_work(canonical_title="Moon", developer="Studio B")
        enriched = self.catalog.record_from_project(SimpleNamespace(meta={
            "original_title": "Moon", "developer": "Studio A", "steam_app_id": "123",
            "external_ids": {"DLsite": "rj100001", "vndb": "v123"},
        }))
        self.assertEqual(enriched["id"], first["id"])
        self.assertEqual(enriched["title_zh"], "月亮")
        self.assertEqual(enriched["rj_code"], "RJ100001")
        self.assertEqual(enriched["steam_app_id"], "123")
        self.assertEqual(enriched["external_ids"], {"dlsite": "RJ100001", "steam": "123", "vndb": "v123"})
        updated = self.catalog.upsert_work(canonical_title="Moon", steam_app_id="123", external_ids={"bangumi": "456"})
        self.assertEqual(updated["id"], first["id"])
        self.assertEqual(updated["external_ids"]["vndb"], "v123")
        self.assertEqual(updated["external_ids"]["bangumi"], "456")
        self.assertEqual(self.catalog.upsert_work(canonical_title="Moon", developer="Studio B")["id"], other["id"])
        self.assertEqual(self.catalog.count(), 2)

    def test_title_only_matches_need_corroboration_before_adding_an_id(self):
        first = self.catalog.upsert_work(canonical_title="Moon", aliases=["月亮"])
        second = self.catalog.upsert_work(canonical_title="月亮")
        numbered = self.catalog.upsert_work(canonical_title="Moon", steam_app_id="123")
        self.assertEqual(len({first["id"], second["id"], numbered["id"]}), 3)
        self.assertEqual(self.catalog.upsert_work(canonical_title="Moon")["id"], first["id"])

    def test_legacy_rj_column_and_lowercase_mappings(self):
        old = self.catalog.upsert_work(canonical_title="Moon", rj_code="RJ100001")
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            conn.execute("DELETE FROM catalog_external_ids WHERE game_id = ?", (old["id"],))
        self.assertEqual(self.catalog.lookup_by_external_id("dlsite", "rj100001")["id"], old["id"])
        backfilled = self.catalog.upsert_work(canonical_title="Moon", external_ids={"dlsite": "rj100001"})
        self.assertEqual(backfilled["external_ids"]["dlsite"], "RJ100001")
        with closing(sqlite3.connect(self.db_path)) as conn, conn:
            conn.execute("UPDATE catalog_external_ids SET external_id = lower(external_id)")
            conn.execute("UPDATE catalog_games SET rj_code = ''")
        self.assertEqual(self.catalog.lookup_by_external_id("dlsite", "RJ100001")["rj_code"], "RJ100001")
        self.assertEqual(self.catalog.upsert_work(canonical_title="Moon", rj_code="RJ100001")["id"], old["id"])
        self.assertEqual(self.catalog.count(), 1)

    def test_project_ingestion_filters_machine_titles_and_selected_cover_sources(self):
        for index, source in enumerate(("manual", "bing_img", "bing_custom"), start=1):
            with self.subTest(source=source):
                db_item = self.catalog.record_from_project(SimpleNamespace(meta={
                    "original_title": f"Moon {index}", "name": "机器译名", "title_zh": "机器译名",
                    "title_zh_kind": "machine", "aliases": ["机器・译名", "检索别称"],
                    "cover_source": source, "cover_url_remote": "untrusted-cover", "steam_app_id": str(index),
                }))
                self.assertEqual(db_item["title_zh"], "")
                self.assertEqual(db_item["cover_url"], "")
                self.assertIn("检索别称", db_item["aliases"])
        self.assertEqual(self.catalog.lookup_by_alias("机器译名"), [])
        self.assertIsNone(self.catalog.record_from_project(SimpleNamespace(meta={
            "original_title": "机器译名", "name": "机器译名", "title_zh": "机器译名", "title_zh_kind": "machine",
        })))

        accepted = self.catalog.record_from_project(SimpleNamespace(meta={
            "original_title": "Moon 1", "title_zh": "月亮", "title_zh_kind": "official",
            "cover_source": "steam", "cover_url_remote": "official-cover", "steam_app_id": "1",
        }))
        self.assertEqual(accepted["title_zh"], "月亮")
        self.assertEqual(accepted["cover_url"], "official-cover")
        latest = self.catalog.record_from_project(SimpleNamespace(meta={
            "original_title": "Moon 1", "title_zh": "机器译名", "title_zh_kind": "machine",
            "cover_source": "manual", "cover_url_remote": "manual-cover", "steam_app_id": "1",
        }))
        self.assertEqual(latest["title_zh"], "月亮")
        self.assertEqual(latest["cover_url"], "official-cover")

    def test_simultaneous_upserts_reuse_one_work_id(self):
        self.assertEqual(self.catalog.count(), 0)

        def upsert(index):
            return GameCatalog(self.db_path).upsert_work(canonical_title=f"Moon {index}", steam_app_id="123")["id"]

        with ThreadPoolExecutor(max_workers=4) as executor:
            ids = set(executor.map(upsert, range(8)))
        self.assertEqual(len(ids), 1)
        self.assertEqual(self.catalog.count(), 1)
