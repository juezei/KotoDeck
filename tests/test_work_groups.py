"""#171 report replay. All persisted data is cloned or generated in temporary directories."""
import http.client
import json
import os
from http.server import ThreadingHTTPServer
from pathlib import Path
import shutil
import tempfile
import threading
import unittest
from unittest.mock import patch

from core import common
from core.library import project, work_groups
from core.library.installations import _make_install_id
from server import app


LEGACY = Path(__file__).parent / 'fixtures/legacy/v095_project'
LINE = '美咲が待ってるよ。'


class WorkGroupsTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.projects = self.root / 'projects'
        self.projects.mkdir()
        self.enterContext(patch.object(common, 'PROJECTS_DIR', str(self.projects)))
        self.enterContext(patch.object(project, 'PROJECTS_DIR', str(self.projects)))
        self.enterContext(patch.object(app, 'SETTINGS_PATH', str(self.root / 'settings.json')))
        server = self.enterContext(ThreadingHTTPServer(('127.0.0.1', 0), app.Handler))
        self.port = server.server_port
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)

    def request(self, endpoint, *, status=200, **body):
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=8)
        try:
            headers = {'Content-Type': 'application/json', 'X-NT-Token': app.API_TOKEN}
            conn.request('POST' if body else 'GET', '/api/' + endpoint, json.dumps(body) if body else None, headers)
            response = conn.getresponse()
            data = json.loads(response.read())
            self.assertEqual(status, response.status, data)
            return data
        finally:
            conn.close()

    def reconcile(self, action='preview', sources=(), *, status=200, token='', primary='scarlet_en'):
        return self.request('library/work-groups', status=status, primary_id=primary,
                            source_ids=list(sources), token=token, action=action)

    def legacy_card(self, pid, title, folder, **fields):
        destination = self.projects / pid
        shutil.copytree(LEGACY, destination)
        meta = common.load_json(destination / 'meta.json')
        meta.update(id=pid, name=title, game_dir=str(self.root / folder), **fields)
        common.save_json(destination / 'meta.json', meta)
        return destination

    def scarlet_cards(self):
        # ADR-006 records the directory spellings. The v0.20.31 #171 supplement
        # records the three names and the 0.4.0 card's two installations.
        en = self.legacy_card('scarlet_en', 'Scarlet Law', '【PC】Scarlet Law')
        self.legacy_card('scarlet_41', '猩红法则 v0.4.1', 'ScarletLaw-0.4.1-pc', fingerprint='renpy:name:scarletlaw')
        dirs = [self.root / name for name in ('猩红法则0.4.0', 'ScarletLaw-standard-0.4.2-pc')]
        installs = [dict(id=_make_install_id(str(path)), game_dir=str(path), engine='renpy', version=ver)
                    for path, ver in zip(dirs, ('0.4.0', '0.4.2'))]
        zh = self.legacy_card('scarlet_40', '猩红法则 v0.4.0（renpy·2版）', dirs[0],
                              fingerprint='', installations=installs, active_installation_id=installs[0]['id'],
                              text_primary_installation=installs[0]['id'])
        return en, zh, installs

    def project_files(self):
        return {p: p.read_bytes() for p in self.projects.glob('*/*') if p.is_file()}

    def renpy(self, name, title, *, fp='', app_id=''):
        path = self.root / name
        (path / 'game').mkdir(parents=True)
        options = f'define config.name = "{title}"\n'
        if fp:
            options += f'define config.save_directory = "{fp}"\n'
        (path / 'game/options.rpy').write_text(options, encoding='utf-8')
        if app_id:
            (path / 'steam_appid.txt').write_text(app_id, encoding='ascii')
        return str(path)

    def test_three_cards_reconcile_without_copying_legacy_or_sqlite_data(self):
        _, zh, installs = self.scarlet_cards()
        v41 = project.Project('scarlet_41')
        v40 = project.Project('scarlet_40')
        common.save_json(zh / f'dialogue_contexts.{installs[1]["id"]}.json',
                         {'scenes': [{'id': 'script.rpy:10', 'entries': [{'text': 'Start Game'}]}]})
        for p, text in ((v41, '四一人工'), (v40, '四零人工')):
            p.update_cache({LINE: text}, source='manual', status='locked', return_dict=False)
            p.update_context_cache([dict(src=LINE, dst=text + '语境', scene_id='script.rpy:10',
                                         speaker='misaki', prev_src='前一句', next_src='后一句')],
                                   source='manual', status='locked')
        v40.save_meta(title_zh='', title_zh_kind='manual', title_zh_confirmed=True, confirmed_store_ids={'steam': '9990001'})
        prior = self.project_files()
        candidates = self.reconcile()['candidates']
        self.assertCountEqual([row['id'] for row in candidates], ['scarlet_40', 'scarlet_41'])
        sources = ('scarlet_40', 'scarlet_41')
        preview = self.reconcile(sources=sources)
        self.assertFalse(preview['conflicts'])
        self.assertEqual(self.project_files(), prior)
        self.assertFalse((self.projects / 'scarlet_en/cache.db').exists())
        applied = self.reconcile('apply', sources, token=preview['token'])
        self.assertEqual(applied, {'linked': True, 'project_ids': ['scarlet_en', *sources]})
        self.assertEqual(self.project_files(), prior)

        listed = self.request('projects')['projects']
        self.assertEqual({p['id']: p['work_group_id'] for p in listed}, dict.fromkeys(applied['project_ids'], 'scarlet_en'))
        self.assertEqual(project.list_projects(project_ids={'scarlet_40'})[0]['work_group_id'], 'scarlet_en')
        self.assertEqual(v40.meta['title_zh'], '')
        self.assertEqual(v40.meta['confirmed_store_ids'], {'steam': '9990001'})
        for p, text in ((v41, '四一人工'), (v40, '四零人工')):
            self.assertEqual(p.get_cached(LINE), text)
            self.assertEqual(p.get_cache_meta()[LINE]['status'], 'locked')
            [ctx] = p.list_context_entries()
            self.assertEqual((ctx['dst'], ctx['status']), (text + '语境', 'locked'))
        self.assertEqual(project.Project('scarlet_en').get_cached(LINE), common.load_json(LEGACY / 'translation_cache.json')[LINE])
        v40.activate_installation(installs[1]['id'])
        self.assertEqual(v40.extracted_sources(), ('Start Game',))
        self.assertIn(LINE, v41.extracted_sources())
        self.assertEqual(self.reconcile('unlink'), {'linked': False})
        self.assertTrue(all(row['work_group_id'] == '' for row in self.request('projects')['projects']))

    def test_preview_blocks_confirmed_number_conflicts_and_stale_writes(self):
        self.scarlet_cards()
        sources = ('scarlet_40', 'scarlet_41')
        preview = self.reconcile(sources=sources)
        a = project.Project('scarlet_40')
        b = project.Project('scarlet_41')
        a.save_meta(confirmed_store_ids={'dlsite': 'RJ100001'})
        b.save_meta(external_ids={'dlsite': 'RJ100002'})
        before = self.project_files()
        result = self.reconcile('apply', sources, token=preview['token'], status=409)
        self.assertIn('RJ100001 / RJ100002', result['error'])
        self.assertEqual(self.project_files(), before)
        self.assertEqual(work_groups.work_groups(self.projects), {})
        b.save_meta(external_ids={})
        old = self.reconcile(sources=sources)
        a.save_meta(cover_source='manual', cover='')
        self.assertIn('重新核对', self.reconcile('apply', sources, token=old['token'], status=409)['error'])
        fresh = self.reconcile(sources=sources)
        self.assertTrue(self.reconcile('apply', sources, token=fresh['token'])['linked'])

    def test_duplicate_installation_and_renpy_subdir_are_flagged(self):
        self.scarlet_cards()
        a = project.Project('scarlet_en')
        b = project.Project('scarlet_41')
        for raw, text in ((a.meta['game_dir'], '安装路径同时归属'),
                          (os.path.join(a.meta['game_dir'], 'game'), 'game 子目录')):
            row = dict(id=_make_install_id(raw), game_dir=raw, engine='renpy')
            b.save_meta(game_dir=raw, installations=[row], active_installation_id=row['id'])
            preview = self.reconcile(sources=('scarlet_41',))
            self.assertIn(text, preview['conflicts'][0])
            self.reconcile('apply', ('scarlet_41',), token=preview['token'], status=409)

    def test_atomic_group_write_failure_retries_without_modifying_cards(self):
        self.scarlet_cards()
        sources = ('scarlet_40', 'scarlet_41')
        preview = self.reconcile(sources=sources)
        before = self.project_files()
        with patch.object(work_groups, 'save_json', side_effect=PermissionError('fixture failure')):
            with self.assertRaises(PermissionError):
                work_groups.reconcile(self.projects, 'scarlet_en', sources, action='apply', token=preview['token'])
        self.assertEqual(before, self.project_files())
        self.assertTrue(self.reconcile('apply', sources, token=preview['token'])['linked'])
        # A repeat with a refreshed token is an idempotent no-op.
        refreshed = self.reconcile(sources=sources)
        with patch.object(work_groups, 'save_json', side_effect=AssertionError('unexpected write')):
            self.reconcile('apply', sources, token=refreshed['token'])
        project.Project('scarlet_en').save_meta(trashed_at=1)
        self.assertTrue(all(row['work_group_id'] == '' for row in self.request('projects')['projects']))
        fresh = self.reconcile(sources=('scarlet_41',), primary='scarlet_40')
        self.assertTrue(self.reconcile('apply', ('scarlet_41',), primary='scarlet_40', token=fresh['token'])['linked'])
        self.assertEqual(set(work_groups.work_groups(self.projects)), {'scarlet_40'})

    def test_bilingual_batch_hard_match_and_title_only_review(self):
        first = self.renpy('Telegram Desktop/猩红法则0.4.0', 'Scarlet Law', fp='scarlet_campaign')
        other = self.renpy('Telegram Desktop/绯红法则v0.4.1', 'Scarlet Law', fp='scarlet_campaign')
        prereview = self.request('projects/scan', root_dir=str(self.root / 'Telegram Desktop'))
        self.assertTrue(any(row['auto_merge'] for row in prereview['games']))
        result = self.request('library/batch-open', items=[{'game_dir': first}, {'game_dir': other}])
        self.assertEqual((result['imported'], result['merged'], result['failed']), (1, 1, 0), result)
        [p] = result['projects']
        self.assertEqual((p['version_count'], p['game_dir']), (2, other))
        third = self.renpy('【PC】Scarlet Law', 'Scarlet Law')
        candidate = self.request('library/batch-open', items=[{'game_dir': third}])
        self.assertEqual((candidate['imported'], candidate['merged'], candidate['failed']), (0, 0, 0))
        self.assertEqual(candidate['pending_confirmations'][0]['matched_project_id'], p['id'])
        self.request('projects/open', game_dir=third, force_new=True)
        self.assertEqual(self.request('library/batch-open', items=[{'game_dir': third}])['skipped'], 1)

    def test_explicit_attachment_cannot_overwrite_number(self):
        first = self.renpy('ScarletLaw-0.4.1-pc', 'Scarlet Law', app_id='9990001')
        second = self.renpy('ScarletLaw-standard-0.4.2-pc', 'Scarlet Law', app_id='9990002')
        pid = self.request('projects/open', game_dir=first)['project']['id']
        p = project.Project(pid)
        p.save_meta(confirmed_store_ids={'steam': '9990001'})
        before = Path(p.meta_path).read_bytes()
        conflict = self.request('projects/open', game_dir=second, attach_to_project_id=pid, status=409)
        self.assertIn('9990001 / 9990002', conflict['error'])
        self.assertEqual(Path(p.meta_path).read_bytes(), before)
        self.assertIsNone(project.find_project_by_dir(second))

    def test_manually_cleared_number_stays_cleared_after_attachment(self):
        first = self.renpy('ScarletLaw-0.4.1-pc', 'Scarlet Law')
        second = self.renpy('ScarletLaw-standard-0.4.2-pc', 'Scarlet Law', app_id='9990002')
        pid = self.request('projects/open', game_dir=first)['project']['id']
        p = project.Project(pid)
        p.save_meta(steam_app_id='', confirmed_store_ids={'steam': ''})
        attached = self.request('projects/open', game_dir=second, attach_to_project_id=pid)['project']
        self.assertEqual(attached['steam_app_id'], '')
        self.assertEqual(p.meta['confirmed_store_ids'], {'steam': ''})

    def test_three_candidates_with_same_number_can_be_confirmed_together(self):
        self.scarlet_cards()
        for pid in ('scarlet_en', 'scarlet_40', 'scarlet_41'):
            project.Project(pid).save_meta(confirmed_store_ids={'steam': '9990001'})
        [first, second] = self.reconcile()['candidates']
        self.assertFalse(first['conflicts'] or second['conflicts'])
        one = self.reconcile(sources=(first['id'],))
        self.assertIn('编号也出现在项目', one['conflicts'][0])
        sources = (first['id'], second['id'])
        both = self.reconcile(sources=sources)
        self.assertTrue(self.reconcile('apply', sources, token=both['token'])['linked'])

    def test_missing_member_and_corrupt_registry_leave_cards_accessible(self):
        self.scarlet_cards()
        sources = ('scarlet_40', 'scarlet_41')
        self.reconcile('apply', sources, token=self.reconcile(sources=sources)['token'])
        project.Project('scarlet_40').save_meta(trashed_at=1)
        self.assertEqual([row['id'] for row in self.reconcile()['members']], ['scarlet_en', 'scarlet_41'])
        project.Project('scarlet_41').save_meta(trashed_at=1)
        [primary] = self.request('projects')['projects']
        self.assertEqual(primary['work_group_id'], 'scarlet_en')
        self.assertEqual([row['id'] for row in self.reconcile()['members']], ['scarlet_en'])
        self.assertEqual(self.reconcile('unlink'), {'linked': False})
        path_41 = self.projects / 'scarlet_41/meta.json'
        meta = common.load_json(path_41)
        meta.pop('trashed_at')
        common.save_json(path_41, meta)

        path = self.projects / '_work_groups.json'
        damaged = (b'{}', b'null', b'{bad', b'{"schema_version":2,"groups":{}}',
                   b'{"groups":{"scarlet_en":["scarlet_en","scarlet_en"]}}')
        for content in damaged:
            with self.subTest(content=content):
                path.write_bytes(content)
                with self.assertLogs('core.library.work_groups', 'WARNING'):
                    items = self.request('projects')['projects']
                self.assertEqual({row['id']: row['work_group_id'] for row in items}, {'scarlet_en': '', 'scarlet_41': ''})
                self.assertEqual(self.reconcile(status=409)['code'], 'work_group_unreadable')
                self.assertEqual(path.read_bytes(), content)
