"""Scene reader regressions, including read-only validation of the installed MV sample."""
from collections import defaultdict
from hashlib import sha256
import http.server
import json
import os
from pathlib import Path
import re
import tempfile
import threading
from time import perf_counter
import unittest
import urllib.error
import urllib.parse
import urllib.request
from unittest.mock import patch

from adapters import get_adapter
from adapters.kirikiri.kag import parse_script
from adapters.renpy.extractor import extract_renpy_game
from adapters.renpy.rpyc_reader import _DummyNode, parse_compiled
from core.cache_store import compute_context_hash
from core.common import load_json, save_json
from core.library.project_lifecycle import ProjectConflict
from core.project import Project
from server import app
from server.workbench_queries import get_scene_entries, list_project_scenes, search_entries


class ScriptReaderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))

    def project(self, key, engine, path=''):
        proj = Project(key, projects_dir=self.tmp / 'projects')
        proj.save_meta(engine=engine, game_dir=str(path))
        return proj

    def test_mz_scene_http_filters_and_installation_switch(self):
        root = self.tmp / 'mz'
        data = root / 'data'
        data.mkdir(parents=True)
        save_json(data / 'System.json', {})
        save_json(data / 'Actors.json', [None, dict(id=1, name='アルロ')])
        commands = [dict(code=101, parameters=['', 0, 0, 2, 'アルロ']),
                    dict(code=401, parameters=['「こんにちは」']),
                    dict(code=102, parameters=[['Go north', '1', 'Head back']]),
                    dict(code=102, parameters=[['3', '4']])]
        event = dict(id=3, name='Town gate', pages=[dict(list=commands)])
        save_json(data / 'Map002.json', dict(events=[None, event]))
        self.enterContext(patch('core.library.project.PROJECTS_DIR', str(self.tmp / 'projects')))
        project = Project('mz_reader')
        install = project.add_or_update_installation(str(root), engine='rpgmaker')['id']
        get_adapter('rpgmaker').extract(project, str(root))
        server = self.enterContext(http.server.ThreadingHTTPServer(('127.0.0.1', 0), app.Handler))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)

        def get(action, **query):
            params = urllib.parse.urlencode(dict(installation_id=install, **query))
            url = f'http://127.0.0.1:{server.server_port}/api/projects/{project.id}/{action}?{params}'
            request = urllib.request.Request(url, headers={'X-NT-Token': app.API_TOKEN})
            with urllib.request.urlopen(request, timeout=10) as response:
                return json.load(response)

        [scene] = get('scenes', q='Town gate', speaker_id='actor_1')['scenes']
        self.assertEqual((scene['map_id'], scene['event_id'], scene['page']), (2, 3, 0))
        [row] = get('scene-entries', actor_scenes='true', scene_search='Map002', speaker_id='actor_1',
                    kind='dialogue', status='untranslated', origin='static', size=50)['items']
        self.assertEqual((row['scene']['id'], row['speaker_id']), (scene['id'], 'actor_1'))
        page = get('scene-entries', scene_id=scene['id'], position_id=row['id'], size=50)
        self.assertEqual(page['located_index'], row['index'])
        self.assertEqual([r['display_group'] for r in page['items']], [None, 'choice:2', 'choice:2'])
        choices = get('scene-entries', scene_id=scene['id'], reading='true', kind='choice')['items']
        self.assertEqual([r['src'] for r in choices], ['Go north', '1', 'Head back', '3', '4'])
        self.assertEqual([r['display_group'] for r in choices], ['choice:2'] * 3 + ['choice:3'] * 2)
        self.assertFalse({'1', '3', '4'}.intersection(project.extracted_sources()))
        other = self.tmp / 'mz-other'
        other.mkdir()
        project.add_or_update_installation(str(other), engine='rpgmaker')
        for action in ('scenes', 'scene-entries'):
            with self.assertRaises(urllib.error.HTTPError) as error:
                get(action)
            with error.exception as response:
                self.assertEqual(response.code, 409)

    def test_ambiguous_legacy_scene_requires_a_unique_position(self):
        proj = self.project('duplicate', 'rpgmaker')
        scenes = [dict(id='ev3_p0', file=f'Map00{i}.json', entries=[dict(id='same', text='Shared'),
                                                                 dict(id=f'unique-{i}', text='Next')]) for i in (1, 2)]
        save_json(proj.contexts_path, {'scenes': scenes})
        with self.assertRaises(ProjectConflict):
            get_scene_entries(proj, 99, scene_id='ev3_p0', position_id='same')
        with self.assertRaises(ProjectConflict):
            list_project_scenes(proj, locate_scene='ev3_p0', locate_index=99)
        directory = list_project_scenes(proj, locate_scene='ev3_p0', locate_index=99, locate_position='unique-2', size=1)
        self.assertEqual((directory['page'], directory['located_index']), (2, 1))
        row = get_scene_entries(proj, 99, scene_id='ev3_p0', position_id='unique-2')
        self.assertEqual((row['scene']['index'], row['located_index']), (1, 1))

    def test_actor_page_keeps_continuation_and_limits_hydration(self):
        proj = self.project('page-extensions', 'renpy')
        entries = [dict(type='dialogue', text=f'Line {n}', line=n, speaker_id='alice', speaker='Alice')
                   for n in range(1, 51)]
        entries.append(dict(type='extend', text=' continued', line=51))
        save_json(proj.contexts_path, {'scenes': [dict(id='intro', entries=entries)]})
        actors = list_project_scenes(proj)['speakers']
        self.assertEqual([(s['id'], s['count']) for s in actors], [('alice', 51)])
        with patch.object(proj, 'get_cached_entries_page', wraps=proj.get_cached_entries_page) as loads:
            page = get_scene_entries(proj, 0, size=50, page=2, speaker_id='alice', actor_scenes=True, status='untranslated')
            loads.assert_called_once_with(['Line 50', ' continued'])
        self.assertEqual((page['pages'], page['total'], len(page['items'])), (2, 51, 2))

    def test_legacy_pages_filters_and_original_cache_keys(self):
        proj = self.project('legacy', 'rpgmaker')
        file = 'data/Map002.json'
        entries = [dict(text='Static ' + str(n), type='dialogue', speaker_id='actor_1', speaker='Hero') for n in range(49)]
        entries += [dict(text='Choice ' + str(n), id=f'{file}::ev3_p0:51#c{n}', type='choice') for n in range(3)]
        entries += [dict(text='Runtime', type='runtime', kind='dialogue', speaker_id='actor_1', origin='runtime')]
        save_json(proj.contexts_path, {'scenes': [dict(id='ev3_p0', label='Legacy display name', file=file, entries=entries)]})
        directory = list_project_scenes(proj, q='Map002')
        sc = directory['scenes'][0]
        self.assertEqual((sc['map_id'], sc['event_id'], sc['page']), (2, 3, 0))
        first = get_scene_entries(proj, 0, size=50)
        second = get_scene_entries(proj, 999, scene_id='ev3_p0', size=50, position_id=entries[50]['id'])
        self.assertEqual((len(first['items']), len(second['items']), second['page'], second['located_index']), (49, 4, 2, 50))
        self.assertEqual([r['display_group'] for r in second['items']], ['choice:51'] * 3 + [None])
        self.assertEqual([r['src'] for r in first['items'] + second['items']], [e['text'] for e in entries])
        row = first['items'][0]
        proj.update_context_cache([dict(src=row['src'], dst='已校对', context_hash=row['context_hash'], scene_id=sc['id'])],
                                  source='manual', status='locked')
        locked = get_scene_entries(proj, 0, size=10, speaker_id='actor_1', kind='dialogue', origin='static', status='locked')
        self.assertEqual([(r['src'], r['context_hash'], r['dst']) for r in locked['items']],
                         [(row['src'], row['context_hash'], '已校对')])
        runtime = get_scene_entries(proj, 0, size=10, speaker_id='actor_1', kind='dialogue', origin='runtime', status='untranslated')
        self.assertEqual([r['src'] for r in runtime['items']], ['Runtime'])
        actor_status = get_scene_entries(proj, 0, size=10, actor_scenes=True, speaker_id='actor_1', status='locked')
        self.assertEqual([r['id'] for r in actor_status['items']], [row['id']])
        self.assertEqual(actor_status['items'][0]['scene']['id'], sc['id'])

    def test_explicit_renpy_continuations_keep_independent_positions(self):
        proj = self.project('extend', 'renpy')
        entries = [dict(type='dialogue', text='First', line=4), dict(type='extend', text=' second', line=5),
                   dict(type='extend', text=' third', line=6), dict(type='extend', text='Far away', line=12)]
        save_json(proj.contexts_path, {'scenes': [dict(file='story.rpy', label='opening', entries=entries)]})
        page = get_scene_entries(proj, 0, size=3)
        self.assertEqual({r['display_group'] for r in page['items']}, {'continuation:0'})
        self.assertEqual(len({r['context_hash'] for r in page['items']}), 3)
        self.assertEqual(get_scene_entries(proj, 0, size=3, page=2)['items'][0]['display_group'], None)

    def test_legacy_snapshot_skips_non_objects_without_shifting_locations(self):
        proj = self.project('sparse-snapshot', 'renpy')
        entries = [dict(type='dialogue', text='Opening', line=4, speaker_id='alice'), None,
                   dict(type='extend', text='Detached extension', line=5), False,
                   dict(type='dialogue', text='Last', line=6, speaker='Alice', speaker_id='alice')]
        scene = dict(id='intro', context_scene_id='old-intro', file='story.rpy', entries=entries)
        save_json(proj.contexts_path, {'scenes': [None, scene]})
        save_json(proj.ui_path, {'items': [False, dict(text='Options', file='screens.rpy', type='ui_text')]})
        hash_key = compute_context_hash('Last', speaker='Alice', scene_id='old-intro', engine='renpy')
        proj.update_context_cache([dict(src='Last', dst='末句', context_hash=hash_key, scene_id='old-intro')],
                                  source='manual', status='locked')

        directory = list_project_scenes(proj, size=1, locate_index=1)
        self.assertEqual((directory['total'], directory['page']), (2, 1))
        self.assertEqual((directory['scenes'][0]['index'], directory['scenes'][0]['total']), (1, 3))
        self.assertEqual(list_project_scenes(proj, size=1, page=2)['scenes'][0]['index'], 2)
        with self.assertRaisesRegex(ValueError, '场景已变更'):
            get_scene_entries(proj, 0)
        result = get_scene_entries(proj, 0, scene_id='intro')
        self.assertEqual((result['scene']['index'], result['scene']['total'], result['total']), (1, 3, 3))
        self.assertEqual([(r['index'], r['id']) for r in result['items']], [(0, '1:0'), (2, '1:2'), (4, '1:4')])
        self.assertTrue(all((r['prev_src'], r['next_src'], r['display_group']) == ('', '', None) for r in result['items']))
        self.assertEqual((result['items'][2]['context_hash'], result['items'][2]['dst']), (hash_key, '末句'))
        for target in (dict(entry_index=4), dict(position_id='1:4')):
            located = get_scene_entries(proj, 1, size=2, **target)
            self.assertEqual((located['page'], located['located_index']), (2, 4))
        rows = search_entries(proj, '', '', 1, 10, positions=True)['items']
        self.assertEqual([(r['scene_index'], r['entry_index']) for r in rows], [(1, 0), (1, 2), (1, 4), (2, 0)])
        actor_rows = get_scene_entries(proj, 0, size=10, actor_scenes=True, speaker_id='alice')['items']
        self.assertEqual([(r['scene']['index'], r['index']) for r in actor_rows], [(1, 0), (1, 4)])

    def test_renpy_actor_filter_keeps_attached_extensions(self):
        proj = self.project('actor-extend', 'renpy')
        entries = [dict(type='dialogue', text='First', line=4, speaker='Alice', speaker_id='alice'),
                   dict(type='extend', text=' second', line=5), dict(type='extend', text=' third', line=6),
                   dict(type='extend', text='Other branch', line=7, branch='else'),
                   dict(type='dialogue', text='Bob speaks', line=8, speaker='Bob', speaker_id='bob'),
                   dict(type='extend', text=' Bob continues', line=9),
                   dict(type='dialogue', text='Alice again', line=11, speaker='Alice', speaker_id='alice'),
                   dict(type='extend', text='Other origin', line=12, origin='runtime'),
                   dict(type='extend', text='Far away', line=30)]
        save_json(proj.contexts_path, {'scenes': [dict(file='story.rpy', label='opening', entries=entries)]})
        unfiltered = get_scene_entries(proj, 0)['items']
        expected = [unfiltered[i] for i in (0, 1, 2, 6)]
        filters = dict(speaker_id='alice', kind='dialogue', origin='static')
        self.assertEqual(list_project_scenes(proj, **filters)['scenes'][0]['total'], len(expected))
        self.assertEqual(list_project_scenes(proj, role='Alice', kind='dialogue')['scenes'][0]['total'], len(expected))
        for all_scenes in (False, True):
            result = get_scene_entries(proj, 0, size=10, actor_scenes=all_scenes, **filters)
            self.assertEqual(result['total'], len(expected))
            self.assertEqual([{k: row[k] for k in ref} for row, ref in zip(result['items'], expected)], expected)
        row = expected[1]
        self.assertEqual((row['type'], row['kind'], row['speaker']), ('extend', 'narration', ''))
        proj.update_context_cache([dict(src=row['src'], dst='续句', context_hash=row['context_hash'], scene_id='opening')],
                                  source='manual', status='locked')
        for all_scenes in (False, True):
            result = get_scene_entries(proj, 0, size=10, status='locked', actor_scenes=all_scenes, **filters)
            self.assertEqual([(r['index'], r['context_hash'], r['dst']) for r in result['items']],
                             [(1, row['context_hash'], '续句')])

    def test_directory_distinguishes_file_fallback_and_explicit_labels(self):
        renpy = extract_renpy_game('', sources={'story.rpy': ['"Opening line"', 'label pre_label:', '    "Named line"']})
        tyrano = []
        get_adapter('tyrano')._parse_ks_lines(['Opening line', '*start', 'Named line'], 'story.ks', {}, {}, tyrano)
        kag, _ = parse_script('Opening line[p]\n*start\nNamed line[p]', 'story.ks')
        stmts = [
            _DummyNode(_renpy_type='renpy.ast.Say', linenumber=1, what='Opening line'),
            _DummyNode(_renpy_type='renpy.ast.Label', name='start', block=[
                _DummyNode(_renpy_type='renpy.ast.Say', linenumber=3, what='Named line'),
            ]),
        ]
        with patch('adapters.renpy.rpyc_reader._unpickle_rpyc_stmts', return_value=stmts):
            compiled = parse_compiled({'story.rpyc': b'synthetic'}, [], [])
        samples = (('renpy', renpy['contexts']['scenes'], 'pre_label', 'pre_label'),
                   ('tyrano', tyrano, 'start', 'start'), ('kirikiri', kag, 'start', 'start'),
                   ('renpy', compiled['contexts']['scenes'], 'story', 'start'))
        for i, (engine, scenes, fallback, explicit) in enumerate(samples):
            with self.subTest(engine=engine, file=scenes[0]['file']):
                proj = self.project(f'label-{i}', engine)
                save_json(proj.contexts_path, {'scenes': scenes})
                save_json(proj.ui_path, {'items': [dict(text='Options', file=scenes[0]['file'], type='ui_text')]})
                first, named, ui = list_project_scenes(proj)['scenes']
                self.assertEqual((first['label'], first['directory_label']), (fallback, None))
                self.assertEqual((named['label'], named['directory_label']), (explicit, explicit))
                self.assertEqual([first['id'], named['id']], [scene['scene_id'] for scene in scenes])
                located = list_project_scenes(proj, size=1, locate_scene=named['id'], locate_index=named['index'])
                self.assertEqual((located['page'], located['scenes'][0]['index']), (2, 1))
                self.assertIsNone(get_scene_entries(proj, 0)['scene']['directory_label'])
                self.assertTrue(ui['id'].startswith('UI:'))
                self.assertNotIn('directory_label', ui)

    def test_directory_recognizes_legacy_unlabelled_scenes(self):
        samples = (('renpy', 'story.rpy', 'pre_label', {}), ('renpy', 'story.rpyc', 'story', {}),
                   ('tyrano', 'story.ks', 'start', {}), ('kirikiri', 'story.ks', 'start', {'line': 0}),
                   ('kirikiri', 'story.ks', 'line-3', {'line': 3}))
        for i, (engine, file, label, metadata) in enumerate(samples):
            with self.subTest(engine=engine, file=file, label=label):
                proj = self.project(f'old-label-{i}', engine)
                scenes = [dict(file=file, label=label, entries=[dict(text='Opening line')], **metadata),
                          dict(file=file, label='chapter_one', entries=[dict(text='Named line')])]
                save_json(proj.contexts_path, {'scenes': scenes})
                first, named = list_project_scenes(proj)['scenes']
                self.assertIsNone(first['directory_label'])
                self.assertEqual(named['directory_label'], 'chapter_one')

    def test_real_script_labels(self):
        root = Path(os.environ.get('KOTODECK_REAL_SAMPLES', 'D:/download/KotoDeck测试'))
        if not root.is_dir():
            self.skipTest('缺少授权脚本样本目录')
        samples = (
            ('renpy', root / 'renpy-old-digital' / 'game', '.rpy'),
            ('tyrano', root / 'tyrano-sky-above' / 'The_Sky_Above_portuguese', '.ks'),
            ('kirikiri', root / 'kirikiri-true-remembrance' / 'game', '.ks'),
        )
        for engine, path, ext in samples:
            with self.subTest(engine=engine):
                if not path.is_dir():
                    self.skipTest('缺少授权脚本样本 ' + engine)
                proj = self.project(engine, engine, path)
                get_adapter(engine).extract(proj, str(path))
                source = load_json(proj.contexts_path, {})['scenes']
                self.assertTrue(source)
                result = list_project_scenes(proj, locate_scene=source[0]['scene_id'])
                first = result['scenes'][0]
                self.assertTrue(first['file'].lower().endswith(ext))
                self.assertEqual(first['label'], source[0]['label'])
                self.assertNotIn('event_id', first)

    def test_real_cultivator_map_choices_long_page_and_actor_jump(self):
        configured = os.environ.get('KOTODECK_CULTIVATOR_DIR')
        game = Path(configured) if configured else next(Path('D:/Mygame/playing').glob('カルティベーター*/*'), None)
        if game is None or not (game / 'www/data/Map002.json').is_file():
            self.skipTest('缺少授权的カルティベーター安装')
        map_dir = game / 'www/data'
        hashes = {name: sha256((map_dir / name).read_bytes()).digest() for name in ('Map002.json', 'Map727.json', 'Map805.json')}
        proj = self.project('cultivator', 'rpgmaker', game)
        report = get_adapter('rpgmaker').extract(proj, str(game))
        # v0.20.40 excludes 945 editor map names and a condition, and reads 116 item descriptions.
        sources = set(proj.extracted_sources())
        self.assertEqual(len(sources), 49821)
        self.assertNotIn('if(false)', sources)
        items = json.loads((map_dir / 'Items.json').read_bytes())
        descriptions = {text for item in items if item
                        for text in re.findall(r'<SG説明:([^>]+)>', item.get('note', '')) if text.strip()}
        self.assertEqual(len(descriptions), 116)
        self.assertFalse(descriptions - sources)
        self.assertEqual(report['coverage_summary']['by_speaker']['actor_1'], 12278)

        cold = perf_counter()
        scene = next(s for s in list_project_scenes(proj, q='Map002.json')['scenes'] if 'event_id' in s)
        cold = perf_counter() - cold
        self.assertEqual((scene['map_id'], scene['event_id'], scene['page'], scene['total']), (2, 1, 0, 18))
        actor_start = perf_counter()
        # The installed sample can supply a dictionary. The frozen script alone has no translations.
        filters = dict(size=50, actor_scenes=True, speaker_id='actor_1', scene_search='Map002.json',
                       kind='dialogue', origin='static')
        actors = get_scene_entries(proj, 0, **filters)
        actor_time = perf_counter() - actor_start
        self.assertEqual(actors['total'], 7)
        self.assertEqual({r['speaker_id'] for r in actors['items']}, {'actor_1'})
        for status in ('translated', 'untranslated'):
            expected = [r['id'] for r in actors['items'] if bool(r['dst']) == (status == 'translated')]
            filtered = get_scene_entries(proj, 0, **filters, status=status)
            self.assertEqual([r['id'] for r in filtered['items']], expected)
        row = actors['items'][-1]
        start = perf_counter()
        target = get_scene_entries(proj, scene['index'], size=50, scene_id=row['scene']['id'], position_id=row['id'])
        jump_time = perf_counter() - start
        self.assertEqual(target['located_index'], row['index'])
        self.assertEqual(target['items'][row['index']]['context_hash'], row['context_hash'])

        longest = next(s for s in list_project_scenes(proj, q='Map727.json::ev73_p0')['scenes'] if 'event_id' in s)
        with patch.object(proj, 'get_cached_entries_page', wraps=proj.get_cached_entries_page) as reads:
            first = get_scene_entries(proj, longest['index'], size=50)
            self.assertEqual(len(reads.call_args.args[0]), 50)
        last = get_scene_entries(proj, longest['index'], size=50, page=first['pages'])
        self.assertGreater(first['total'], 200)
        self.assertLessEqual(max(len(first['items']), len(last['items'])), 50)
        self.assertEqual(last['items'][-1]['index'], first['total'] - 1)

        choice = next(s for s in list_project_scenes(proj, q='Map805.json::ev9_p0')['scenes'] if 'event_id' in s)
        choice_rows = get_scene_entries(proj, choice['index'], size=50, kind='choice')['items']
        actual = defaultdict(list)
        for r in choice_rows:
            actual[r['display_group']].append(r['src'])
        map_data = json.loads((map_dir / 'Map805.json').read_bytes())
        commands = map_data['events'][9]['pages'][0]['list']
        expected = {f'choice:{i}': cmd['parameters'][0] for i, cmd in enumerate(commands) if cmd['code'] == 102}
        self.assertTrue(expected)
        self.assertEqual(actual, expected)
        self.assertEqual({name: sha256((map_dir / name).read_bytes()).digest() for name in hashes}, hashes)
        print(f'\nCultivator Map002 directory {cold * 1000:.0f} ms, actor filter {actor_time * 1000:.0f} ms, '
              f'jump {jump_time * 1000:.0f} ms. Map727 {first["total"]} positions / {first["pages"]} pages, '
              f'Map805 {len(actual)} choice group(s) / {len(choice_rows)} positions.')
