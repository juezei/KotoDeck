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
        saved = self.request("projects/second/metadata-apply", candidate)["project"]
        self.assertEqual(saved["steam_app_id"], "3773380")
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
