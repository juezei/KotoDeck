"""Read-only acceptance against external copies. No script or cover assets in git."""
from collections import Counter
import os
from pathlib import Path
import tempfile
import unittest

from adapters import get_adapter
from core.common import load_json, save_json, validate
from core.project import Project
from core.translation.token_protection import prepare_line, finish_line
from scripts.text_audit_sources import targets
from server.workbench_queries import get_scene_entries, list_project_scenes, search_entries
from tests.extraction_counts import current_count


class StorySources(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root = Path(os.getenv('KOTODECK_REAL_SAMPLES', 'D:/download/KotoDeck测试'))

    def sample(self, name):
        path = self.root / name
        if not path.exists():
            self.skipTest('缺少授权副本 ' + name)
        return path

    def extract(self, path):
        proj = Project('story', projects_dir=self.tmp / 'projects')
        proj.save_meta(engine='renpy', game_dir=str(path))
        report = get_adapter('renpy').extract(proj, str(path))
        return proj, report['coverage_summary']

    def test_butterfly_source_and_compiled_differences(self):
        path = next(self.sample('renpy-butterfly-soup').rglob('archive.rpa')).parents[1]
        proj, info = self.extract(path)
        self.assertEqual(proj.stats()['total_unique'], current_count('renpy-butterfly-soup', 5202))
        framework = [row for row in load_json(proj.ui_path)['items'] if row['file'].endswith('/common.rpy')]
        self.assertEqual(len(framework), 57)
        self.assertEqual([info[k] for k in ('dialogue', 'narration', 'choices', 'ui', 'failed', 'missed')],
                         [4111, 876, 111, 438, 0, 0])  # v0.20.42: two additional screen labels
        self.assertEqual((info['read'], info['recovered'], info['excluded']), (9, [], ['trailer.rpy']))
        differences = {'screens.rpyc': 5, '1_diya.rpyc': 6, '2_noelle.rpyc': 2, '3_akarsha.rpyc': 1, '4_min.rpyc': 8}
        differences['screens.rpyc'] -= 2  # Two screen labels now have verified display positions.
        self.assertEqual(Counter(d['file'].split(':')[0] for d in info['differences']), differences)
        sources = set(proj.extracted_sources())
        self.assertTrue({'>Yeah', '>No'} <= sources)
        self.assertFalse(any(d['text'].lower().endswith('.png') for d in info['differences']))
        numeric_options = {
            'noelle1': [(45, '12'), (47, '-3'), (49, '3565')],
            'america': [(110, r'50\%'), (116, r'80\%'), (121, r'100\%')],
        }
        scenes = list_project_scenes(proj, kind='choice')['scenes']
        expected_choices = [(p.file, int(p.address), p.text) for p in targets('butterfly', path) if p.kind == 'choice']
        chapters = {file for file, _, _ in expected_choices}
        actual_choices = [(s['file'], r['position'], r['src']) for s in scenes if s['file'] in chapters
                          for r in get_scene_entries(proj, s['index'], reading=True, kind='choice')['items']]
        self.assertEqual(len(expected_choices), 108)
        self.assertEqual(sorted(actual_choices), sorted(expected_choices))
        [menu] = [s for s in scenes if s['id'] == '1_diya.rpy::ay']
        rows = get_scene_entries(proj, menu['index'], reading=True)['items']
        self.assertEqual([(r['position'], r['src']) for r in rows if r['display_group'] == 'choice:2646'],
                         [(2647, '>Yeah'), (2663, '>No')])
        by_line = {r['position']: r for r in rows}
        self.assertEqual([by_line[n]['branch'] for n in (2650, 2665)], ['">Yeah"', '">No"'])
        for label, expected in numeric_options.items():
            [scene] = [s for s in scenes if s['label'] == label]
            choices = get_scene_entries(proj, scene['index'], reading=True, kind='choice')['items']
            self.assertEqual([(r['position'], r['src']) for r in choices if r.get('literal')], expected)
            self.assertTrue(sources.isdisjoint(text for _, text in expected))
        self.assertEqual(info['actors']['Diya'], 856)
        self.assertEqual(info['unknown_speaker'], 15)
        page = search_entries(proj, '', 'all', 1, 100, role='Diya', kind='dialogue')
        self.assertEqual(len(page['items']), 100)
        self.assertTrue(all(e['speaker_id'] == 'Diya' and e['scene_label'] for e in page['items']))
        self.assertTrue(all(row['text'] not in proj.extracted_sources() for row in info['differences']))
        scenes = list_project_scenes(proj, role='Diya')
        self.assertEqual(sum(s['total'] for s in scenes['scenes']), 856)
        rows = [e for s in scenes['scenes'] for e in get_scene_entries(proj, s['index'])['items'] if e['speaker'] == 'Diya']
        self.assertEqual(Counter(r['speaker_raw'] for r in rows), {'Diya': 504, 'DiyaT': 320, 'cDiya': 21, 'cSame': 11})
        self.assertTrue(all(r['file'] and r['position'] and r['sequence'] for r in rows))
        self.assertTrue(any(r['prev_src'] and r['next_src'] for r in rows))
        self.assertEqual(len({s['file'] for s in scenes['scenes']}), 4)
        cards = load_json(proj.glossary_path, [])
        self.assertEqual(len(cards), 16)
        self.assertEqual(len({card['name'].casefold() for card in cards}), 16)
        self.assertEqual({card['speaker_id']: card['name'] for card in cards}, info['speaker_names'])
        self.assertEqual(info['audit_missed'], 0)
        save_json(proj.glossary_path, cards + [dict(var='diyaName', name='diyaName', style='保留编辑'),
                                              dict(var='', name=''), dict(var='', name='')])
        get_adapter('renpy').extract(proj, str(path))
        cards = load_json(proj.glossary_path, [])
        self.assertEqual(len(cards), 16)
        self.assertEqual(next(card for card in cards if card['name'] == 'Diya')['style'], '保留编辑')

    def test_digital_each_message_has_a_literal_source(self):
        path = self.sample('renpy-old-digital') / 'game'
        proj, info = self.extract(path)
        self.assertEqual((proj.stats()['total_unique'], info['messages'], info['missed']),
                         (current_count('renpy-old-digital', 323), 142, 0))
        sources = {p.name: p.read_text(encoding='utf-8-sig').splitlines() for p in (path / 'game').glob('*.rpy')}
        items = [e for sc in load_json(proj.contexts_path)['scenes'] for e in sc['entries']]
        self.assertEqual(Counter(e['command'] for e in items), {'message': 141, 'last_message': 1})
        self.assertEqual(len({e['text'] for e in items}), 142)
        self.assertEqual(sum('%(' in e['text'] for e in items), 26)
        for index, entry in enumerate(items, 1):
            line = sources[entry['file']][entry['line'] - 1].strip()
            self.assertTrue(line.startswith(entry['command'] + ' '))
            self.assertTrue(entry['label'])
            if '%(' in entry['text']:
                item = {'key': str(index), 'src': entry['text']}
                saved = prepare_line(item, 'renpy', {})
                tokens = item['_engine_tokens']
                marker = next(m for m, token in tokens.items() if token.startswith('%('))
                candidate = '测试译文 ' + ' '.join(tokens)
                self.assertEqual(finish_line(item, candidate, {}, saved, 'renpy', 'auto'),
                                 ('测试译文 ' + ' '.join(tokens.values()), None))
                dst, error = finish_line(item, candidate.replace(marker, '', 1), {}, saved, 'renpy', 'auto')
                self.assertIsNone(dst)
                self.assertTrue(error)

    def test_may_sky_preview_preserves_lines(self):
        path = self.sample('nscripter-maysky') / 'game'
        result = get_adapter('nscripter').preview(path)
        raw = (path / '0.txt').read_bytes().splitlines()
        self.assertEqual((result['labels'], len(result['rows']), result['unique']), (1244, 3559, 3320))
        self.assertEqual((sum(result['actors'].values()), len(result['segments'])), (1266, 3465))
        self.assertEqual((result['associated_labels'], result['unassociated_labels']), (1242, 2))
        self.assertEqual(len(result['failed_lines']), 18)
        rows = {row['line']: row for row in result['rows']}
        self.assertEqual(rows[14955]['speaker_label_line'], 14953)
        self.assertEqual(rows[17180]['speaker'], rows[17181]['speaker'])
        self.assertFalse(rows[19008]['speaker'])
        self.assertEqual(len({label['line'] for label in result['speaker_labels']}), 1244)
        for row in result['rows']:
            self.assertEqual(raw[row['line'] - 1][1:], row['text'].encode('ascii'))

    def test_controls(self):
        src = 'Hi %(screen_name)s %s %% 50% [who] {i}OK{/i}'
        for token in ('%(screen_name)s', '%s', '%%', '[who]', '{i}', '{/i}'):
            self.assertTrue(validate(src, '中文' + src.replace(token, ''), engine='renpy'))
        item = {'key': '1', 'src': src}
        saved = prepare_line(item, 'renpy', {})
        self.assertIn('50%', item['_pre_src'])
        self.assertNotIn('screen_name', item['_pre_src'])
        self.assertEqual(finish_line(item, '中文' + item['_pre_src'], {}, saved, 'renpy', 'auto'), ('中文' + src, None))

    def test_alias_and_dynamic_expression(self):
        path = self.tmp / 'source/game'
        path.mkdir(parents=True)
        (path / 'cast.rpy').write_text('define alice = Character("Alice")\ndefine a = alice\n')
        (path / 'story.rpy').write_text('init python:\n    def message(text):\n        ui.text(text)\n'
                                        'label start:\n    a "Hello"\n    alice "Hello"\n    message "Skip" + name\n')
        proj, info = self.extract(path.parent)
        self.assertEqual((info['actors'], info['missed']), ({'Alice': 2}, 1))
        self.assertEqual(proj.extracted_sources(), ('Hello', 'Alice'))  # Static Character display name.
        proj.update_cache({'Hello': '你好'}, source='manual', status='locked')
        page = search_entries(proj, '', 'all', 1, 100, speaker_id='alice', positions=True)
        self.assertEqual([row['dst'] for row in page['items']], ['你好', '你好'])
        self.assertEqual(len({row['position_id'] for row in page['items']}), 2)

    def test_manual_alias_wins_after_reextraction(self):
        path = self.tmp / 'manual'
        path.mkdir()
        (path / 'story.rpy').write_text(chr(10).join([
            'define alice = Character("Alice")', 'define betty = Character("Betty")',
            'label start:', '    alice "Hello"', '    betty "Goodbye"', '',
        ]))
        proj, _ = self.extract(path)
        cards = load_json(proj.glossary_path, [])
        cards[0].update(manual_aliases=['betty'], note='edited')
        cards[1].update(style='original')
        save_json(proj.glossary_path, cards)
        for _ in range(2):
            info = get_adapter('renpy').extract(proj, str(path))['coverage_summary']
            self.assertEqual(info['by_speaker'], {'alice': 2})
            [card] = load_json(proj.glossary_path, [])
            self.assertEqual((card['manual_aliases'], card['note'], card['style']), (['betty'], 'edited', 'original'))

    def test_rpa32_source_and_cover_use_same_reader(self):
        import io
        import pickle
        import zlib
        from PIL import Image
        from core.library.cover_extractor import extract_renpy_rpa_cover
        base = self.tmp / 'game'
        base.mkdir()
        icon = io.BytesIO()
        Image.effect_noise((480, 300), 60).save(icon, format='PNG')
        header = 'RPA-3.2 {:016x} 00000000\n'
        data = bytearray(header.format(0).encode())
        index = {}
        for name, raw in [('gui/main_menu.png', bytes(2000)), ('gui/title.png', icon.getvalue()),
                          ('characters.rpy', b'define ally = Character("Ally")'),
                          ('story.rpy', b'label start:\n    ally "Hello there"'), ('story.rpyc', b'broken'),
                          ('tl/ja/story.rpy', b'label start:\n    "Not in source"')]:
            index[name] = [(len(data), len(raw), b'')]
            data.extend(raw)
        raw_header = header.format(len(data)).encode()
        data[:len(raw_header)] = raw_header
        (base / 'story.rpa').write_bytes(data + zlib.compress(pickle.dumps(index)))
        proj, info = self.extract(self.tmp)
        self.assertEqual(proj.extracted_sources(), ('Hello there', 'Ally'))
        self.assertEqual(info['actors'], {'Ally': 1})
        self.assertEqual(info['recovered'], ['story.rpyc'])
        self.assertEqual(extract_renpy_rpa_cover(self.tmp), (icon.getvalue(), '.png'))
