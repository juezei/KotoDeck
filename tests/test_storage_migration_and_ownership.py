"""Unit tests for F5: data ownership, versioned migrations, rollback recovery, and legacy fixtures."""
from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

import core.common as _common
from core.library import catalog as _catalog_mod
from core.library import project as _project_mod
from core.library.cache_store import compute_context_hash
from core.library.packaging import export_ntpack, import_ntpack
from core.library.project import Project
from core.library.storage_migration import (
    CACHE_DB_SCHEMA_VERSION,
    CATALOG_DB_SCHEMA_VERSION,
    PROJECT_META_SCHEMA_VERSION,
    HigherVersionDataError,
    CrossMediaJournal,
    ensure_cache_db_migrated,
    ensure_catalog_db_migrated,
    migrate_project_meta_file,
)
from core.translation.rules import load_rules, save_rules

ROOT = Path(__file__).resolve().parent.parent
LEGACY_FIXTURES = ROOT / "tests" / "fixtures" / "legacy"


class TestStorageMigrationAndOwnership(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.projects_dir = Path(self._tmp.name) / "projects"
        self.projects_dir.mkdir(parents=True, exist_ok=True)
        self._patches = [
            mock.patch.object(_common, "PROJECTS_DIR", str(self.projects_dir)),
            mock.patch.object(_project_mod, "PROJECTS_DIR", str(self.projects_dir)),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in reversed(self._patches):
            p.stop()
        self._tmp.cleanup()

    def _copy_v095_project(self, target_id: str = "ScarletLaw_legacy_a1b2c3") -> Path:
        src = LEGACY_FIXTURES / "v095_project"
        dst = self.projects_dir / target_id
        shutil.copytree(src, dst)
        return dst

    def test_legacy_v095_project_first_migration_and_idempotency(self):
        pdir = self._copy_v095_project()
        self.assertFalse((pdir / "cache.db").exists())

        # Migrate meta.json v0 -> v2
        meta_res = migrate_project_meta_file(str(pdir / "meta.json"))
        self.assertTrue(meta_res["migrated"])
        self.assertEqual(meta_res["version"], PROJECT_META_SCHEMA_VERSION)
        self.assertTrue(Path(meta_res["backup_path"]).is_file())

        # Open Project -> triggers cache.db migration from translation_cache.json
        proj = Project("ScarletLaw_legacy_a1b2c3")
        cache = proj.load_cache()
        self.assertEqual(
            cache,
            {
                "美咲が待ってるよ。": "美崎在等你呢。",
                "おはよう、[mc]！今日もいい天気だね。": "早上好，[mc]！今天天气也真好呢。",
                "Start Game": "开始游戏",
                "Load Save": "读取存档",
            },
        )
        # Verify schema_version, user_version, glossary, terms, and rules
        self.assertEqual(proj.meta["schema_version"], PROJECT_META_SCHEMA_VERSION)
        self.assertEqual(len(proj.meta["installations"]), 1)
        self.assertEqual(proj.meta["installations"][0]["version"], "0.9.5")

        conn = sqlite3.connect(proj.cache_db_path)
        try:
            ver = conn.execute("PRAGMA user_version").fetchone()[0]
            mig_rows = conn.execute("SELECT from_version, to_version FROM schema_migrations ORDER BY id").fetchall()
        finally:
            conn.close()
        self.assertEqual(ver, CACHE_DB_SCHEMA_VERSION)
        self.assertEqual(mig_rows, [(0, 1), (1, 2)])

        glossary = json.loads((pdir / "glossary.json").read_text(encoding="utf-8"))
        self.assertEqual(glossary[0]["zh"], "美崎")
        terms = json.loads((pdir / "terms.json").read_text(encoding="utf-8"))
        self.assertEqual(terms, {"美咲": "美崎", "緋色の掟": "绯红之律"})
        rules = load_rules(proj)
        self.assertEqual(rules["dnt"], ["ScarletLaw"])
        self.assertEqual(rules["pre_replace"][0]["dst"], "美崎")

        # Repeat migration -> idempotent no-op
        meta_repeat = migrate_project_meta_file(str(pdir / "meta.json"))
        self.assertFalse(meta_repeat["migrated"])
        db_repeat = ensure_cache_db_migrated(proj.cache_db_path, legacy_json_path=proj.cache_path)
        self.assertFalse(db_repeat["migrated"])

    def test_mid_migration_failure_rolls_back_and_reopen_succeeds(self):
        pdir = self._copy_v095_project()
        # Seed a v1 cache.db first
        db_path = str(pdir / "cache.db")
        conn = sqlite3.connect(db_path)
        try:
            conn.execute(
                "CREATE TABLE entries (src TEXT PRIMARY KEY, dst TEXT NOT NULL, source TEXT NOT NULL, status TEXT NOT NULL, updated_at INTEGER NOT NULL)"
            )
            conn.execute(
                "INSERT INTO entries VALUES (?, ?, ?, ?, ?)",
                ("美咲が待ってるよ。", "美崎在等你呢。", "manual", "locked", 1730003600),
            )
            conn.execute("PRAGMA user_version = 1")
            conn.commit()
        finally:
            conn.close()

        def _boom_on_v2(stage: str):
            if stage == "cache_db:v2":
                raise RuntimeError("simulated power loss at v2")

        with self.assertRaises(RuntimeError):
            ensure_cache_db_migrated(db_path, step_hook=_boom_on_v2)

        # Must automatically roll back to v1 and preserve row untouched
        conn = sqlite3.connect(db_path)
        try:
            ver = conn.execute("PRAGMA user_version").fetchone()[0]
            row = conn.execute("SELECT dst, source, status FROM entries WHERE src = ?", ("美咲が待ってるよ。",)).fetchone()
        finally:
            conn.close()
        self.assertEqual(ver, 1)
        self.assertEqual(row, ("美崎在等你呢。", "manual", "locked"))

        # Reopen without injected failure -> completes cleanly to v2
        res = ensure_cache_db_migrated(db_path)
        self.assertTrue(res["migrated"])
        self.assertEqual(res["version"], CACHE_DB_SCHEMA_VERSION)

    def test_cross_media_journal_rollback_and_interrupted_recovery(self):
        pdir = self._copy_v095_project()
        proj = Project("ScarletLaw_legacy_a1b2c3")
        pack_path = str(LEGACY_FIXTURES / "v095_sample.ntpack")

        # 1. Inject failure after SQLite cache write but before JSON commit -> automatic rollback
        def _fail_after_cache(stage: str):
            if stage == "ntpack:cache_written":
                raise IOError("simulated disk interrupt during ntpack import")

        with self.assertRaises(IOError):
            import_ntpack(proj, pack_path, overwrite=True, step_hook=_fail_after_cache)

        # Line only present in v095_sample.ntpack must NOT remain in cache.db after rollback
        self.assertIsNone(proj.get_cached("放課後、屋上に来てくれる？"))
        self.assertFalse((pdir / ".migration_journal.json").exists())

        # 2. Simulate uncleaned crash journal left on disk -> Project() startup recovers automatically
        bak_db = str(pdir / "cache.db.crashbak")
        shutil.copy2(proj.cache_db_path, bak_db)
        proj.update_cache({"CORRUPTED_UNCOMMITTED": "脏数据"}, source="imported", status="auto")
        self.assertEqual(proj.get_cached("CORRUPTED_UNCOMMITTED"), "脏数据")

        journal_file = pdir / ".migration_journal.json"
        journal_file.write_text(
            json.dumps(
                {
                    "status": "in_progress",
                    "operation": "simulated_crash",
                    "backups": {proj.cache_db_path: bak_db},
                    "existed": {proj.cache_db_path: True},
                }
            ),
            encoding="utf-8",
        )

        recovered_proj = Project("ScarletLaw_legacy_a1b2c3")
        self.assertIsNone(recovered_proj.get_cached("CORRUPTED_UNCOMMITTED"))
        self.assertEqual(recovered_proj.get_cached("美咲が待ってるよ。"), "美崎在等你呢。")
        self.assertFalse(journal_file.exists())

    def test_higher_version_data_refuses_writes(self):
        pdir = self._copy_v095_project()
        proj = Project("ScarletLaw_legacy_a1b2c3")

        # 1. Higher version cache.db (user_version = 99)
        conn = sqlite3.connect(proj.cache_db_path)
        try:
            conn.execute("PRAGMA user_version = 99")
            conn.commit()
        finally:
            conn.close()
        proj.cache_store._initialized = False
        with self.assertRaises(HigherVersionDataError):
            proj.update_cache({"NewLine": "新译文"})

        # 2. Higher version meta.json (schema_version = 99)
        meta_file = pdir / "meta.json"
        meta_data = json.loads(meta_file.read_text(encoding="utf-8"))
        meta_data["schema_version"] = 99
        meta_file.write_text(json.dumps(meta_data), encoding="utf-8")
        with self.assertRaises(HigherVersionDataError):
            proj.save_meta(note="should be blocked")

        # 3. Higher version rules.json (schema_version = 99)
        (pdir / "rules.json").write_text(json.dumps({"schema_version": 99, "dnt": []}), encoding="utf-8")
        with self.assertRaises(HigherVersionDataError):
            load_rules(proj)
        with self.assertRaises(HigherVersionDataError):
            save_rules(proj, {"dnt": ["X"]})

        # 4. Higher version game_catalog.db (user_version = 99)
        cat_db = str(self.projects_dir / "_catalog" / "game_catalog.db")
        ensure_catalog_db_migrated(cat_db)
        cconn = sqlite3.connect(cat_db)
        try:
            cconn.execute("PRAGMA user_version = 99")
            cconn.commit()
        finally:
            cconn.close()
        with self.assertRaises(HigherVersionDataError):
            _catalog_mod.GameCatalog(cat_db).upsert_work(canonical_title="Test")

        # 5. Higher version .ntpack (format_version = 99)
        future_pack = Path(self._tmp.name) / "future.ntpack"
        with zipfile.ZipFile(future_pack, "w") as zf:
            zf.writestr("manifest.json", json.dumps({"format": "ntpack", "format_version": 99}))
            zf.writestr("entries.json", json.dumps([{"src": "A", "dst": "B"}]))
        # Restore valid cache.db first so only ntpack version triggers
        conn = sqlite3.connect(proj.cache_db_path)
        try:
            conn.execute(f"PRAGMA user_version = {CACHE_DB_SCHEMA_VERSION}")
            conn.commit()
        finally:
            conn.close()
        proj.cache_store._initialized = False
        with self.assertRaises(HigherVersionDataError):
            import_ntpack(proj, str(future_pack))

    def test_data_ownership_matrix_behaviors(self):
        self._copy_v095_project()
        proj = Project("ScarletLaw_legacy_a1b2c3")

        # 1. Work + multi-version installations: switching preserves old installation & cache
        # Legacy v0.9.5 meta.json already provides the initial installation (D:\Games\ScarletLaw-0.9.5-pc)
        self.assertEqual(len(proj.get_installations()), 1)
        v1_dir = str(Path(self._tmp.name) / "ScarletLaw-0.9.5-pc")
        v2_dir = str(Path(self._tmp.name) / "ScarletLaw-1.0.0-pc")
        Path(v1_dir).mkdir()
        Path(v2_dir).mkdir()
        inst1 = proj.add_or_update_installation(v1_dir, engine="renpy", version="0.9.5", activate=True)
        inst2 = proj.add_or_update_installation(v2_dir, engine="renpy", version="1.0.0", activate=True)
        self.assertEqual(len(proj.get_installations()), 3)
        proj.activate_installation(inst1["id"])
        self.assertEqual(proj.meta["active_installation_id"], inst1["id"])
        self.assertEqual(len(proj.get_installations()), 3)
        self.assertEqual(proj.get_cached("美咲が待ってるよ。"), "美崎在等你呢。")
        proj.activate_installation(inst2["id"])

        # 2. Confirmed character names & terms belong to the work and are not silently overwritten
        pack_path = str(LEGACY_FIXTURES / "v095_sample.ntpack")
        res = import_ntpack(proj, pack_path, overwrite=False)
        self.assertEqual(res["imported_entries"], 1)  # Only the missing line added
        self.assertEqual(proj.get_cached("放課後、屋上に来てくれる？"), "放学后，你能来天台一趟吗？")
        # User-confirmed glossary note in v095_project is NOT overwritten when overwrite=False
        gloss_after = json.loads((self.projects_dir / proj.id / "glossary.json").read_text(encoding="utf-8"))
        self.assertEqual(gloss_after[0]["note"], "玩家确认译名：美崎（非美咲）")

        # Export v2 ntpack and verify restore/switch via overwrite=True
        exported = export_ntpack(proj, out_path=str(Path(self._tmp.name) / "backup_v2.ntpack"), pack_label="精修方案A")
        self.assertEqual(exported["manifest"]["format_version"], 2)
        self.assertEqual(exported["manifest"]["pack_label"], "精修方案A")

        proj.update_cache({"放課後、屋上に来てくれる？": "临时机翻版本"}, source="llm", status="auto")
        self.assertEqual(proj.get_cached("放課後、屋上に来てくれる？"), "临时机翻版本")
        import_ntpack(proj, exported["out"], overwrite=True)
        self.assertEqual(proj.get_cached("放課後、屋上に来てくれる？"), "放学后，你能来天台一趟吗？")

        # 3. Granular locks: character glossary lock does NOT lock dialogue line; context override reverts independently
        # Dialogue line with status='auto' can be retranslated even though '美咲'->'美崎' is in glossary & terms
        proj.update_cache({"美咲、おはよう！": "美咲，早安！"}, source="llm", status="auto")
        proj.update_cache({"美咲、おはよう！": "美崎，早安！"}, source="llm", status="auto", respect_locked=True)
        self.assertEqual(proj.get_cached("美咲、おはよう！"), "美崎，早安！")

        # Context override for a specific scene/speaker can be deleted without harming global cache
        chash = compute_context_hash("Start Game", speaker="narrator", scene_id="epilogue:1", engine="renpy")
        proj.update_context_cache(
            [{"context_hash": chash, "src": "Start Game", "speaker": "narrator", "scene_id": "epilogue:1", "dst": "开启终章"}],
            source="manual",
            status="locked",
        )
        resolved_ctx = proj.resolve_cached("Start Game", speaker="narrator", scene_id="epilogue:1")
        self.assertEqual(resolved_ctx["dst"], "开启终章")
        self.assertEqual(resolved_ctx["tier"], "context_locked")

        self.assertTrue(proj.delete_context_entry(chash))
        resolved_fallback = proj.resolve_cached("Start Game", speaker="narrator", scene_id="epilogue:1")
        self.assertEqual(resolved_fallback["dst"], "开始游戏")
        self.assertEqual(resolved_fallback["tier"], "global_auto")


if __name__ == "__main__":
    unittest.main()
