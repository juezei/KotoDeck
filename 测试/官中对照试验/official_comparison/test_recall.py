"""Source coverage regressions independent of the private game library."""
import csv
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from freeze import open_set
from gold_dictionary import dictionary_rows
from gold_events import pair_tables
from gold_ue import _locres
from library_cases import GROUPS, ORIGINALS, from_rows
from recall import details, main, measure
from recall_report import aggregate
from reference import load_json, write_json
from score import compare


def reference():
    rows = [dict(src='A', position='1', dst='甲'), dict(src='A', position='2', dst='乙'),
            dict(src='B', position='3', dst='丙'), dict(src='C', position='4', dst=''),
            dict(src='仅译文', position='5', dst='仅译文', reference_group='target_only')]
    return dict(schema=1, case={}, fingerprint={}, rows=rows)


class RecallTests(unittest.TestCase):
    def test_unique_sources_and_gains_cannot_hide_losses(self):
        ref = reference()
        before = measure(ref, [dict(src='A', dst='乙'), dict(src='B', dst='')])
        self.assertEqual((before['total'], before['translated'], before['exact']), (3, 2, 1))
        rows = [dict(src='A', dst=''), dict(src='C', dst='丙'), dict(src='仅译文', dst='甲')]
        result = measure(ref, rows, before)
        self.assertEqual(result['recall'], 2/3)
        self.assertEqual(result['change_pp'], 0)
        self.assertEqual(result['lost'], ['B'])
        self.assertEqual(result['gained'], ['C'])
        self.assertEqual(result['outside'], 1)
        self.assertEqual(result['target_only'], 1)
        report = compare(ref, dict(entries=rows, positions=[], engine='unity', project={}), {})
        self.assertEqual(report['counts']['source'], {'match': 2, 'missing': 1})
        with TemporaryDirectory() as scratch:
            path = Path(scratch) / 'detail.csv'
            details(path, ref, rows, result)
            with path.open(encoding='utf-8-sig', newline='') as stream:
                self.assertEqual([r[:2] for r in list(csv.reader(stream))[1:]],
                                 [['新增漏抓', 'B'], ['本轮补抓', 'C'], ['参考范围外', '仅译文']])

    def test_invalid_comparisons_fail_closed(self):
        ref = reference()
        with self.assertRaisesRegex(ValueError, '重复'):
            measure(ref, [dict(src='A', dst='')] * 2)
        with self.assertRaisesRegex(ValueError, '分母'):
            measure(dict(ref, rows=ref['rows'][-1:]), [])
        old = measure(ref, [])
        with self.assertRaisesRegex(ValueError, '分母'):
            measure(ref, [], dict(old, missing=['A', 'B', 'C', 'A']))
        with self.assertRaisesRegex(ValueError, '参考集不同'):
            measure(dict(ref, fingerprint={'file': 'different'}), [], old)

    def test_aggregate_is_weighted_and_excludes_pending_and_errors(self):
        records = [dict(status='ok', total=99, hit=90, missed=9, gained=2, lost=1, before=89),
                   dict(status='ok', total=1, hit=0, missed=1, gained=0, lost=0),
                   dict(status='failed'), dict(status='pending', extracted=800)]
        result = aggregate(records)
        self.assertEqual(result['recall'], 0.9)
        self.assertEqual(result['compared'], 1)
        self.assertAlmostEqual(result['before_recall'], 89/99)
        self.assertAlmostEqual(result['compared_recall'], 90/99)
        self.assertAlmostEqual(result['change_pp'], 100/99)

    def test_dictionary_keys_preserve_multiline_and_duplicate_positions(self):
        with TemporaryDirectory() as scratch:
            path = Path(scratch) / 'example.json'
            path.write_text(r'{"__MTool":"meta","A\nB":"甲","A\nB":"乙"," ":"","X":false}', encoding='utf-8')
            rows = list(dictionary_rows(path))
            self.assertEqual([(r['src'], r['dst']) for r in rows], [('A\nB', '甲'), ('A\nB', '乙')])
            self.assertNotEqual(rows[0]['position'], rows[1]['position'])

    def test_paired_tables_and_empty_localization(self):
        rows = list(pair_tables({'x': 'A', 'y': 'B'}, {'x': '甲', 'z': '乙'}, 'table'))
        self.assertEqual([r['src'] for r in rows], ['A', 'B', '乙'])
        self.assertEqual(rows[2]['reference_group'], 'target_only')
        empty = bytes.fromhex('0e147475674a03fc4a15909dc3377f1b0321') + bytes(19)
        self.assertEqual(_locres(empty), {})
        with self.assertRaises(ValueError):
            _locres(empty + b'x')

    def test_inventory_selection_is_stable(self):
        rows = [dict(name=k, engine='unity', game_dir='fixture', project_folder='game_' + suffix)
                for group in GROUPS.values() for suffix, k in group.items()]
        self.assertEqual(len(from_rows([*reversed(rows), {'project_folder': 'extra_other'}])), 67)
        with self.assertRaises(ValueError):
            from_rows(rows[1:])
        with self.assertRaises(ValueError):
            from_rows(rows + rows[:1])

    def test_original_installations_have_separate_denominators_and_scarlet_editions(self):
        rows = [dict(name=k, engine='unity', game_dir='fixture', project_folder='game_' + suffix)
                for groups in (GROUPS, ORIGINALS) for group in groups.values() for suffix, k in group.items()]
        originals = from_rows(rows, originals=True)
        translated = from_rows(rows)
        self.assertEqual(len(originals), 13)
        self.assertTrue(set(originals).isdisjoint(translated))
        self.assertEqual(originals['scarlet-041']['edition'], 'game_af1b6b')
        self.assertTrue(all(case['source'] == 'original' for case in originals.values()))
        self.assertEqual(originals['madfather']['reader'], 'pending')
        with self.assertRaisesRegex(ValueError, '缺少'):
            from_rows([r for r in rows if r['project_folder'] != 'game_af1b6b'], originals=True)

    def test_frozen_cli_ignores_live_game_and_rejects_modified_input(self):
        with TemporaryDirectory() as scratch:
            root = Path(scratch).resolve()
            cache = root / 'cache'
            game = root / 'game'
            data = game / 'Demo_Data/StreamingAssets/Loc'
            data.mkdir(parents=True)
            table = data / 'demo.csv'
            table.write_text('English,Chinese (Simplified)\nHello,你好\n', encoding='utf-8')
            rows = [dict(name=k, engine='unity', game_dir=str(game), project_folder='game_' + suffix)
                    for group in GROUPS.values() for suffix, k in group.items()]
            cases = from_rows(rows)
            with patch('recall.inventory', return_value=cases):
                self.assertEqual(main(['--cache', str(cache), '--case', 'fox', '--prepare']), 0)
            game.rename(root / 'offline')
            args = ['--frozen', '--cache', str(cache), '--primary', '--case', 'fox', 'maid', '--fail-on-loss']
            with patch('recall.inventory', side_effect=AssertionError), patch('recall.ComparisonAPI') as api:
                extract = api.return_value.__enter__.return_value.extract
                extract.return_value = dict(entries=[dict(src='Hello', dst='')], api_version='1')
                self.assertEqual(main(args), 0)
                frozen, _ = open_set(cases['fox'], cache, frozen=True)
                folder = Path(frozen['game_dir'])
                latest = load_json(folder.parent / 'last-run.json')
                extract.return_value = dict(entries=[], api_version='2')
                self.assertEqual(main(args), 2)
                failed, = [p.parent for p in (cache / 'runs').glob('*/fox.json') if p.parent.name != latest['run']]
                report = load_json(failed / 'fox.json')
                self.assertEqual(report['lost'], ['Hello'])
                self.assertEqual(report['before_version'], '1')
                summary = load_json(failed / 'summary.json')
                self.assertEqual(summary['primary_engines']['unity']['change_pp'], -100)
                self.assertEqual(load_json(folder.parent / 'last-run.json'), latest)
                self.assertEqual(main(args), 2)
                next(folder.rglob('demo.csv')).write_text('changed', encoding='utf-8')
                self.assertEqual(main(args), 1)
                self.assertEqual(extract.call_count, 3)
                self.assertEqual(load_json(folder.parent / 'last-run.json'), latest)
                write_json(folder.parent.parent / 'active.json', {'reference_id': 'error'})
                self.assertEqual(main(args), 1)
