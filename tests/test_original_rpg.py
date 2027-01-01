"""Offline RPG Maker regression checks against optional isolated original snapshots."""
import json
import re
import sys
import unittest
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

from adapters import detect_adapter
from adapters.rpgmaker.adapter import RPGMakerAdapter
from adapters.rpgmaker_rgss.adapter import _extract_event_list
from adapters.rpgmaker_rgss.dialogue import discard_mojibake
from adapters.rpgmaker_rgss.marshal_reader import RubyObject
from core.common import iter_source_texts, load_json, validate
from core.project import Project
from core.translation.translation_worker import TranslationWorker
from core.translation.translation_jobs import build_jobs
from tests.original_samples import original_sample
from tests.test_adapter_rpgmaker_rgss import _m_arr, _m_dump, _m_long, _m_obj, _m_str

TOOLS = Path(__file__).resolve().parents[1] / '测试/官中对照试验/official_comparison'


def original(name, game):
    with patch.object(sys, 'path', [str(TOOLS), *sys.path]):
        from gold_original_rpg import read
        from reference import normalize_rows

        rows, paths = read({'id': name}, game)
        return normalize_rows(rows), [path.relative_to(game).as_posix() for path in paths]


def command(code, *params):
    return RubyObject('RPG::EventCommand', {'@code': code, '@parameters': list(params)})


class OriginalRPG(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))

    def extract(self, game, engine):
        adapter = detect_adapter(str(game))
        self.assertEqual(adapter.name, engine)
        project = Project('original', projects_dir=self.folder / 'projects')
        project.save_meta(engine=engine, game_dir=str(game))
        result = adapter.extract(project, str(game))
        contexts = load_json(project.contexts_path)
        ui = load_json(project.ui_path)
        return result, list(iter_source_texts(contexts, ui))

    def test_original_mz_data_and_missing_evidence(self):
        game = self.folder
        with self.assertRaisesRegex(ValueError, 'no MZ data'):
            original('nothing', game)
        (game / 'data').mkdir()
        commands = [{'code': 101, 'parameters': ['', 0, 0, 0, 'Guide']},
                    {'code': 401, 'parameters': ['Hello']}, {'code': 401, 'parameters': ['again']},
                    {'code': 102, 'parameters': [['Enter', 'Wait']]}]
        data = {'events': [None, {'pages': [{'list': commands}]}]}
        (game / 'data/Map001.json').write_text(json.dumps(data), encoding='utf-8')
        rows, evidence = original('nothing', game)
        self.assertEqual(evidence, ['data/Map001.json'])
        self.assertEqual({r['src'] for r in rows}, {'Hello\nagain', 'Enter', 'Wait'})
        self.assertTrue(all(r['dst'] == '' for r in rows))

    def test_mz_plugin_parameters_require_correct_plugin_and_switches(self):
        game = self.folder
        (game / 'index.html').write_text('<html></html>', encoding='utf-8')
        (game / 'js/plugins').mkdir(parents=True)
        registry = game / 'js/plugins.js'
        params = {'textGainItem': 'Received %1!', 'textLoseItem': 'Removed %1', 'wordMoney': 'gold',
                  'Display Loss': 'false', 'Display Money': 'false', 'Item SE filename': 'sound.ogg'}
        plugins = [{'name': 'TinyGetInfoWndMZ', 'status': True, 'parameters': params},
                   {'name': 'TinyGetInfoWndMZ', 'status': False, 'parameters': {'textGainItem': 'Disabled'}},
                   {'name': 'Unrelated', 'status': True, 'parameters': {'wordMoney': 'ignore'}}]
        body = 'var $plugins = ' + json.dumps(plugins) + ';'
        registry.write_text(body, encoding='utf-8')
        self.assertFalse(RPGMakerAdapter().detect(str(game)))
        (game / 'js/rmmz_core.js').touch()
        result, pairs = self.extract(game, 'rpgmaker')
        self.assertEqual(result['plugin_params'], 1)
        self.assertEqual([src for src, _ in pairs], ['Received %1!'])
        self.assertTrue(validate(pairs[0][0], '获得物品', engine='rpgmaker'))
        self.assertIsNone(validate(pairs[0][0], '获得%1', engine='rpgmaker'))

    def test_comment_choices_preserve_neighbors_branches_and_controls(self):
        commands = [command(101, 'Before'), command(108, 'note:skip|this'),
                    command(108, r'選択肢[3](*)：Use \V[1]|img/face.png|Wait'.encode()),
                    command(408, '選択肢[12]:Go|Go'), command(108, '選択肢[3]：Incomplete'),
                    command(108, '選択肢[x]：One|Two'), command(408, '起動条件<all>'),
                    command(101, 'After'), command(102, ['Keep', 'Discard']), command(402, 0, 'Keep')]
        entries = []
        _extract_event_list(commands, 'event', entries)
        discard_mojibake([{'entries': entries}], [])
        self.assertEqual([(e['node'], e['branch'], e['text']) for e in entries if e['type'] == 'choice'],
                         [(2, 0, r'Use \V[1]'), (2, 2, 'Wait'), (3, 0, 'Go'), (3, 1, 'Go'),
                          (8, 0, 'Keep'), (8, 1, 'Discard')])
        self.assertEqual(entries[0]['context_next_src'], 'After')
        self.assertEqual(entries[5]['context_prev_src'], 'Before')
        self.assertEqual(entries[5]['position_ordinal'], 2)
        self.assertEqual(len({e['id'] for e in entries}), len(entries))

    def test_recovered_options_keep_locked_translation_context_in_worker(self):
        commands = [command(101, 'Before'), command(108, '選択肢[1]:Go|Wait'), command(101, 'After')]
        entries = []
        _extract_event_list(commands, 'event', entries)
        discard_mojibake([{'entries': entries}], [])
        entries[0]['role'] = '未知人物'
        project = Mock()
        project.resolve_cached.return_value = {'tier': 'context_locked', 'dst': '保留人工译文'}
        worker = SimpleNamespace(cfg={'translation_scope': 'full'}, _slot=lambda: True,
                                 is_done=lambda text: False, proj=project, engine='rpgmaker_rgss',
                                 source_lang='auto', _translate_items=Mock())
        job = {'kind': 'scene', 'label': 'event', 'batches': [
            {'seg': entries, 'start': 0, 'end': 1, 'pending': {0}, 'branch': ''}]}
        self.assertTrue(TranslationWorker.run(worker, job))
        project.resolve_cached.assert_called_once_with(
            'Before', speaker='未知人物', scene_id='event', prev_src='', next_src='After',
            engine='rpgmaker_rgss', source_lang='auto')
        worker._translate_items.assert_not_called()

    def test_original_message_blanks_and_legacy_keys_are_both_stable(self):
        commands = [command(101), command(401, ''), command(401, 'Before'),
                    command(401, ''), command(401, 'After'), command(401, '')]
        literal, legacy = '\nBefore\n\nAfter\n', 'Before\nAfter'
        for previous, expected in ((set(), literal), ({'Unrelated'}, literal),
                                   ({literal}, literal), ({legacy}, legacy)):
            with self.subTest(previous=previous):
                entries = []
                _extract_event_list(commands, 'event', entries, previous_keys=previous)
                self.assertEqual([item['text'] for item in entries], [expected])
                self.assertEqual(entries[0].get('dialogue_text', expected), literal)
                self.assertEqual(entries[0]['node'], 0)

    def test_real_context_lock_survives_recovery_and_existing_branch_boundaries(self):
        commands = [command(101, 'Alpha'), command(101, 'Before'), command(102, ['Yes', 'No']),
                    command(101, 'After'), command(101, 'Omega'), command(108, '選択肢[1]:Go|Wait')]
        entries = []
        _extract_event_list(commands, 'event', entries)
        discard_mojibake([{'entries': entries}], [])
        for item in entries:
            item['role'] = '选项' if item['type'] == 'choice' else '未知人物'
        project = Project('locked', projects_dir=self.folder / 'projects')
        project.save_meta(engine='rpgmaker_rgss')
        project.update_context_cache([dict(src='Before', dst='人工锁定', speaker='未知人物',
                                          scene_id='event', prev_src='Alpha', next_src='',
                                          engine='rpgmaker_rgss', source_lang='auto')],
                                     source='manual', status='locked')
        cfg = {'translation_scope': 'full', 'scope_sources': ['Before'], 'short_freq': 0}
        jobs = build_jobs({'scenes': [{'scene_id': 'event', 'entries': entries}]}, {}, {}, cfg)
        self.assertEqual(len(jobs), 1)
        worker = SimpleNamespace(cfg=cfg, _slot=lambda: True, is_done=lambda text: False,
                                 proj=project, engine='rpgmaker_rgss', source_lang='auto',
                                 _translate_items=Mock())
        self.assertTrue(TranslationWorker.run(worker, jobs[0]))
        worker._translate_items.assert_not_called()
        self.assertEqual(entries[1]['context_next_src'], 'Yes')
        self.assertEqual(entries[1]['translation_next_src'], '')

    def test_ascii_reactions_recover_without_moving_legacy_neighbors(self):
        commands = [command(101, 'Before'), command(101, '...'), command(101, '1.25'),
                    command(101, '???\n"... ..."'), command(101, 'After')]
        entries = []
        _extract_event_list(commands, 'event', entries, previous_keys=set())
        discard_mojibake([{'entries': entries}], [])
        self.assertEqual([item['text'] for item in entries], ['Before', '...', '???\n"... ..."', 'After'])
        self.assertEqual(entries[-1]['position_ordinal'], 2)
        self.assertEqual(entries[0]['context_next_src'], 'After')
        self.assertEqual(entries[-1]['context_prev_src'], 'Before')

    def test_original_blank_keys_are_limited_to_independently_audited_vx_format(self):
        def cmd(code, *args):
            return _m_obj('RPG::EventCommand', {'@code': b'i' + _m_long(code),
                                                '@parameters': _m_arr([_m_str(s) for s in args])})
        event = _m_obj('RPG::CommonEvent', {'@id': b'i' + _m_long(1),
                      '@list': _m_arr([cmd(101), cmd(401, ''), cmd(401, 'Before'), cmd(401, '')])})
        for ext in ('.rvdata', '.rvdata2', '.rxdata'):
            with self.subTest(ext=ext):
                game = self.folder / ext[1:]
                data = game / 'Data'
                data.mkdir(parents=True)
                (data / ('System' + ext)).write_bytes(_m_dump(_m_obj('RPG::System', {})))
                (data / ('CommonEvents' + ext)).write_bytes(_m_dump(_m_arr([event])))
                project = Project(ext[1:], projects_dir=self.folder / 'projects')
                project.save_meta(engine='rpgmaker_rgss', game_dir=str(game))
                detect_adapter(str(game)).extract(project, str(game))
                expected = '\nBefore\n' if ext == '.rvdata' else 'Before'
                self.assertEqual(project.extracted_sources(), (expected,))

    def test_unknown_and_truncated_vx_archive_rejected(self):
        archive = self.folder / 'Game.rgss2a'
        for data in (b'not a VX archive', b'RGSSAD\0\1\x01'):
            archive.write_bytes(data)
            with self.assertRaises(ValueError):
                original('witchhouse', self.folder)

    def test_nothing_snapshot(self):
        game = original_sample('nothing')
        rows, evidence = original('nothing', game)
        self.assertCountEqual(evidence, ['js/plugins.js', 'js/plugins/TinyGetInfoWndMZ.js',
                                         'js/plugins/VisuMZ_0_CoreEngine.js'])
        self.assertEqual(Counter(r['reference_group'] for r in rows),
                         {'TinyGetInfoWndMZ': 3, 'VisuMZ_0_CoreEngine': 35})
        self.assertTrue(all(not r['dst'] for r in rows))
        result, pairs = self.extract(game, 'rpgmaker')
        self.assertEqual(result['scenes'], 0)
        self.assertEqual({s for s, e in pairs if e['type'] == 'plugin_param'}, {r['src'] for r in rows})

    def test_witchhouse_snapshot(self):
        game = original_sample('witchhouse')
        rows, evidence = original('witchhouse', game)
        self.assertEqual(evidence, ['Game.rgss2a'])
        self.assertEqual(Counter(r['reference_group'] for r in rows),
                         {'events': 1320, 'comment_choice': 579, 'choice': 6, 'database': 119})
        self.assertTrue(all(not r['dst'] for r in rows))
        expected = {r['src'] for r in rows}
        self.assertEqual(len(expected), 1103)
        result, pairs = self.extract(game, 'rpgmaker_rgss')
        self.assertEqual(result['failed_count'], 0)
        self.assertTrue(result['from_archive'])
        self.assertEqual(len({item['position_id'] for _, item in pairs}), len(pairs))
        found = {s for s, _ in pairs}
        self.assertGreaterEqual(len(found & expected), 961)
        choices = {r['position']: r['src'] for r in rows if r['kind'] == 'choice'}
        for src, entry in pairs:
            if entry['type'] != 'choice':
                continue
            scene = entry['scene_id'].split('::')[-1]
            if match := re.fullmatch(r'ev(\d+)_p(\d+)', scene):
                group = f'@events/{match[1]}/@pages/{match[2]}'
            else:
                self.assertRegex(scene, r'^ce\d+$')
                group = scene[2:]
            address = f"Data/{entry['file']}#/{group}/@list/{entry['node']}/choice/{entry['branch']}"
            self.assertEqual(choices.pop(address), src)
        self.assertFalse(choices)
        displayed = Counter((e['file'], e.get('dialogue_text') or s) for s, e in pairs)
        remaining = Counter((Path(r['file']).name, r['src']) for r in rows) - displayed
        self.assertLessEqual(remaining.total(), 12)
        for _, text in remaining:
            self.assertFalse(any(c.isalnum() for c in text))
        for src, entry in pairs:
            if entry.get('dialogue_text'):
                self.assertEqual(src, '\n'.join(filter(None, entry['dialogue_text'].split('\n'))))
