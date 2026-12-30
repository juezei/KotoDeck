"""真实条目字段与 v0.20.18 附录 A-5、B-6 的 SQLite / HTTP 回放。"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread
import unittest
from unittest.mock import patch

import core.common as common
import core.project as project
from core.library.catalog import GameCatalog
from core.library.cover_storage import cover_lookup_token, delete_project_cover
from core.library.storage_migration import ensure_catalog_db_migrated
from server.app import API_TOKEN, Handler


class CatalogCandidateTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for module in (common, project):
            self.addCleanup(setattr, module, "PROJECTS_DIR", module.PROJECTS_DIR)
            module.PROJECTS_DIR = tmp.name
        self.catalog = GameCatalog()
        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.port = server.server_port

    def request(self, path, body=None, status=200):
        with closing(HTTPConnection("127.0.0.1", self.port, timeout=5)) as conn:
            headers = {"Content-Type": "application/json", "X-NT-Token": API_TOKEN}
            if body is None:
                conn.request("GET", "/api/" + path, headers=headers)
            else:
                conn.request("POST", "/api/" + path, json.dumps(body), headers)
            response = conn.getresponse()
            data = json.loads(response.read())
            self.assertEqual(response.status, status, data)
            return data

    def make_project(self, pid, title, **fields):
        proj = project.Project(pid)
        proj.save_meta(name=title, original_title=title, engine="generic", **fields)
        return proj

    def preview(self, pid):
        result = self.request("library/batch-scrape/preview", {"project_ids": [pid], "sources": ["local"]})
        item, = result["preview"]["items"]
        return item

    def apply_batch(self, pid, candidate):
        return self.request("library/batch-scrape/apply", {
            "items": [{"project_id": pid, "candidate": candidate}], "apply_cover": False,
        })["result"]

    def test_dual_origin_review_reload_edit_and_conflicting_apply(self):
        # #43 洗脳学園，复用 test_installation_identity 的目录和配置线索。
        from urllib.parse import quote
        folder = Path(common.PROJECTS_DIR) / "sample" / "[RJ318008] 洗脳学園"
        (folder / "game").mkdir(parents=True)
        (folder / "game/options.rpy").write_text('define config.name = "洗脳学園"', encoding="utf8")
        (folder / "steam_appid.txt").write_text("3773380", encoding="ascii")
        opened = self.request("projects/open", {"game_dir": str(folder)})["project"]
        base = f"projects/{quote(opened['id'])}/"
        sources = opened["id_sources"]
        self.assertEqual(sources["rj_code"]["kind"], "directory")
        self.assertEqual(sources["steam_app_id"]["file"], "steam_appid.txt")
        self.assertEqual(sources["rj_code"]["installation_id"], opened["active_installation_id"])
        for field in ("rj_code", "steam_app_id"):
            review = self.request(base + "review-identity", {})
            row = next(item for item in review["evidence"] if item["value"] == opened[field])
            self.request(base + "review-identity", {**review, "decision": "confirm", "row": row})
        fresh = project.Project(opened["id"]).meta
        self.assertEqual(fresh["id_sources"]["steam_app_id"]["method"], "confirmed")
        self.assertEqual(fresh["id_sources"]["rj_code"]["kind"], "directory")
        work = GameCatalog().lookup_by_external_id("steam", "3773380")
        self.assertEqual(work["id_sources"], fresh["id_sources"])
        self.request(base + "metadata-apply", {"source": "steam", "external_id": "2973120"}, status=409)
        self.request(base + "update-meta", {"steam_app_id": "3773380oops"}, status=400)
        self.assertEqual(project.Project(opened["id"]).meta, fresh)
        edited = self.request(base + "update-meta", {"steam_app_id": "2973120", "rj_code": ""})["project"]
        self.assertEqual(edited["id_sources"]["steam_app_id"]["kind"], "manual")
        self.assertNotIn("rj_code", edited["id_sources"])
        self.request(base + "review-identity", {**review, "decision": "confirm", "row": row}, status=409)

    def test_batch_undo_keeps_later_confirmation_of_one_number(self):
        proj = self.make_project("academy", "洗脳学園 ~呪人の壺~")
        row = dict(source="dlsite", external_id="RJ318008", steam_app_id="3773380")
        batch = self.apply_batch(proj.id, row)
        self.assertEqual(batch["updated"], 1, batch)
        self.assertEqual(proj.meta["id_sources"]["rj_code"]["kind"], "store")
        self.assertEqual(proj.meta["id_sources"]["steam_app_id"]["kind"], "reference")
        self.request("projects/academy/update-meta", {"steam_app_id": "3773380"})
        self.request("library/batch-scrape/undo", {"batch_id": batch["batch_id"]})
        current = proj.meta
        self.assertEqual(current["external_ids"], {"steam": "3773380"})
        self.assertEqual(current["steam_app_id"], "3773380")
        self.assertEqual(list(current["id_sources"]), ["steam_app_id"])
        self.assertFalse(current.get("rj_code"))

    def test_split_catalog_owners_block_single_and_batch_before_project_write(self):
        self.catalog.upsert_work(canonical_title="洗脳学園", rj_code="RJ318008")
        self.catalog.upsert_work(canonical_title="洗脳学園 ~呪人の壺~", steam_app_id="3773380")
        proj = self.make_project("academy", "洗脳学園", rj_code="RJ318008")
        before = proj.meta
        candidate = dict(source="steam", external_id="3773380", original_title="洗脳学園 ~呪人の壺~")
        for action, body in [("metadata-apply", candidate), ("update-meta", {"steam_app_id": "3773380"})]:
            result = self.request(f"projects/academy/{action}", body, status=409)
            self.assertIn("多条目录记录", result["error"])
            self.assertEqual(proj.meta, before)
        batch = self.apply_batch(proj.id, candidate)
        self.assertEqual((batch["updated"], batch["failed"], batch["batch_id"]), (0, 1, ""))
        self.assertIn("多条目录记录", batch["details"][0]["reason"])
        self.assertEqual(proj.meta, before)

    def test_late_catalog_error_reports_partial_write_and_allows_undo(self):
        proj = self.make_project("academy", "洗脳学園")
        row = dict(source="dlsite", external_id="RJ318008")
        with patch.object(GameCatalog, "record_from_project", side_effect=ValueError("编号归属变更")):
            batch = self.apply_batch(proj.id, row)
            self.assertEqual((batch["updated"], batch["failed"]), (0, 1))
            self.assertIn("名称库写入失败", batch["details"][0]["reason"])
            self.request("library/batch-scrape/undo", {"batch_id": batch["batch_id"]})
            self.assertFalse(proj.meta.get("rj_code"))
            response = self.request("projects/academy/metadata-apply", row, status=409)
            self.assertIn("项目已保存", response["error"])

    def test_legacy_release_confirmation_uses_fresh_record_and_reaches_catalog(self):
        # 旧前端提交的字段来自 v0.20.22 发行版选择器。
        fixture = Path(__file__).with_name("fixtures") / "metadata/summer_pockets_cover.json"
        recorded = json.loads(fixture.read_text(encoding="utf8"))["vndb"]
        proj = self.make_project("pockets", "Summer Pockets", external_ids={"vndb": "v20424"})
        url = "projects/pockets/edition-options"
        with patch("core.library.metadata_scraper._http_post_json", return_value=recorded):
            option = self.request(url, {})["items"][0]
            legacy = {k: option[k] for k in ("vn", "release_id", "site", "external_id", "title", "languages", "reason")}
            self.request(url, {"choice": {**legacy, "external_id": "3418570"}}, status=409)
            self.assertFalse(proj.meta.get("release_id"))
            saved = self.request(url, {"choice": legacy})["project"]
        self.assertEqual(saved["id_sources"]["steam_app_id"]["release_id"], "r71942")
        self.assertEqual(saved["id_sources"]["steam_app_id"]["url"], recorded["results"][0]["extlinks"][0]["url"])
        self.assertEqual(GameCatalog().lookup_by_external_id("steam", "897220")["id_sources"], saved["id_sources"])

    def test_catalog_v2_backup_rollback_and_unknown_number_source(self):
        from core.library.storage_migration import restore_file_from_backup
        record = self.catalog.upsert_work(canonical_title="洗脳学園", rj_code="RJ318008", steam_app_id="3773380")
        path = self.catalog.db_path
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("ALTER TABLE catalog_games DROP COLUMN id_sources")
            db.execute("DELETE FROM schema_migrations WHERE to_version = 3")
            db.execute("PRAGMA user_version = 2")

        def interrupt(step):
            self.assertEqual(step, "catalog_db:v3")
            raise RuntimeError("中断迁移")

        with self.assertRaisesRegex(RuntimeError, "中断迁移"):
            ensure_catalog_db_migrated(path, step_hook=interrupt)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 2)
            self.assertNotIn("id_sources", [r[1] for r in db.execute("PRAGMA table_info(catalog_games)")])
        migration = ensure_catalog_db_migrated(path)
        self.assertEqual(migration["version"], 3)
        self.assertIn(".bak.v2_", migration["backup_path"])
        self.assertEqual(GameCatalog().lookup_by_external_id("steam", "3773380"), record)
        old = self.make_project("old", "洗脳学園", external_ids=record["external_ids"])
        self.assertEqual(old.stats()["id_sources"]["steam_app_id"]["kind"], "unknown")
        restore_file_from_backup(path, migration["backup_path"])
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT rj_code FROM catalog_games").fetchone()[0], "RJ318008")

    def test_community_name_through_local_preview_confirmation_and_relearning(self):
        # Bangumi 146598 的 name/name_cn 来自 test_scraper_title_provenance.py 的条目。
        title = "十三機兵防衛圏"
        fields = {
            "title_zh": "十三机兵防卫圈", "title_zh_kind": "community", "title_zh_source": "bangumi",
            "title_zh_evidence": [{"source": "bangumi", "external_id": "146598", "locale": "zh-CN"}],
        }
        source = self.make_project("source", title, external_ids={"bangumi": "146598"}, **fields)
        work = self.catalog.record_from_project(source)
        target = self.make_project("target", title, external_ids={"bangumi": "146598"})
        self.catalog.record_from_project(target)
        item = self.preview(target.id)
        self.assertEqual(item["status"], "needs_confirm")
        self.assertEqual(item["proposed"], {})
        candidate, = item["candidates"]
        self.assertEqual(candidate["source"], "local")
        self.assertEqual(candidate["external_id"], work["id"])
        result = self.apply_batch(target.id, candidate)
        self.assertEqual(result["updated"], 1, result)
        for row in (work, candidate, target.meta, GameCatalog().lookup_by_work_id(work["id"])):
            self.assertEqual({k: row[k] for k in fields}, fields)
        self.request("library/batch-scrape/undo", {"batch_id": result["batch_id"]})
        for key in fields:
            self.assertFalse(target.meta.get(key))

    def test_community_title_without_evidence_uses_local_reference_and_resists_relabeling(self):
        source = self.make_project("source", "Moon", title_zh="社区名", title_zh_kind="community", title_zh_source="vndb")
        row = self.catalog.record_from_project(source)
        target = self.make_project("target", "Moon")
        candidate, = self.preview(target.id)["candidates"]
        self.assertEqual(candidate["title_zh_kind"], "community")
        self.assertEqual(candidate["title_zh_source"], "vndb")
        self.assertEqual(candidate["title_zh_evidence"], [{"source": "local", "external_id": row["id"]}])
        self.assertEqual(self.apply_batch(target.id, {**candidate, "title_zh_kind": "official"})["failed"], 1)
        self.assertFalse(target.meta.get("title_zh"))
        legacy = {k: v for k, v in candidate.items() if not k.startswith("title_zh_")}
        self.assertEqual(self.apply_batch(target.id, {**legacy, "title_zh_kind": ""})["updated"], 1)
        self.assertEqual(target.meta["title_zh_kind"], "community")
        self.assertEqual(target.meta["title_zh_source"], "vndb")
        self.assertEqual(target.meta["title_zh_evidence"], candidate["title_zh_evidence"])

    def test_single_apply_preserves_source_and_only_an_edit_marks_manual(self):
        # Steam AppID 和中文名取自《洗脳学園》#43 的项目快照，点选时使用 Steam 简中证据。
        title = "洗脳学園 ~呪人の壺~"
        zh = "洗脑学园 ～咒人之壶～"
        first = self.make_project("first", title)
        self.request("projects/first/metadata-apply", {
            "source": "steam", "external_id": "3773380", "original_title": title, "title_zh": zh,
            "title_zh_kind": "official", "title_zh_locale": "zh-CN",
        })
        self.assertEqual(first.meta["steam_app_id"], "3773380")
        proj = self.make_project("second", title, external_ids={"steam": "3773380"})
        candidate, = self.request("projects/second/metadata-search", {"sources": ["local"]})["results"]
        self.assertEqual(candidate["source"], "local")
        self.assertEqual(candidate["title_zh_evidence"], [{"source": "steam", "external_id": "3773380", "locale": "zh-CN"}])
        self.assertEqual(candidate["id_sources"]["steam_app_id"]["kind"], "store")
        self.assertEqual(candidate["id_sources"], first.meta["id_sources"])
        saved = self.request("projects/second/metadata-apply", candidate)["project"]
        self.assertEqual(saved["steam_app_id"], "3773380")
        self.assertEqual(saved["id_sources"], first.meta["id_sources"])
        again = self.request("projects/second/update-meta", {"title_zh": zh, "note": "已核实"})["project"]
        for row in (saved, again, proj.meta, self.catalog.lookup_by_external_id("steam", "3773380")):
            self.assertEqual(row["title_zh_kind"], "official")
            self.assertEqual(row["title_zh_source"], "steam")
            self.assertEqual(row["title_zh_evidence"], candidate["title_zh_evidence"])
        self.request("projects/second/update-meta", {"title_zh": "洗脑学园"})
        self.assertEqual(proj.meta["title_zh_kind"], "manual")
        self.assertEqual(proj.meta["title_zh_evidence"], [])
        self.request("projects/second/update-meta", {"title_zh": ""})
        self.assertEqual(proj.meta["title_zh_kind"], "manual")
        self.assertEqual(proj.meta["title_zh"], "")
        self.request("projects/second/update-meta", {"steam_app_id": ""})
        self.assertNotIn("steam", proj.meta["external_ids"])

    def test_stale_metadata_apply_keeps_client_cover_token_after_local_candidate_reload(self):
        url = "https://example.com/cover.png"
        source = self.make_project("source", "Moon", title_zh="月之物语", developer="Studio",
                                   cover_url_remote=url, external_ids={"steam": "12345"})
        work = self.catalog.record_from_project(source)
        target = self.make_project("target", "Moon")
        token = cover_lookup_token(target.meta)
        payload = {"source": "local", "external_id": work["id"], "cover_lookup_token": token,
                   "apply_cover": True, "apply_title": False}
        from core.library.catalog_candidates import confirmed_candidate

        def late_catalog_lookup(catalog, candidate, meta):
            resolved = confirmed_candidate(catalog, candidate, meta)
            resolved.pop("cover_lookup_token", None)
            delete_project_cover(target)
            return resolved

        with patch("server.routes_project_media.confirmed_candidate", side_effect=late_catalog_lookup), patch(
            "server.routes_project_media.download_cover_to_project",
        ) as download:
            response = self.request("projects/target/metadata-apply", payload, status=409)
        self.assertIn("封面已更改", response["error"])
        download.assert_not_called()
        self.assertFalse(target.meta.get("developer"))
        self.assertFalse(target.meta.get("external_ids"))
        self.assertEqual(target.meta["cover_source"], "manual_cleared")

    def test_pollution_after_preview_blocks_batch_single_and_cover_only(self):
        title = "ヒプノワーカー～催◯アプリでやりたい放題～"
        proj = self.make_project("main", title, rj_code="RJ01362137")
        row = self.catalog.upsert_work(
            canonical_title=title, title_zh="催眠打工人～用催眠 App 为所欲为～", rj_code="RJ01362137",
            cover_url="https://img.dlsite.jp/modpub/images2/work/doujin/RJ01363000/RJ01362137_img_main.jpg",
        )
        old, = self.preview(proj.id)["candidates"]
        before = proj.meta
        with closing(sqlite3.connect(self.catalog.db_path)) as db, db:
            db.execute("INSERT INTO catalog_external_ids VALUES ('dlsite', 'RJ01738056', ?)", (row["id"],))
        issue, = self.request("library/catalog/conflicts")["conflicts"]
        self.assertEqual(issue["conflicts"][0]["external_ids"], ["RJ01362137", "RJ01738056"])
        self.assertNotIn("cover_url", issue)
        self.assertEqual(self.preview(proj.id)["candidates"], [])
        self.assertEqual(self.request("projects/main/metadata-search", {"sources": ["local"]})["results"], [])
        for action in ("metadata-apply", "cover"):
            self.request(f"projects/main/{action}", old, status=409)
        result = self.apply_batch(proj.id, old)
        self.assertEqual(result["failed"], 1)
        self.assertEqual(result["updated"], 0)
        self.assertEqual(proj.meta, before)

    def test_shared_rj_and_multiple_steam_ids_exclude_every_owner(self):
        first = self.catalog.upsert_work(canonical_title="Moon", rj_code="RJ100001", steam_app_id="111")
        second = self.catalog.upsert_work(canonical_title="Moon", steam_app_id="222")
        clean = self.catalog.upsert_work(canonical_title="Moon", rj_code="RJ100002")
        with closing(sqlite3.connect(self.catalog.db_path)) as db, db:
            db.execute("UPDATE catalog_games SET rj_code = 'rj100001' WHERE id = ?", (second["id"],))
            db.execute("INSERT INTO catalog_external_ids VALUES ('Steam', '333', ?)", (second["id"],))
        conflicts = {row["id"]: row["conflicts"] for row in self.catalog.list_conflicts()}
        self.assertEqual(conflicts[first["id"]][0]["other_work_ids"], [second["id"]])
        self.assertEqual(conflicts[second["id"]][1]["external_ids"], ["222", "333"])
        self.assertIsNone(self.catalog.lookup_by_external_id("steam", "111"))
        self.assertEqual(self.catalog.lookup_by_alias("Moon"), [clean])
        self.assertEqual(self.catalog.search("Moon", limit=1), [clean])

    def test_v1_backup_rollback_parallel_open_and_unknown_title(self):
        path = Path(self.catalog.db_path)
        path.parent.mkdir(parents=True)
        with closing(sqlite3.connect(path)) as db, db:
            db.executescript("""
                PRAGMA user_version = 1;
                CREATE TABLE catalog_games(id TEXT PRIMARY KEY, canonical_title TEXT, title_zh TEXT,
                    developer TEXT, engine TEXT, rj_code TEXT, cover_url TEXT, source TEXT, updated_at INTEGER);
                CREATE TABLE catalog_external_ids(source TEXT, external_id TEXT, game_id TEXT, PRIMARY KEY(source, external_id));
                CREATE TABLE catalog_aliases(norm_key TEXT, alias TEXT, game_id TEXT, alias_type TEXT, PRIMARY KEY(norm_key, game_id));
                INSERT INTO catalog_games VALUES ('work_old', 'あまえんぼ冬', '冬日狂想曲', '', '', 'RJ01043101', '', 'local_project', 0);
                INSERT INTO catalog_external_ids VALUES ('dlsite', 'rj01043101', 'work_old');
            """)

        def interrupt(step):
            self.assertEqual(step, "catalog_db:v2")
            raise RuntimeError("中断迁移")

        with self.assertRaisesRegex(RuntimeError, "中断迁移"):
            ensure_catalog_db_migrated(str(path), step_hook=interrupt)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 1)
            self.assertNotIn("title_zh_kind", [r[1] for r in db.execute("PRAGMA table_info(catalog_games)")])
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(list(pool.map(lambda _: GameCatalog().count(), range(8))), [1] * 8)
        self.assertEqual(len(list(path.parent.glob("*.bak.v1_*"))), 2)
        self.assertEqual(self.catalog.list_conflicts(), [])
        proj = self.make_project("winter", "あまえんぼ冬", rj_code="RJ01043101")
        candidate, = self.preview(proj.id)["candidates"]
        self.assertEqual(self.apply_batch(proj.id, candidate)["updated"], 1)
        self.assertEqual(proj.meta["title_zh"], "冬日狂想曲")
        self.assertEqual(proj.meta["title_zh_kind"], "unknown")
        self.assertEqual(proj.meta["title_zh_source"], "local")
        self.assertEqual(proj.meta["title_zh_evidence"], [{"source": "local", "external_id": "work_old"}])
