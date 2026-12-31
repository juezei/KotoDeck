"""Run with KOTODECK_REAL_SAMPLES pointing to the isolated test_story_sources copies."""
import io
import json
import os
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts.audit_text import SAMPLES, audit, by_engine, main, score
from scripts.text_audit_sources import MANIFEST, Position, targets


class TextAuditScoring(unittest.TestCase):
    def test_distinct_positions_duplicates_reclassification_and_empty_kind(self):
        first = Position('map', 'ev1:0#0', 'choice', 'option')
        second = first._replace(address='ev1:0#1')
        third = first._replace(address='ev2:0#0')
        result = score([first, second, third], [first, first, second._replace(kind='ui')], 'rpgmaker')
        self.assertEqual(result['errors']['duplicates'], 1)
        self.assertEqual(result['errors']['missing'], 1)
        self.assertEqual(result['errors']['wrong_kind'], 1)
        self.assertEqual(result['metrics']['choice']['precision']['rate'], 1 / 2)
        self.assertEqual(result['metrics']['choice']['recall']['rate'], 1 / 3)
        self.assertEqual(result['metrics']['ui']['precision']['rate'], 0)
        self.assertIsNone(result['metrics']['ui']['recall']['passed'])
        self.assertIsNone(result['metrics']['dialogue']['precision']['rate'])
        for invalid in ([], [first, first]):
            with self.assertRaises(ValueError):
                score(invalid, [first], 'rpgmaker')

    def test_control_errors_and_multiline_losses_are_distinct(self):
        row = Position('file', '1', 'dialogue', '[x]\n[y]')
        expected = [row, row._replace(address='2'), row._replace(address='3')]
        actual = [row._replace(text='[x][y]'), expected[1]._replace(text='[y]\n[x]')]
        result = score(expected, actual, 'renpy')
        self.assertEqual(result['errors']['line_join'], 1)
        self.assertEqual(result['errors']['control_damage'], 1)
        self.assertEqual(result['errors']['controls_missing'], 1)
        self.assertEqual(result['errors']['multiline_missing'], 1)
        self.assertEqual(result['metrics']['dialogue']['recall']['hits'], 0)
        self.assertNotIn('[x]', json.dumps(result))

    def test_weighted_engine_denominators_and_unavailable_samples(self):
        rows = [Position('file', str(i), 'ui', 'label') for i in range(100)]
        report = {
            'a': {'engine': 'renpy', **score(rows, rows, 'renpy')},
            'b': {'engine': 'renpy', **score(rows[:1], [], 'renpy')},
            'c': {'engine': 'renpy', 'status': 'missing_sample'},
        }
        engine = by_engine(report)['renpy']
        self.assertEqual(engine['unscored'], ['c'])
        self.assertEqual(engine['metrics']['ui']['recall']['rate'], 100 / 101)
        self.assertEqual(engine['metrics']['ui']['precision']['rate'], 1)

    def test_cli_rejects_changed_source_without_leaking_content_or_path(self):
        with TemporaryDirectory() as tmp:
            game = Path(tmp, SAMPLES['may_sky'][1])
            game.mkdir(parents=True)
            (game / '0.txt').write_bytes(b'changed-private-text')
            with self.assertRaisesRegex(ValueError, 'window changed'):
                targets('may_sky', game)
            out = io.StringIO()
            with patch('sys.argv', ['audit_text', '--samples', tmp]), redirect_stdout(out):
                self.assertNotEqual(main(), 0)
            result = json.loads(out.getvalue())
            self.assertEqual(result['samples']['may_sky']['status'], 'invalid_replay')
            self.assertEqual(result['samples']['wolf']['status'], 'missing_sample')
            self.assertNotIn(game.parents[1].name, out.getvalue())
            self.assertNotIn('changed-private-text', out.getvalue())

    def test_manifest_covers_all_samples(self):
        labels = json.loads(MANIFEST.read_bytes())
        self.assertEqual(set(labels.pop('sha256')), set(SAMPLES) | {'wolf_map'})
        self.assertEqual(set(labels), set(SAMPLES))


class AuthorizedTextAudit(unittest.TestCase):
    def replay(self, sample):
        root = os.getenv('KOTODECK_REAL_SAMPLES')
        if not root:
            self.skipTest('set KOTODECK_REAL_SAMPLES to the isolated test copies')
        game = Path(root, SAMPLES[sample][1])
        if not game.is_dir():
            self.skipTest('missing authorized copy ' + sample)
        return audit(sample, game)

    def check_window(self, result, kind, size, minimum_hits, min_precision=1):
        pair = result['metrics'][kind]
        self.assertEqual(pair['recall']['total'], size)
        self.assertGreaterEqual(pair['recall']['hits'], minimum_hits)
        self.assertGreaterEqual(pair['precision']['rate'], min_precision)
        self.assertEqual(result['errors']['control_damage'], 0)
        self.assertEqual(result['errors']['duplicates'], 0)

    def test_butterfly_soup_chapters_menus_and_screens(self):
        result = self.replay('butterfly')
        self.check_window(result, 'dialogue', 4111, 4111)
        self.check_window(result, 'narration', 877, 877)
        # The reading snapshot tests pin the six numeric choices and their positions.
        self.check_window(result, 'choice', 108, 108, 108 / 117)
        self.assertEqual(result['metrics']['choice']['precision']['total'], 117)
        self.assertEqual(result['structure']['segment']['hits'], 3)
        self.check_window(result, 'ui', 388, 379)
        self.assertEqual(result['errors']['multiline_missing'], 0)

    def test_charlies_trial_chapter_titles_and_controls(self):
        result = self.replay('charlie')
        self.check_window(result, 'narration', 238, 228)
        self.check_window(result, 'dialogue', 11, 11)
        self.check_window(result, 'choice', 12, 12)
        self.check_window(result, 'ui', 123, 119)

    def test_digital_message_commands(self):
        result = self.replay('digital')
        self.check_window(result, 'system', 142, 142)
        self.assertEqual(result['control_positions'], 26)

    def test_cube_system_and_database(self):
        self.check_window(self.replay('cube'), 'ui', 207, 207, 207 / 208)

    def test_witch_house_maps_and_common_events(self):
        result = self.replay('witch')
        self.check_window(result, 'dialogue', 1308, 1308)
        self.assertEqual(result['structure']['segment']['hits'], 1308)
        self.check_window(result, 'choice', 6, 6)
        self.check_window(result, 'ui', 119, 119)
        self.assertEqual(result['errors']['line_join'], result['errors']['wrong_text'])

    def test_sky_above_story_vs_preview_and_asset_paths(self):
        result = self.replay('sky')
        self.check_window(result, 'narration', 152, 152, 152 / 153)
        self.check_window(result, 'choice', 28, 28, 28 / 32)
        self.check_window(result, 'ui', 12, 10)
        self.assertEqual(result['metrics']['ui']['precision']['total'], 10)
        self.assertEqual(result['errors']['missing'], 0)
        self.assertEqual(result['errors']['extra'], 3)  # _preview.ks 的 1 句旁白和 2 个选项

    def test_may_sky_preview_only(self):
        result = self.replay('may_sky')
        self.assertEqual(result['mode'], 'preview')
        self.check_window(result, 'dialogue', 1266, 1266)
        self.check_window(result, 'narration', 2293, 2293)

    def wolf_data(self):
        folder = os.getenv('TEMP')
        if not folder:
            self.skipTest('official sample unavailable')
        return Path(folder, 'wolf_official_sample/extracted_full/WOLF_RPG_Editor3/Data')

    def test_official_wolf_map_a_offsets_and_parameters(self):
        path = self.wolf_data() / 'MapData/SampleMapA.mps'
        if not path.is_file():
            self.skipTest('official 3.739 SampleMapA unavailable')
        before = path.stat()
        result = audit('wolf', path)
        self.assertEqual(path.stat().st_mtime_ns, before.st_mtime_ns)
        self.check_window(result, 'dialogue', 155, 155)
        self.check_window(result, 'choice', 30, 30)
        self.assertEqual(result['all_commands']['dialogue']['recall']['total'], 158)
        self.assertEqual(result['all_commands']['choice']['recall']['total'], 33)

    def test_wolf_3739_four_maps_common_events_and_database(self):
        data = self.wolf_data()
        if not (data / 'BasicData/CommonEvent.dat').is_file():
            self.skipTest('official 3.739 W3 collection unavailable')
        result = audit('wolf', data)
        self.check_window(result, 'dialogue', 244, 244)
        self.check_window(result, 'choice', 41, 41)
        self.check_window(result, 'ui', 451, 451)
        self.assertEqual(result['metrics']['ui']['precision']['total'], 451)
        self.assertEqual(result['errors']['extra'], 0)
        self.assertEqual(result['nonlexical'], 13)
        self.assertEqual(result['all_commands']['dialogue']['recall']['total'], 254)
        self.assertEqual(result['all_commands']['choice']['recall']['total'], 44)
        self.assertEqual(result['ui_repeated_positions'], 37)
