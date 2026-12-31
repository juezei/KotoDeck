"""Offline replays of direction 3 with temporary projects and read-only sample files."""
import json
import os
from itertools import product
from pathlib import Path
from string import ascii_uppercase
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from adapters import get_adapter
from adapters.renpy.rpyc_reader import _DummyNode
from adapters.wolf.binary_reader import extract_wolf_dat_strings
from core.cache_store import compute_context_hash
from core.common import load_json
from core.project import Project
from core.translation.budget import estimate_project_translation
from core.translation.translation_jobs import build_jobs
from server.workbench_queries import get_scene_entries, list_project_scenes, search_entries
from tests.test_adapter_rpgmaker_rgss import _m_arr, _m_dump, _m_long, _m_obj, _m_str
from tests.test_adapter_wolf_language import _lp_string
from tests.test_rpyc_reader import _build_rpc2_bytes, _write_rpa3


class TextPositions(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.game = root / 'sample'
        self.project = Project('reader', projects_dir=root / 'projects')

    def write(self, name, content):
        path = self.game / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode() if isinstance(content, str) else content)

    def extract(self, engine):
        self.project.save_meta(engine=engine, game_dir=str(self.game))
        before = {p: p.read_bytes() for p in self.game.rglob('*') if p.is_file()}
        result = get_adapter(engine).extract(self.project, str(self.game))
        self.assertEqual(before, {p: p.read_bytes() for p in self.game.rglob('*') if p.is_file()})
        return result

    def billable(self):
        jobs = build_jobs(load_json(self.project.contexts_path), load_json(self.project.ui_path),
                          self.project.load_cache(), {})
        pending = sum(job['size'] for job in jobs)
        self.assertEqual(estimate_project_translation(self.project, {})['missing_lines'], pending)
        return pending

    def rows(self, index=0, **options):
        return get_scene_entries(self.project, index, reading=True, **options)['items']

    def test_source_menu_with_branches_and_numeric_only_scene(self):
        # 2026-12-31 方向 3 的 12 / Go，旁白取自 test_text_window_audit 的 Charlie 摘句。
        line = 'Charlie always said no, and always ended up saying yes.'
        self.write('game/script.rpy', f'''label start:
    menu:
        "12" if unlocked:
            "{line}"
        "Go":
            "{line}"
    menu:
        "０１":
            pass
label digits:
    menu:
        "42":
            pass
''')
        self.extract('renpy')
        rows = self.rows()
        self.assertEqual([r['src'] for r in rows], ['12', line, 'Go', line, '０１'])
        self.assertEqual([r['position'] for r in rows], [3, 4, 5, 6, 8])
        self.assertNotEqual(rows[1]['branch'], rows[3]['branch'])
        self.assertEqual([r['display_group'] for r in self.rows(kind='choice')], ['choice:2', 'choice:2', 'choice:7'])
        self.assertEqual([s['total'] for s in list_project_scenes(self.project, kind='choice')['scenes']], [3, 1])
        [literal] = self.rows(1, q='42')
        self.assertEqual(literal['src'], '42')
        self.assertTrue(literal['literal'])
        self.assertNotIn('context_hash', literal)
        self.assertEqual(get_scene_entries(self.project, 1)['items'], [])
        self.assertEqual(self.rows(1, status='untranslated'), [])
        self.assertEqual(self.project.extracted_sources(), (line, 'Go'))
        self.assertEqual(self.billable(), 2)

    def test_parameterized_menu_preserves_existing_dialogue_overrides(self):
        # Butterfly Soup, 1_diya.rpy:2646. The old reader skipped both captions.
        self.write('game/1_diya.rpy', 'label ay:\n    "Before"\n    menu(nvl=True):\n'
                   '        ">Yeah":\n            "Yeah, why"\n        ">No":\n            "No, why"\n')
        sid = '1_diya.rpy::ay'
        old = ['', 'Before', 'Yeah, why', 'No, why', '']
        for i in range(1, 4):
            key = compute_context_hash(old[i], speaker='旁白', scene_id=sid, engine='renpy',
                                       prev_src=old[i - 1], next_src=old[i + 1])
            self.project.update_context_cache([dict(src=old[i], dst=f'译{i}', context_hash=key, scene_id=sid)],
                                              source='manual', status='locked')
        self.extract('renpy')
        rows = self.rows()
        self.assertEqual([r['src'] for r in rows], ['Before', '>Yeah', 'Yeah, why', '>No', 'No, why'])
        self.assertEqual([r['dst'] for r in rows], ['译1', '', '译2', '', '译3'])
        self.assertEqual([r['id'].split(':')[-1] for r in rows if r['locked']], ['1', '2', '3'])
        self.assertEqual(rows[2]['prev_src'], '>Yeah')
        self.assertEqual(self.billable(), 5)

    def test_compiled_menu_and_ui_in_rpc2(self):
        menu = _DummyNode(_renpy_type='renpy.ast.Menu', linenumber=15,
                          items=[('12', 'True', []), ('Go', 'True', []), ('12', 'True', [])])
        ui = _DummyNode(_renpy_type='renpy.ast.SLDisplayable', linenumber=20,
                        positional=['"images/back.png"', '"Save Progress"'])
        game = self.game / 'game'
        game.mkdir(parents=True)
        _write_rpa3(game / 'archive.rpa', {'only.rpyc': _build_rpc2_bytes(({}, [menu, ui]))})
        self.extract('renpy')
        rows = self.rows(kind='choice')
        self.assertEqual([r['src'] for r in rows], ['12', 'Go', '12'])
        self.assertEqual(len({r['id'] for r in rows}), 3)
        self.assertEqual([r['display_group'] for r in rows], ['choice:15'] * 3)
        self.assertEqual(self.project.extracted_sources(), ('Go', 'Save Progress'))
        self.assertEqual(self.billable(), 2)

    def test_tyrano_cross_file_speaker_macro_and_inline_variable(self):
        self.write('data/scenario/macro.ks', '[macro name="花"][emb exp="f.name"][endmacro]')
        self.write('data/scenario/opening.ks', '''*opening
[花]「今日もいい天気」[p]
[playse storage="rain.ogg"]待って、[花]さん！[p]
[ptext text="開始"]
''')
        self.extract('tyrano')
        entries = [e for scene in load_json(self.project.contexts_path)['scenes'] for e in scene['entries']]
        self.assertEqual([r['text'] for r in entries], ['「今日もいい天気」', '待って、[花]さん！', '開始'])
        self.assertEqual(entries[0]['speaker'], '花')
        self.assertEqual(entries[0]['raw_text'], '[花]「今日もいい天気」')
        self.assertEqual(entries[-1]['kind'], 'ui')

    def test_tyrano_choice_order_and_labels(self):
        # HOME #165 的凪署名与报告省略号，脚本容器为本地回放。
        self.write('data/scenario/start.ks', '''*start
[凪]「そういえば…」[p]
[glink text="12"][button text="Go"][glink text="12"]
@glink text="０１"
@button text=Back
[s]
[link target=*next]7[endlink][link target=*last]Go[endlink]
*next
[glink text="9"]
''')
        self.extract('tyrano')
        rows = self.rows()
        self.assertEqual([r['src'] for r in rows], ['[凪]「そういえば…」', '12', 'Go', '12', '０１', 'Back', '7', 'Go'])
        self.assertEqual(rows[0]['speaker'], '凪')
        self.assertEqual([r['position'] for r in rows], [2, 3, 3, 3, 4, 5, 7, 7])
        self.assertEqual([r['display_group'] for r in rows[1:]], ['choice:3'] * 5 + ['choice:7'] * 2)
        self.assertEqual(len({r['id'] for r in rows}), len(rows))
        self.assertEqual([r['src'] for r in self.rows(1)], ['9'])
        self.assertEqual([r['src'] for r in self.rows(kind='choice', status='untranslated')], ['Go', 'Back', 'Go'])
        self.assertEqual(self.billable(), 3)

    def test_compiled_duplicate_captions_do_not_join_continuations(self):
        first = _DummyNode(_renpy_type='renpy.ast.Say', linenumber=8, who='"Alice"', what='Hello')
        second = _DummyNode(_renpy_type='renpy.ast.Say', linenumber=9, who='extend', what=' detached')
        menu = _DummyNode(_renpy_type='renpy.ast.Menu', linenumber=7,
                          items=[('12', 'flag', [first]), ('12', 'True', [second])])
        self.write('game/script.rpyc', _build_rpc2_bytes(({}, [menu])))
        self.extract('renpy')
        rows = self.rows()
        self.assertEqual([r['src'] for r in rows], ['12', 'Hello', '12', ' detached'])
        self.assertEqual([r['display_group'] for r in rows], ['choice:7', None, 'choice:7', None])
        self.assertNotEqual(rows[1]['branch'], rows[3]['branch'])

    def test_continued_speech_stops_at_the_next_statement(self):
        self.write('game/script.rpy', '''define a = Character("A")
label start:
    a "First
    - second"
    a "broken
    a "Next"
''')
        self.extract('renpy')
        self.assertEqual([(row['position'], row['src']) for row in self.rows()],
                         [(3, 'First\n    - second'), (6, 'Next')])

    def test_only_numbers_leave_budget_empty(self):
        self.write('game/chapter.rpyc', _build_rpc2_bytes(({}, [
            _DummyNode(_renpy_type='renpy.ast.Menu', linenumber=9, items=[('12', 'True', [])]),
        ])))
        self.extract('renpy')
        self.assertEqual([row['src'] for row in self.rows()], ['12'])
        self.assertEqual(self.billable(), 0)
        self.assertEqual(self.project.extracted_sources(), ())
        self.assertEqual(search_entries(self.project, '', '', 1, 10, positions=True)['total'], 0)

    def test_language_table_and_ui_paths(self):
        self.write('tyrano/lang.js', r'''{"back":"images/back.png", "save":"Save / Load",
            "se":"sound\\open.OGG?v=1", "url":"https://example.invalid/back.png",
            "hint":"Open images/back.png to continue", "font":"ui.ttf"}''')
        self.write('data/scenario/start.ks', '[glink text="images/back.png"]\n[glink text="Go"]')
        self.extract('tyrano')
        self.assertEqual(self.project.extracted_sources(), ('Go', 'Save / Load', 'Open images/back.png to continue'))
        self.assertEqual(self.billable(), 3)

    def test_filtered_ui_preserves_old_context_across_page_boundary(self):
        # Sky Above's last word was followed by an image in the old UI snapshot.
        words = {f'key{i}': f'Word {i}' for i in range(98)}
        words.update(reload='reload', file_menu_button_save='menu_button_save.gif', go_title='Back to Title Screen?')
        self.write('tyrano/lang.js', json.dumps(words))
        for start, text, prev, following in [(0, 'reload', 'Word 97', 'menu_button_save.gif'),
                                             (100, 'Back to Title Screen?', '', '')]:
            sid = f'UI:tyrano/lang.js::{start}'
            key = compute_context_hash(text, speaker='界面', scene_id=sid, engine='tyrano',
                                       prev_src=prev, next_src=following)
            self.project.update_context_cache([dict(src=text, dst=f'译{start}', context_hash=key, scene_id=sid)],
                                              source='manual', status='locked')
        self.extract('tyrano')
        rows = self.rows(status='locked')
        self.assertEqual([r['dst'] for r in rows], ['译0', '译100'])
        self.assertEqual(rows[0]['next_src'], 'Back to Title Screen?')
        self.assertTrue(rows[1]['id'].endswith(':go_title:101:101'))
        self.assertNotIn('menu_button_save.gif', Path(self.project.ui_path).read_text(encoding='utf-8'))
        self.assertEqual(self.billable(), 100)

    def test_rgss_blank_lines_and_locked_legacy_keys(self):
        def cmd(code, *params):
            return _m_obj('RPG::EventCommand', {'@code': b'i' + _m_long(code),
                                               '@parameters': _m_arr([_m_str(s) for s in params])})

        first = r'Hello \N[1]'
        legacy = first + '\nGoodbye'
        commands = [cmd(101, first), cmd(401, ''), cmd(401, 'Goodbye'), cmd(401, ''),
                    cmd(105), cmd(405, ''), cmd(405, 'Scroll'), cmd(405, ''), cmd(101, ''), cmd(401, '')]
        common = _m_obj('RPG::CommonEvent', {'@id': b'i' + _m_long(1), '@list': _m_arr(commands)})
        self.write('Data/System.rxdata', _m_dump(_m_obj('RPG::System', {})))
        self.write('Data/CommonEvents.rxdata', _m_dump(_m_arr([common])))
        self.project.update_cache({legacy: r'你好 \N[1]'}, source='manual', status='locked')
        sid = 'CommonEvents.rxdata::ce1'
        key = compute_context_hash('Scroll', speaker='旁白', scene_id=sid, prev_src=legacy, engine='rpgmaker_rgss')
        self.project.update_context_cache([dict(src='Scroll', dst='滚动', context_hash=key, scene_id=sid)],
                                          source='manual', status='locked')
        self.extract('rpgmaker_rgss')
        rows = self.rows()
        self.assertEqual([r['dialogue_text'] for r in rows], [first + '\n\nGoodbye\n', '\nScroll\n'])
        self.assertEqual([r['position'] for r in rows], [0, 4])
        self.assertEqual(self.project.extracted_sources(), (legacy, 'Scroll'))
        self.assertEqual([r['dst'] for r in rows], [r'你好 \N[1]', '滚动'])
        self.assertTrue(all(r['locked'] for r in rows))
        self.assertEqual(self.billable(), 1)

    def test_witch_house_reads_original_paragraphs_with_legacy_keys(self):
        from scripts.text_audit_sources import targets

        root = os.environ.get('KOTODECK_REAL_SAMPLES')
        if not root:
            self.skipTest('set KOTODECK_REAL_SAMPLES to the isolated test copies')
        self.game = Path(root) / 'rpgvx-witchhouse'
        if not (self.game / 'Game.rgss2a').is_file():
            self.skipTest('missing authorized Witch House copy')
        expected = {(p.file, p.address): p.text for p in targets('witch', self.game) if p.kind == 'dialogue'}
        self.assertEqual(len(expected), 1308)
        self.extract('rpgmaker_rgss')
        actual = {}
        for scene in list_project_scenes(self.project, size=2000, kind='dialogue')['scenes']:
            for row in self.rows(scene['index'], kind='dialogue'):
                actual[(row['file'], f"{scene['id']}:{row['position']}")] = row
        self.assertEqual({key: r['dialogue_text'] or r['src'] for key, r in actual.items()}, expected)
        with_blanks = [k for k, row in actual.items() if row['dialogue_text'] is not None]
        self.assertEqual(len(with_blanks), 173)
        for key in with_blanks:
            self.assertEqual(actual[key]['src'], '\n'.join(filter(None, expected[key].split('\n'))))

    def test_wolf_repeats_keep_legacy_context_and_independent_overrides(self):
        file = 'Data/BasicData/DataBase.dat'
        self.write(file, _lp_string('Go') * 5 + _lp_string('images/戻る.png?v=2') + _lp_string('Back'))
        sid = f'UI:{file}::0'
        key = compute_context_hash('Go', speaker='界面', scene_id=sid, next_src='Back', engine='wolf')
        self.project.update_context_cache([dict(src='Go', dst='前进', context_hash=key, scene_id=sid)],
                                          source='manual', status='locked')
        self.extract('wolf')
        rows = self.rows()
        self.assertEqual([r['dst'] for r in rows], ['前进', '', '', '', '', ''])
        self.assertEqual(len({r['context_hash'] for r in rows}), 6)
        self.assertEqual(rows[-1]['position'], f'{file}:2')
        override = dict(src='Go', dst='出发', context_hash=rows[3]['context_hash'], scene_id=sid)
        self.project.update_context_cache([override], source='manual', status='locked')
        self.extract('wolf')
        self.assertEqual([r['dst'] for r in self.rows()], ['前进', '', '', '出发', '', ''])
        self.assertEqual(self.billable(), 2)

    def test_wolf_full_database_window_with_surrogate_values(self):
        # 451 个坐标取自 W3 独立标注。重放报告的 37 处重复规模，重复分布和短词为替代数据。
        labels = load_json(Path(__file__).parent / 'fixtures/text_audit.json')['wolf']
        words = [''.join(pair) for pair in product(ascii_uppercase, repeat=2)]
        expected = []
        for file, window in sorted(labels.items()):
            data = bytearray()
            for offset in window.get('ui', []):
                word = words[len(expected) % 414]
                data.extend(bytes(offset - len(data)))
                data.extend(_lp_string(word))
                expected.append((file, offset, word))
            if data:
                self.write(file, data)
        result = self.extract('wolf')
        self.assertEqual((result['source_counts']['database'], result['duplicate_positions']), (451, 37))
        items = load_json(self.project.ui_path)['items']
        self.assertEqual([(it['file'], it['source']['offset'], it['text']) for it in items], expected)
        self.assertEqual(len({it['position_id'] for it in items}), 451)
        self.assertEqual(self.billable(), 414)
        self.assertEqual(search_entries(self.project, '', '', 1, 10)['total'], 414)
        for scene in list_project_scenes(self.project)['scenes']:
            page = self.rows(scene['index'], size=100)
            self.assertEqual([r['id'] for r in page], [it['position_id'] for it in items[:len(page)]])
            items = items[len(page):]
        self.assertEqual(items, [])

    def test_wolf_w3_database_positions_and_unique_jobs(self):
        # W3 的真实长度前缀偏移，脱敏替代文本，含文件内重复和跨文件重复。
        labels = load_json(Path(__file__).parent / 'fixtures/text_audit.json')['wolf']
        offsets = []
        for file in ('Data/BasicData/CDataBase.dat', 'Data/BasicData/DataBase.dat'):
            data = bytearray()
            for offset in labels[file]['ui'][:3]:
                offsets.append(offset)
                data.extend(bytes(offset - len(data)))
                data.extend(_lp_string('剣'))
            self.write(file, data)
        result = self.extract('wolf')
        self.assertEqual(result['ui_items'], 6)
        self.assertEqual((result['unique_sources'], result['duplicate_positions'], result['untranslated']), (1, 5, 1))
        items = load_json(self.project.ui_path)['items']
        self.assertEqual([it['source']['offset'] for it in items], offsets)
        rows = search_entries(self.project, '剣', '', 1, 10, positions=True)['items']
        self.assertEqual(len({r['position_id'] for r in rows}), 6)
        for row in rows:
            page = get_scene_entries(self.project, row['scene_index'], scene_id=row['scene_id'],
                                     position_id=row['position_id'], size=1)
            self.assertEqual(page['items'][0]['id'], row['position_id'])
        self.assertEqual(self.billable(), 1)
        self.assertEqual(extract_wolf_dat_strings(data), ['剣', '剣', '剣'])
        with patch('adapters.wolf.adapter._MAX_ITEMS', 2):
            capped = self.extract('wolf')
        self.assertEqual(capped['ui_items'], 2)
        self.assertTrue(capped['truncated'])
