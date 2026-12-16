import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from core.common import load_json, save_json
from core.library import project, storage_migration as sm
from core.library.packaging import export_ntpack, import_ntpack


class ImportRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(project, 'PROJECTS_DIR', self.root))
        self.p = project.Project('sample')
        self.p.save_meta(name='Sample', game_dir=self.root, engine='renpy')
        self.p.update_cache({'A': 'old'}, source='manual', status='locked')
        save_json(self.p.terms_path, {'A': 'old'})
        self.pack = export_ntpack(self.p)['out']

    def test_refresh_cannot_recover_active_import(self):
        p = self.p
        p.save_cache({})
        save_json(p.terms_path, {})
        started = threading.Event()
        def refresh():
            started.set()
            return project.list_projects()
        with ThreadPoolExecutor(1) as pool:
            def during(stage):
                if stage == 'ntpack:cache_written':
                    self.assertEqual(project.Project(p.id).get_cached('A'), 'old')
                    self.refresh = pool.submit(refresh)
                    self.assertTrue(started.wait(3))
                    self.assertFalse(self.refresh.done())
            import_ntpack(p, self.pack, step_hook=during)
            self.assertEqual(len(self.refresh.result(timeout=5)), 1)
        self.assertEqual(p.load_cache(), {'A': 'old'})
        self.assertEqual(load_json(p.terms_path), {'A': 'old'})

    def test_preflight_all_files_before_replacing_any(self):
        p = self.p
        j = sm.CrossMediaJournal(p.dir, 'test').begin([p.cache_db_path, p.terms_path])
        p.update_cache({'B': 'keep'})
        save_json(p.terms_path, {'B': 'keep'})
        backup = Path(j.backups[p.terms_path])
        backup.unlink()
        for damaged in (False, True):
            if damaged:
                backup.write_text('{}', encoding='utf-8')
            with self.assertRaises(sm.MigrationVerificationError):
                project.Project(p.id)
            self.assertTrue(Path(j.journal_path).exists())
            self.assertEqual(p.get_cached('B'), 'keep')
            self.assertEqual(load_json(p.terms_path), {'B': 'keep'})

    def test_save_repairs_old_and_incomplete_v2_once(self):
        for version in (0, 2):
            p = project.Project(f'legacy{version}')
            save_json(p.meta_path, {'schema_version': version, 'name': 'Sample', 'game_dir': self.root})
            p.save_meta(note='new')
            self.assertEqual(p.meta['installations'][0]['id'], p.meta['active_installation_id'])
            self.assertTrue(p.meta['original_title'])
            project.Project(p.id).save_meta(note='again')
            self.assertEqual(len(list(Path(p.dir).glob('meta.json.bak.*'))), 1)

    def test_restore_requires_confirmation_and_supports_undo(self):
        p = self.p
        p.update_cache({'B': 'keep', 'A': 'local'})
        p.update_context_cache([{'src': 'A', 'dst': 'scene', 'scene_id': 'one'}])
        import_ntpack(p, self.pack)
        self.assertEqual(p.get_cached('A'), 'local')
        import_ntpack(p, self.pack, overwrite=True)
        self.assertEqual(p.get_cached('B'), 'keep')
        with self.assertRaises(ValueError):
            import_ntpack(p, self.pack, mode='restore')
        with self.assertRaises(ValueError):
            import_ntpack(p, Path('tests/fixtures/legacy/v095_sample.ntpack'), mode='restore', confirm_restore=True)
        res = import_ntpack(p, self.pack, mode='restore', confirm_restore=True)
        self.assertEqual(p.get_locked_keys(), {'A'})
        self.assertEqual(p.load_cache(), {'A': 'old'})
        self.assertEqual(p.list_context_entries(), [])
        import_ntpack(p, res['backup_path'], mode='restore', confirm_restore=True)
        self.assertEqual(p.get_cached('B'), 'keep')
        self.assertEqual(p.list_context_entries()[0]['dst'], 'scene')

    def test_interrupted_restore_rolls_back_db_and_json(self):
        p = self.p
        self.assertTrue(p.meta['active_installation_id'])
        p.update_cache({'B': 'local'}, source='manual', status='locked')
        save_json(p.terms_path, {'B': 'local'})
        def interrupt(stage):
            if stage == 'ntpack:json_written':
                raise OSError('forced interruption')
        with self.assertRaisesRegex(OSError, 'forced interruption'):
            import_ntpack(p, self.pack, mode='restore', confirm_restore=True, step_hook=interrupt)
        reopened = project.Project(p.id)
        self.assertEqual(reopened.get_cached('B'), 'local')
        self.assertIn('B', reopened.get_locked_keys())
        self.assertEqual(load_json(reopened.terms_path), {'B': 'local'})
        self.assertFalse(Path(p.dir, '.migration_journal.json').exists())
