"""Offline compiled-only replays from the authorized Ren'Py 7/8 copies."""
from collections import Counter
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from adapters import get_adapter
from adapters.renpy.rpyc_reader import _DummyNode, _unpickle_rpyc_stmts, read_rpa_archive
from core.common import load_json, save_json
from core.library.runtime_sources import import_missed, installation_key, record, review_observations
from core.project import Project
from tests.original_samples import original_sample


class CompiledCastTests(unittest.TestCase):
    samples = Path(os.environ.get('KOTODECK_REAL_SAMPLES') or 'D:/download/KotoDeck测试')

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.game = self.root / 'sample' / 'game'
        self.game.mkdir(parents=True)
        self.project = Project('story', projects_dir=self.root / 'projects')
        self.project.save_meta(engine='renpy', game_dir=str(self.game.parent))
        self.key = installation_key(self.project.meta)

    def extract(self):
        result = get_adapter('renpy').extract(self.project, str(self.game.parent))
        self.scenes = load_json(self.project.contexts_path)['scenes']
        self.rows = [e for scene in self.scenes for e in scene['entries']]
        self.cards = {card['speaker_id']: card for card in load_json(self.project.glossary_path)}
        self.assertFalse(load_json(self.project.audit_path)['sources'])
        return result['coverage_summary']

    def butterfly(self):
        archive = self.samples / 'renpy-butterfly-soup/ButterflySoup-2.20-pc/game/archive.rpa'
        if not archive.is_file():
            self.skipTest('需要 Butterfly Soup 2.20 授权样本')
        for path, data in read_rpa_archive(archive):
            if path.endswith('.rpyc'):
                (self.game / path).write_bytes(data)

    def charlie(self):
        script = original_sample('charlie') / 'game/script.rpyc'
        if not script.is_file():
            self.skipTest('需要 The Charlie’s Trial 1.0 授权样本')
        raw = script.read_bytes()
        (self.game / 'script.rpyc').write_bytes(raw)
        return raw

    def test_butterfly_chat_reveal_and_changing_npc(self):
        self.butterfly()
        info = self.extract()
        self.assertEqual((info['read'], info['failed'], info['dialogue']), (9, 0, 4096))
        self.assertEqual(info['unknown_speaker'], 0)
        self.assertEqual(set(self.cards['Diya']['aliases']), {'DiyaT', 'cDiya'})
        self.assertEqual(info['by_speaker']['Jun'], 128)
        self.assertEqual(info['by_speaker']['Diya'], 856)
        self.assertEqual(Counter(e['speaker_raw'] for e in self.rows if e['speaker_id'] == 'Diya'),
                         {'Diya': 504, 'DiyaT': 320, 'cDiya': 21, 'cSame': 11})
        self.assertFalse(any('cSame' in card['aliases'] for card in self.cards.values()))
        self.assertEqual(sum(e.get('speaker_raw') == 'cNarrator' and e['kind'] == 'narration' for e in self.rows), 15)
        by_id = {e['id']: e for e in self.rows}
        self.assertEqual(by_id['1_diya.rpyc:2635']['speaker_id'], 'Akarsha')
        self.assertEqual(by_id['1_diya.rpyc:1768']['speaker'], 'Popcorn Vendor')
        self.assertEqual(by_id['1_diya.rpyc:1949']['speaker'], 'Owner')
        self.assertEqual(by_id['1_diya.rpyc:1949']['context_speaker'], '未知人物')
        self.assertEqual(by_id['4_min.rpyc:765']['speaker'], 'Cashier')
        self.assertEqual(by_id['4_min.rpyc:1543']['speaker'], 'Waiter')
        self.assertEqual(by_id['4_min.rpyc:1086']['speaker_id'], 'Diya')
        self.assertEqual(by_id['4_min.rpyc:1116']['speaker_id'], 'Diya')
        self.assertFalse(any(e['file'] == 'trailer.rpyc' for e in self.rows))

    def test_butterfly_replayed_signed_observation_is_position_and_installation_scoped(self):
        self.butterfly()
        # 1_diya.rpyc:1913 assigns Owner before two paths reach petDogChoice:1949.
        # Make one path opaque in memory and replay signed observations offline.
        def opaque_branch(raw):
            nodes = _unpickle_rpyc_stmts(raw)
            for node in nodes:
                if getattr(node, 'name', '') == 'lookDog':
                    node.block[-1].items[1][2].append(_DummyNode(
                        _renpy_type='renpy.ast.Python', code='npcName = lookup()'))
            return nodes

        self.enterContext(patch('adapters.renpy.rpyc_reader._unpickle_rpyc_stmts', side_effect=opaque_branch))
        self.extract()

        def owner():
            return next(row for row in self.rows if row['id'] == '1_diya.rpyc:1949')

        self.assertIsNone(owner()['speaker_id'])
        text = owner()['text']
        sources = self.project.extracted_sources()
        self.project.update_cache({text: '锁定'}, source='manual', status='locked')
        record(self.project, ['Owner', text, 'Waiter: ' + text], 'ocr', installation=self.key)
        missed = self.game / 'nexttrans_missed.json'
        save_json(missed, {'Owner: ' + text: ''})
        self.assertEqual(import_missed(self.project, self.game.parent)['imported'], 1)
        self.assertEqual(self.extract()['unknown_speaker'], 0)
        self.assertEqual((owner()['speaker_id'], owner()['speaker_evidence']), ('name:Owner', 'runtime_signed'))
        self.assertEqual(owner()['speaker_var'], 'NPC')
        self.assertEqual(self.project.extracted_sources(), sources)
        self.assertEqual(self.project.get_cached(text), '锁定')
        save_json(missed, {'Owner: ' + text: '', 'Waiter: ' + text: ''})
        self.assertEqual(import_missed(self.project, self.game.parent)['imported'], 1)
        self.assertEqual(self.extract()['unknown_speaker'], 1)
        self.assertIsNone(owner()['speaker_id'])
        self.assertNotIn('name:Owner', self.cards)
        review_observations(self.project, dict(op='clear', confirm=True, installation=self.key))
        self.assertEqual(import_missed(self.project, self.game.parent)['imported'], 0)
        self.assertEqual(self.extract()['unknown_speaker'], 1)
        record(self.project, ['Owner: ' + text], 'runtime_missed', installation=self.key)
        other = self.root / 'other' / 'game'
        other.mkdir(parents=True)
        for path in self.game.glob('*.rpyc'):
            (other / path.name).write_bytes(path.read_bytes())
        self.project.save_meta(game_dir=str(other.parent))
        self.game = other
        self.assertEqual(self.extract()['unknown_speaker'], 1)
        self.assertIsNone(owner()['speaker_id'])

    def test_charlie_compiled_renpy8(self):
        self.charlie()
        info = self.extract()
        self.assertEqual((info['dialogue'], info['unknown_speaker']), (11, 0))
        self.assertEqual(info['by_speaker'], {'c': 7, 'madre': 2, 'notario': 1, 'peque': 1})
        self.assertEqual(next(e for e in self.rows if e['line'] == 247)['label'], 'capitulo_1')
        self.assertEqual(next(e for e in self.rows if e['line'] == 1168)['type'], 'centered')

    def test_charlie_runtime_confirmation_and_branch_boundaries(self):
        nodes = _unpickle_rpyc_stmts(self.charlie())
        chapter = next(n for n in nodes if getattr(n, '_name', '') == 'capitulo_1')
        line = next(n for n in chapter.block if getattr(n, 'linenumber', None) == 247)
        line.who = 'choose_actor()'
        signed = 'Charlie' + chr(10) + line.what
        record(self.project, [signed], 'ocr', installation=self.key, region='chat')
        with patch('adapters.renpy.rpyc_reader._unpickle_rpyc_stmts', return_value=nodes):
            self.assertEqual(self.extract()['unknown_speaker'], 1)
            review_observations(self.project, dict(installation=self.key, confirm=signed, source='ocr', region='chat'))
            self.assertEqual(self.extract()['unknown_speaker'], 0)
            entry = next(e for e in self.rows if e['line'] == 247)
            self.assertEqual((entry['speaker_id'], entry['speaker_var']), ('c', 'choose_actor()'))
            self.assertEqual(self.project.extracted_sources().count(signed), 1)
            self.assertEqual(self.project.extracted_sources().count(line.what), 1)

    def test_charlie_branch_conflicts_manual_override_and_repeated_text(self):
        # Keep the actual compiled cast and Say nodes. Add adversarial branches
        # to the in-memory AST to stress assignment and evidence conflicts.
        nodes = _unpickle_rpyc_stmts(self.charlie())
        chapter = next(n for n in nodes if getattr(n, '_name', '') == 'capitulo_1')
        original = next(n.what for n in chapter.block if getattr(n, 'linenumber', None) == 247)

        def assign(code):
            return _DummyNode(_renpy_type='renpy.ast.Python', code=code)

        def say(line, text=original):
            return _DummyNode(_renpy_type='renpy.ast.Say', who='turn', linenumber=line, what=text)

        chapter.block.extend([
            _DummyNode(_renpy_type='renpy.ast.If', entries=[
                ('flag', [assign('turn = c'), say(2001)]),
                ('True', [assign('turn = madre'), say(2002)]),
            ]), say(2003),
            _DummyNode(_renpy_type='renpy.ast.Menu', linenumber=2004, items=[
                ('Left', 'True', [assign('turn = c')]),
                ('Right', 'True', [assign('turn = c')]),
            ]), say(2005),
            _DummyNode(_renpy_type='renpy.ast.If', entries=[('flag', [assign('turn = madre')])]),
            say(2006), assign('turn = lookup()'), say(2007, original + ' Again.'),
        ])
        record(self.project, ['Charlie: ' + original, 'Mom: ' + original + ' Again.'], 'runtime_missed')
        with patch('adapters.renpy.rpyc_reader._unpickle_rpyc_stmts', return_value=nodes):
            self.extract()
            turns = [e for e in self.rows if e.get('speaker_raw') == 'turn']
            self.assertEqual([e['speaker_id'] for e in turns], ['c', 'madre', None, 'c', None, 'madre'])
            self.assertEqual(turns[-1]['speaker_evidence'], 'runtime_signed')
            self.assertEqual(turns[2]['gap']['kind'], 'unknown_speaker')
            self.cards['notario'].update(manual_aliases=['turn'], style='保留')
            save_json(self.project.glossary_path, list(self.cards.values()))
            for _ in range(2):
                self.extract()
                turns = [e for e in self.rows if e.get('speaker_raw') == 'turn']
                self.assertEqual([e['speaker_id'] for e in turns], ['notario'] * 6)
                self.assertEqual(self.cards['notario']['style'], '保留')
                self.assertNotIn('speaker_evidence', turns[-1])
