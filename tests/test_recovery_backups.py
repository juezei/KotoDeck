"""Reject damaged snapshots before touching current files."""
from contextlib import closing
from pathlib import Path
import os
import shutil
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from core.common import load_json, save_json
from core.library import storage_migration as sm
from core.library.catalog import GameCatalog
from core.library.project import Project


class BackupRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        p = self.p = Project('legacy', projects_dir=self.root)
        p.save_meta(name='Scarlet Law')
        p.update_cache({'Start Game': '开始游戏'}, source='manual', status='locked')
        save_json(p.terms_path, {'美咲': '美崎'})
        save_json(p.glossary_path, [{'var': '', 'name': 'Alpha', 'note': '手改'}])

    def interrupt(self):
        p = self.p
        paths = [p.cache_db_path, p.glossary_path, p.audit_path, p.terms_path]
        journal = sm.CrossMediaJournal(p.dir, 'extract_snapshot').begin(paths)
        p.update_cache({'Start Game': '临时译文'})
        save_json(p.glossary_path, [])
        save_json(p.audit_path, {'partial': True})
        save_json(p.terms_path, {})
        return journal

    def files(self):
        return {path.name: path.read_bytes() for path in Path(self.p.dir).iterdir() if path.is_file()}

    def reopen(self):
        return Project(self.p.id, projects_dir=self.root)

    def assert_stopped(self):
        before = self.files()
        with self.assertRaises(sm.MigrationVerificationError):
            self.reopen()
        self.assertEqual(self.files(), before)

    @unittest.skipUnless(os.name == 'nt', '需要 Windows 短路径')
    def test_legacy_journal_with_short_parent_and_long_target(self):
        import ctypes

        journal = self.interrupt()
        directory = Path(self.p.dir)
        buffer = ctypes.create_unicode_buffer(32768)
        length = ctypes.windll.kernel32.GetShortPathNameW(str(directory), buffer, len(buffer))
        self.assertTrue(0 < length < len(buffer))
        short = Path(buffer.value)
        if short == directory:
            self.skipTest('卷未启用 8.3 短文件名')
        data = load_json(journal.journal_path)
        del data['hashes']
        for target, backup in journal.backups.items():
            if backup:
                data['backups'][target] = str(short / Path(backup).name)
        alias = str(short / 'cache.db')
        data['backups'][alias] = ''
        data['existed'][alias] = False
        save_json(journal.journal_path, data)
        self.assert_stopped()
        del data['backups'][alias], data['existed'][alias]
        save_json(journal.journal_path, data)
        self.assertEqual(self.reopen().get_cached('Start Game'), '开始游戏')
        self.assertFalse(Path(journal.journal_path).exists())

    def test_bad_legacy_json_or_unrelated_sqlite_stops_entire_group(self):
        j = self.interrupt()
        data = load_json(j.journal_path)
        del data['hashes']
        save_json(j.journal_path, data)
        unrelated = self.root / 'other.db'
        with closing(sqlite3.connect(unrelated)) as db:
            db.execute('CREATE TABLE other (id INTEGER)')
        p = self.p
        for target, bad in ((p.terms_path, b'['), (p.cache_db_path, b'damaged SQLite'),
                            (p.glossary_path, b'{}'), (p.cache_db_path, unrelated.read_bytes())):
            with self.subTest(target=target, size=len(bad)):
                backup = Path(j.backups[target])
                original = backup.read_bytes()
                backup.write_bytes(bad)
                try:
                    self.assert_stopped()
                finally:
                    backup.write_bytes(original)
        self.assertEqual(self.reopen().get_locked_keys(), {'Start Game'})
        self.assertFalse(Path(p.audit_path).exists())

    def test_copy_failure_on_last_target_leaves_current_batch_and_can_retry(self):
        j = self.interrupt()
        before = self.files()
        copy = shutil.copy2

        def fail_last(src, dst, **kwargs):
            if Path(src) == Path(j.backups[self.p.terms_path]):
                raise OSError('disk full')
            return copy(src, dst, **kwargs)

        with patch.object(shutil, 'copy2', side_effect=fail_last):
            with self.assertRaisesRegex(OSError, 'disk full'):
                self.reopen()
        self.assertEqual(self.files(), before)
        self.assertEqual(self.reopen().get_cached('Start Game'), '开始游戏')
        self.assertFalse(Path(j.journal_path).exists())

    def test_invalid_journal_or_overlapping_targets_preserve_evidence(self):
        j = self.interrupt()
        data = load_json(j.journal_path)
        for invalid in ([], dict(data, backups=['missing']), dict(data, hashes={}), dict(data, hashes=None),
                        dict(data, existed={**j.existed, self.p.terms_path: 1})):
            with self.subTest(value=type(invalid)):
                save_json(j.journal_path, invalid)
                self.assert_stopped()
        for target in (str(self.root / 'elsewhere.json'), j.backups[self.p.terms_path], j.journal_path):
            with self.subTest(target=target):
                save_json(j.journal_path, dict(data, backups={**j.backups, target: ''},
                                               existed={**j.existed, target: False}))
                self.assert_stopped()

    def test_bad_catalog_downgrade_preserves_database_and_sidecars(self):
        path = str(self.root / 'game_catalog.db')
        GameCatalog(path).upsert_work(canonical_title='洗脳学園', rj_code='RJ318008', steam_app_id='3773380')
        backup = Path(sm.backup_sqlite_consistent(path, 3))
        live = [Path(path + suffix) for suffix in ('', '-wal', '-shm')]
        for sidecar in live[1:]:
            sidecar.write_bytes(b'keep')
        before = [file.read_bytes() for file in live]
        for payload in (b'', b'broken', Path(self.p.cache_db_path).read_bytes()):
            with self.subTest(size=len(payload)):
                backup.write_bytes(payload)
                with self.assertRaises(sm.MigrationVerificationError):
                    sm.restore_file_from_backup(path, str(backup))
                self.assertEqual([file.read_bytes() for file in live], before)

    def test_migration_failure_does_not_install_a_swapped_valid_backup(self):
        path = str(self.root / 'game_catalog.db')
        GameCatalog(path).upsert_work(canonical_title='洗脳学園', rj_code='RJ318008', steam_app_id='3773380')
        with closing(sqlite3.connect(path)) as db, db:
            db.execute('ALTER TABLE catalog_games DROP COLUMN id_sources')
            db.execute('DELETE FROM schema_migrations WHERE to_version=3')
            db.execute('PRAGMA user_version=2')

        def damage_backup(step):
            self.assertEqual(step, 'catalog_db:v3')
            [backup] = self.root.glob('game_catalog.db.bak.v2_*')
            with closing(sqlite3.connect(backup)) as db, db:
                db.execute('DELETE FROM catalog_external_ids')
            raise OSError('migration interrupted')

        with self.assertRaises(sm.MigrationVerificationError):
            sm.ensure_catalog_db_migrated(path, step_hook=damage_backup)
        self.assertEqual(GameCatalog(path).lookup_by_external_id('steam', '3773380')['rj_code'], 'RJ318008')

    def test_failed_database_replace_keeps_live_sidecars(self):
        p = self.p
        backup = sm.backup_sqlite_consistent(p.cache_db_path, 2)
        for suffix in ('-wal', '-shm'):
            Path(p.cache_db_path + suffix).write_bytes(b'live')
        before = self.files()
        replace = os.replace

        def locked(src, dst):
            if Path(dst) == Path(p.cache_db_path):
                raise PermissionError('busy')
            return replace(src, dst)

        with patch.object(os, 'replace', side_effect=locked):
            with self.assertRaisesRegex(PermissionError, 'busy'):
                sm.restore_file_from_backup(p.cache_db_path, backup)
        self.assertEqual(self.files(), before)

    def test_prior_empty_database_rolls_back_to_version_zero(self):
        path = self.root / 'cache.db'
        path.touch()

        def interrupt(step):
            raise OSError('interrupted on ' + step)

        with self.assertRaisesRegex(OSError, 'cache_db:v1'):
            sm.ensure_cache_db_migrated(str(path), step_hook=interrupt)
        with closing(sqlite3.connect(path)) as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone(), (0,))
            self.assertEqual(db.execute('SELECT name FROM sqlite_master').fetchall(), [])
        self.assertTrue(sm.ensure_cache_db_migrated(str(path))['migrated'])

    def test_changed_metadata_backup_cannot_replace_legacy_card(self):
        path = self.root / 'meta.json'
        old = dict(name='Scarlet Law', title_zh='', title_zh_confirmed=True)
        save_json(path, old)

        def interrupt(step):
            [backup] = self.root.glob('meta.json.bak.v0_*')
            save_json(backup, dict(old, title_zh='其他标题'))
            raise OSError(step)

        with self.assertRaises(sm.MigrationVerificationError):
            sm.migrate_project_meta_file(str(path), step_hook=interrupt)
        self.assertEqual(load_json(path), old)
