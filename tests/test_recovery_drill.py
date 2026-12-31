"""Offline recovery across project snapshots, work groups, configuration and both save vaults."""
from contextlib import closing
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

from core import storage_paths as paths
from core.common import load_json, save_json
from core.library import collections, saves, storage_migration as sm, translation_memory, work_groups
from core.library.catalog import GameCatalog
from core.library.chinese_localization import review_installation
from core.library.extraction import extract_snapshot, transaction
from core.library.packaging import export_ntpack, import_ntpack
from core.library.project import Project
from core.library.recovery import importing
from core.library.runtime_sources import record, review_observations
from core.translation.task_queue import TaskQueueStore
from server import settings_store
from server.workbench_queries import get_scene_entries, search_entries


FIXTURES = Path(__file__).resolve().parent / 'fixtures'
LEGACY = FIXTURES / 'legacy/v095_project'
LINE = '美咲が待ってるよ。'
# Archived The Charlie’s Trial observation and coordinates (test_installation_snapshots.py).
OCR = 'Charlie always said no, and always ended up saying yes.'
BOX = '10,20,610,180'
PRIMARY, MEMBER = 'scarlet_40', 'scarlet_41'


class LegacyReplay:
    """Replay stored extraction output without opening any installed game."""
    name = 'renpy'

    def _extract(self, stage, directory, progress, stop):
        contexts = load_json(LEGACY / 'dialogue_contexts.json')
        contexts['engine'] = self.name
        contexts['scenes'].append(dict(id='script.rpy:20', file='script.rpy', entries=[
            dict(id='s4', speaker='misaki', text=LINE), dict(id='s5', text=Path(directory).name),
        ]))
        for scene in contexts['scenes']:
            for entry in scene['entries']:
                entry['type'] = 'dialogue' if entry.get('speaker') else 'narration'
        save_json(stage.contexts_path, contexts)
        save_json(stage.ui_path, load_json(LEGACY / 'ui_texts.json'))
        save_json(stage.audit_path, {'scanned_files': 1})
        return {}


class ChangedReplay(LegacyReplay):
    def _extract(self, stage, directory, progress, stop):
        result = super()._extract(stage, directory, progress, stop)
        save_json(stage.glossary_path, [{'name': 'Beta'}])
        save_json(stage.ui_path, {'items': [{'file': 'menu', 'text': 'New UI', 'type': 'ui'}]})
        stage.update_cache({'New UI': '新界面'})
        return result


def interrupt_writer(projects):
    """Run only in the isolated child. Exit between writes without unwinding the journal."""
    p = Project(PRIMARY, projects_dir=projects, must_exist=True)
    targets = [p.contexts_path, p.ui_path, p.audit_path, p.glossary_path,
               p.runtime_path, p.meta_path, p.cache_db_path]
    with importing(p), transaction(p, targets):
        save_json(p.contexts_path, {'scenes': []})
        save_json(p.ui_path, {'items': []})
        save_json(p.audit_path, {'partial': True})
        save_json(p.glossary_path, [{'name': 'Beta'}])
        save_json(p.runtime_path, {})
        p.update_cache({LINE: '未提交', 'Partial': '中断'})
        p.delete_context_entry(p.list_context_entries()[0]['context_hash'])
        p.save_meta(note='中断', text_extractions={})
        os._exit(34)


def file_contents(directory):
    return {p.relative_to(directory): p.read_bytes() for p in directory.rglob('*') if p.is_file()}


class RecoveryDrillTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix='kd-drill-'))).resolve()
        self.data = self.root / 'data'
        self.projects = self.data / 'projects'
        self.custom = self.root / 'custom-vault'
        self.enterContext(patch.object(settings_store, 'load_dotenv'))
        self.enterContext(patch.dict(os.environ, {'OPENAI_API_KEY': '', 'OPENAI_BASE_URL': ''}))
        # v0.20.31 #171: two installations on the 0.4.0 card and a separate 0.4.1 card.
        p = self.legacy_project(PRIMARY, '猩红法则0.4.0', '四零人工')
        self.a = p.meta['active_installation_id']
        review_installation(p, self.a, manual_source='official')
        record(p, [OCR], 'ocr', installation=self.a, region=BOX)
        review_observations(p, dict(installation=self.a, confirm=OCR, source='ocr', region=BOX))
        review_observations(p, dict(installation=self.a, op='clear', confirm=True))
        self.extract(p)
        self.assertEqual(review_observations(p, {})['total'], 0)
        second = self.root / 'ScarletLaw-standard-0.4.2-pc'
        second.mkdir()
        self.b = p.add_or_update_installation(str(second), engine='renpy', version='0.4.2')['id']
        p.activate_installation(self.b)
        review_installation(p, self.b, manual_source='community')
        self.extract(p)
        record(p, ['Pending B'], 'ocr', installation=self.b, region=BOX)
        self.other_install = self.workbench(p)
        p.activate_installation(self.a)
        p.save_meta(title_zh='', title_zh_kind='manual', title_zh_confirmed=True)
        other = self.legacy_project(MEMBER, 'ScarletLaw-0.4.1-pc', '四一人工')
        review_installation(other, other.meta['active_installation_id'], manual_source='machine')
        other.save_meta(title_zh='猩红法则', title_zh_kind='manual', title_zh_confirmed=True)
        plan = work_groups.reconcile(self.projects, PRIMARY, [MEMBER])
        work_groups.reconcile(self.projects, PRIMARY, [MEMBER], action='apply', token=plan['token'])
        self.expected = {pid: self.snapshot(self.open_project(pid)) for pid in (PRIMARY, MEMBER)}

    def open_project(self, pid=PRIMARY):
        return Project(pid, projects_dir=self.projects, must_exist=True)

    def extract(self, p):
        extract_snapshot(LegacyReplay(), p, p.meta['game_dir'], None, None)

    def legacy_project(self, pid, folder, translation):
        directory = self.root / folder
        directory.mkdir()
        dst = shutil.copytree(LEGACY, self.projects / pid)
        meta = load_json(dst / 'meta.json')
        meta.update(id=pid, name='Scarlet Law', game_dir=str(directory))
        save_json(dst / 'meta.json', meta)
        p = self.open_project(pid)
        self.assertEqual(p.load_cache(), load_json(LEGACY / 'translation_cache.json'))
        self.extract(p)
        cards = load_json(p.glossary_path)
        for name in ('Alpha', 'Beta'):
            cards.append(dict(var='', name=name, manual_name=True, zh=translation + name,
                              manual_aliases=[name.lower()], style='轻声', relations='朋友', note=pid))
        save_json(p.glossary_path, cards)
        p.update_cache({LINE: translation}, source='manual', status='locked')
        rows = []
        for index, scene in enumerate(load_json(p.contexts_path)['scenes']):
            entry = get_scene_entries(p, index)['items'][0]
            self.assertEqual((entry['src'], entry['speaker']), (LINE, 'misaki'))
            rows.append(dict(src=LINE, dst=translation + str(index), speaker=entry['speaker'],
                             scene_id=scene.get('context_scene_id', scene['scene_id']),
                             next_src=entry['next_src'], context_hash=entry['context_hash']))
        p.update_context_cache(rows, source='manual', status='locked')
        return p

    def workbench(self, p):
        return dict(sources=p.extracted_sources(), contexts=load_json(p.contexts_path), ui=load_json(p.ui_path),
                    audit=load_json(p.audit_path), runtime=load_json(p.runtime_path, {}),
                    observations=review_observations(p, {}), cards=load_json(p.glossary_path),
                    scenes=[get_scene_entries(p, i)['items'] for i in range(2)])

    def snapshot(self, p):
        return dict(meta=p.meta, cache=p.load_cache(), locks=p.get_locked_keys(), entries=p.get_cache_meta(),
                    overrides=sorted(p.list_context_entries(), key=lambda row: row['context_hash']),
                    terms=load_json(p.terms_path), rules=load_json(p.rules_path), workbench=self.workbench(p))

    def check_projects(self):
        self.assertEqual(work_groups.work_groups(self.projects), {PRIMARY: [PRIMARY, MEMBER]})
        for pid, text in ((PRIMARY, '四零人工'), (MEMBER, '四一人工')):
            p = self.open_project(pid)
            self.assertEqual(self.snapshot(p), self.expected[pid])
            self.assertEqual(p.get_locked_keys(), {LINE})
            self.assertEqual(Path(p.cache_path).read_bytes(), (LEGACY / 'translation_cache.json').read_bytes())
            for index in range(2):
                row = get_scene_entries(p, index)['items'][0]
                self.assertEqual((row['global_dst'], row['context_dst'], row['locked']), (text, text + str(index), True))
            self.assertEqual([card['name'] for card in load_json(p.glossary_path)], ['美咲', 'Alpha', 'Beta'])
        p = self.open_project()
        self.assertEqual(p.meta['title_zh'], '')
        [hit] = search_entries(p, OCR, 'all', 1, 50, positions=True)['items']
        self.assertEqual(hit['ocr_region'], BOX)
        self.assertEqual(p.extracted_sources().count(OCR), 1)
        p.activate_installation(self.b)
        other = self.open_project()
        self.assertEqual(self.workbench(other), self.other_install)
        self.assertNotIn(OCR, other.extracted_sources())
        self.assertEqual(review_observations(other, {})['items'][0]['text'], 'Pending B')
        other.activate_installation(self.a)
        self.assertEqual(self.workbench(self.open_project()), self.expected[PRIMARY]['workbench'])

    def crash(self):
        child = subprocess.run(
            [sys.executable, '-B', '-X', 'utf8', '-c',
             'import sys\nfrom tests.test_recovery_drill import interrupt_writer\ninterrupt_writer(sys.argv[1])',
             str(self.projects)],
            cwd=FIXTURES.parents[1], env={**os.environ, 'KOTODECK_PROJECTS_DIR': str(self.projects)},
            capture_output=True, timeout=30, encoding='utf-8',
        )
        self.assertEqual(child.returncode, 34, child.stderr)
        directory = self.projects / PRIMARY
        self.assertEqual(load_json(directory / 'meta.json')['note'], '中断')
        self.assertEqual(load_json(directory / 'glossary.json'), [{'name': 'Beta'}])
        return directory / '.migration_journal.json'

    def test_cancel_and_write_failure_after_snapshot_cache_write(self):
        for cancel in (True, False):
            p = self.open_project()
            stop = threading.Event()
            save = p.save_meta

            def interrupt(p=p, cancel=cancel, stop=stop, save=save, **updates):
                self.assertEqual(p.get_cached('New UI'), '新界面')
                if cancel:
                    stop.set()
                    return save(**updates)
                raise OSError('metadata write failed')

            with self.subTest(cancel=cancel), patch.object(p, 'save_meta', side_effect=interrupt):
                args = (ChangedReplay(), p, p.meta['game_dir'], None, stop)
                if cancel:
                    self.assertEqual(extract_snapshot(*args), {})
                    self.assertTrue(stop.is_set())
                else:
                    with self.assertRaisesRegex(ValueError, 'metadata write failed'):
                        extract_snapshot(*args)
                self.assertFalse(Path(p.dir, '.migration_journal.json').exists())
                self.assertEqual(self.snapshot(self.open_project()), self.expected[PRIMARY])
        self.check_projects()

    def test_reopen_after_process_exit_and_interrupted_recovery(self):
        journal = self.crash()
        replace = os.replace

        def interrupt(src, dst):
            if Path(dst).name == 'glossary.json':
                raise OSError('replace interrupted')
            return replace(src, dst)

        with patch.object(os, 'replace', side_effect=interrupt):
            with self.assertRaisesRegex(OSError, 'replace interrupted'):
                self.open_project()
        self.assertTrue(journal.exists())
        self.check_projects()
        self.assertFalse(journal.exists())

    def test_corruption_after_process_exit_stops_reopen_until_backup_repaired(self):
        journal = self.crash()
        backups = load_json(journal)['backups']
        for name, damage in (('glossary.json', b'[]'), ('cache.db', b'truncated'), ('runtime_sources.json', None)):
            with self.subTest(file=name):
                backup = Path(backups[str(journal.parent / name)])
                original = backup.read_bytes()
                if damage is None:
                    backup.unlink()
                else:
                    backup.write_bytes(damage)
                before = file_contents(self.projects)
                for _ in range(2):
                    with self.assertRaises(sm.MigrationVerificationError):
                        self.open_project()
                    self.assertEqual(file_contents(self.projects), before)
                backup.write_bytes(original)
        self.check_projects()
        self.assertFalse(journal.exists())

    def seed_catalog(self):
        catalog = GameCatalog(self.catalog_path)
        # Real historical observations, including Steam AppID in the recorded cover path.
        sample = next(row for row in load_json(FIXTURES / 'metadata/cover_title_samples.json') if row['id'] == 'dec23-01')
        steam = sample['url'].split('/apps/')[1].split('/')[0]
        first = catalog.upsert_work(canonical_title=sample['original'], title_zh=sample['observed']['title'],
                                    aliases=sample['observed']['aliases'], steam_app_id=steam)
        second = catalog.upsert_work(canonical_title='洗脳学園', rj_code='RJ318008', steam_app_id='3773380')
        with closing(sqlite3.connect(self.catalog_path)) as db, db:
            db.execute('ALTER TABLE catalog_games DROP COLUMN id_sources')
            db.execute('DELETE FROM schema_migrations WHERE to_version=3')
            db.execute('PRAGMA user_version=2')
        self.owners = [('steam', steam, first['id']), ('steam', '3773380', second['id']),
                       ('dlsite', 'RJ318008', second['id'])]

    def check_v2(self):
        # Use only the v2 columns. Opening GameCatalog here would immediately upgrade again.
        with closing(sqlite3.connect(self.catalog_path)) as db:
            self.assertEqual(db.execute('PRAGMA user_version').fetchone()[0], 2)
            self.assertNotIn('id_sources', [row[1] for row in db.execute('PRAGMA table_info(catalog_games)')])
            ids = db.execute('SELECT source, external_id, game_id FROM catalog_external_ids').fetchall()
            self.assertCountEqual(ids, self.owners)
            self.assertEqual(db.execute('PRAGMA integrity_check').fetchone(), ('ok',))

    def seed_global_data(self):
        self.catalog_path = paths.get_catalog_db_path(self.projects)
        self.seed_catalog()
        self.settings = paths.get_settings_path(self.projects)
        settings_store.save_settings(dict(last_project_id=MEMBER, save_backup_dir=str(self.custom),
                                          auto_check_update=False), self.settings)
        collections.save_custom_collection('归并前项目', {'project_ids': [MEMBER]}, projects_dir=self.projects)
        self.queue = paths.get_task_queue_path(self.projects)
        self.item = TaskQueueStore(self.queue).enqueue(project_id=MEMBER, action='translate', title='暂停', status='paused')
        self.memory = paths.get_tm_db_path(self.projects)
        translation_memory.sync_project_to_tm(self.open_project(), db_path=self.memory)
        self.vaults = []
        for vault, pid in ((paths.get_saves_dir(self.projects), PRIMARY), (str(self.custom), MEMBER)):
            origin = self.root / ('slots-' + pid)
            origin.mkdir()
            payload = ('slot ' + pid).encode()
            (origin / '1.save').write_bytes(payload)
            snap = saves.create_backup(self.open_project(pid), vault, save_dir=str(origin), game_version=pid[-2:])
            self.vaults.append((vault, pid, snap, payload))

    def check_global_data(self):
        config = settings_store.load_settings(self.settings)
        self.assertEqual((config['last_project_id'], config['save_backup_dir']), (MEMBER, str(self.custom)))
        self.assertFalse(config['auto_check_update'])
        cards = [self.open_project(pid).stats() for pid in (PRIMARY, MEMBER)]
        groups = collections.list_smart_collections(cards, projects_dir=self.projects)
        self.assertEqual(next(row for row in groups if not row['builtin'])['project_ids'], [MEMBER])
        self.assertEqual(TaskQueueStore(self.queue).get(self.item['id']), self.item)
        match = translation_memory.lookup_tiered_memory(self.open_project(), LINE, scopes=('project',), db_path=self.memory)
        self.assertIn('四零人工', match['distinct_translations'])
        for vault, pid, snap, payload in self.vaults:
            self.assertEqual(saves.list_backups(vault, pid), [snap])
            target = self.root / ('empty-restore-' + pid)
            saves.restore_backup(vault, snap['id'], self.open_project(pid), target_dir=str(target))
            self.assertEqual((target / '1.save').read_bytes(), payload)

    def test_cold_restore_both_vaults_catalog_upgrade_and_downgrade(self):
        self.seed_global_data()
        # All SQLite handles are closed. Recreate the same logical paths from a separate cold copy.
        for directory in (self.data, self.custom):
            offline = directory.rename(self.root / ('offline-' + directory.name))
            shutil.copytree(offline, directory)
        self.check_v2()
        def fail_upgrade(step):
            self.assertEqual(step, 'catalog_db:v3')
            raise OSError('catalog migration interrupted')

        with self.assertRaisesRegex(OSError, 'catalog migration interrupted'):
            sm.ensure_catalog_db_migrated(self.catalog_path, step_hook=fail_upgrade)
        self.check_v2()
        migration = sm.ensure_catalog_db_migrated(self.catalog_path)
        self.assertEqual((migration['from_version'], migration['version']), (2, 3))
        self.assertIn('.bak.v2_', migration['backup_path'])
        catalog = GameCatalog(self.catalog_path)
        with self.assertRaises(ValueError):
            catalog.upsert_work(canonical_title='冲突', steam_app_id='4065090', rj_code='RJ318008')
        for source, number, owner in self.owners:
            self.assertEqual(catalog.lookup_by_external_id(source, number)['id'], owner)
        catalog.upsert_work(canonical_title='升级后新增', steam_app_id='1000000')
        sm.restore_file_from_backup(self.catalog_path, migration['backup_path'])
        self.check_v2()
        self.check_global_data()
        self.check_projects()
        self.check_v2()
        work_groups.reconcile(self.projects, PRIMARY, [], action='unlink')
        self.assertEqual(work_groups.work_groups(self.projects), {})
        self.assertEqual(self.open_project(MEMBER).get_cached(LINE), '四一人工')

    def test_ntpack_restore_is_limited_to_translation_data(self):
        self.seed_global_data()
        p = self.open_project()
        pack = export_ntpack(p)['out']
        p.update_cache({LINE: '包外改动'})
        save_json(p.glossary_path, [])
        p.save_meta(note='导出后修改')
        p.activate_installation(self.b)
        before = p.meta
        other = self.workbench(p)
        import_ntpack(p, pack, mode='restore', confirm_restore=True)
        p = self.open_project()
        self.assertEqual(p.meta, before)
        self.assertEqual(p.get_cached(LINE), '四零人工')
        self.assertEqual(p.get_locked_keys(), {LINE})
        self.assertEqual(load_json(p.glossary_path), self.expected[PRIMARY]['workbench']['cards'])
        self.assertEqual(load_json(p.runtime_path), other['runtime'])
        self.assertEqual(p.extracted_sources(), other['sources'])
        self.assertEqual(self.snapshot(self.open_project(MEMBER)), self.expected[MEMBER])
        self.assertEqual(work_groups.work_groups(self.projects), {PRIMARY: [PRIMARY, MEMBER]})
        self.check_global_data()
        self.check_v2()
