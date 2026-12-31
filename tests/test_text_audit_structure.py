"""Offline position checks. Report excerpts retain their original ellipses."""
import io
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts.audit_text import _position, by_engine, main, outputs, preview_positions, score
from scripts.text_audit_sources import (
    SAMPLE_MAP, Position, annotations, event_commands, preview_lines, script_literals, wolf_commands,
)


class StructureScoring(unittest.TestCase):
    def test_same_text_wrong_actor_page_and_branch(self):
        # HOME #165. Change only the attribution and grouping in a local replay.
        row = dict(file='start.ks', position=3, kind='dialogue', text='[凪]「そういえば…」',
                   speaker_id='name:凪', segment='p1', branch=0)
        other = dict(row, speaker_id='other', segment='p2', branch=1)
        result = score([_position(row)], [_position(other)], 'tyrano')
        self.assertEqual(result['metrics']['dialogue']['recall']['hits'], 1)
        for field in ('speaker_id', 'segment', 'branch'):
            self.assertEqual(result['structure'][field]['wrong'], 1)
        self.assertNotIn('凪', json.dumps(result, ensure_ascii=False))

    def test_unlabelled_old_window_is_pending(self):
        row = Position('script.rpy', '1', 'dialogue', 'old')
        result = score([row], [row], 'renpy')
        self.assertEqual(result['metrics']['choice']['precision']['status'], 'pending')
        for metric in result['structure'].values():
            self.assertEqual(metric['status'], 'pending')
            self.assertIsNone(metric['rate'])
            self.assertIsNone(metric['passed'])

    def test_attribution_counts_blank_missing_and_conflicting_positions_once(self):
        line = Position('start.ks', '3', 'dialogue', '[凪]「そういえば…」', speaker_id='name:凪')
        rows = [line._replace(address=str(i)) for i in range(6)]
        expected = rows + [line._replace(address='7', speaker_id=None)]
        actual = [rows[0], rows[1]._replace(speaker_id='wrong'), rows[2]._replace(speaker_id='  '),
                  rows[3]._replace(speaker_id=None), rows[4], rows[4]._replace(speaker_id='other'),
                  expected[-1]._replace(speaker_id='unverified')]
        report = score(expected, actual, 'tyrano')
        metric = report['structure']['speaker_id']
        self.assertEqual((metric['hits'], metric['wrong'], metric['unknown'], metric['missing']), (1, 1, 3, 1))
        self.assertEqual(metric['rate'], 1 / 6)
        self.assertFalse(metric['passed'])
        self.assertEqual(report['errors']['duplicates'], 1)
        self.assertEqual(report['metrics']['dialogue']['recall']['hits'], 6)
        self.assertIsNone(_position(dict(line._asdict(), position=3, speaker_known=False)).speaker_id)

    def test_engine_uses_labelled_totals_and_preserves_old_reports(self):
        rows = [Position('map', str(i), 'dialogue', 'same', 'actor_1') for i in range(50)]
        older = score(rows, rows, 'rpgmaker')['metrics']
        grouped = by_engine({
            'old': {'engine': 'rpgmaker', 'metrics': older},
            'a': {'engine': 'rpgmaker', **score(rows[1:], iter(rows[1:]), 'rpgmaker')},
            'b': {'engine': 'rpgmaker', **score(rows[:1], [], 'rpgmaker')},
            'c': {'engine': 'rpgmaker', 'status': 'invalid_replay'},
            'd': {'engine': 'wolf', 'status': 'missing_sample'},
        })
        speaker = grouped['rpgmaker']['structure']['speaker_id']
        self.assertEqual((speaker['hits'], speaker['total'], speaker['missing']), (49, 50, 1))
        self.assertEqual(speaker['rate'], .98)
        self.assertTrue(speaker['passed'])
        self.assertEqual(grouped['rpgmaker']['unscored'], ['c'])
        self.assertEqual(grouped['wolf']['structure']['branch']['status'], 'pending')
        self.assertEqual(grouped['wolf']['metrics']['ui']['recall']['status'], 'pending')

    def test_legacy_snapshot_has_no_invented_actor_id(self):
        path = Path(__file__).parent / 'fixtures/legacy/v095_project/dialogue_contexts.json'
        scene = json.loads(path.read_bytes())['scenes'][0]
        rows = [_position(entry, scene) for entry in scene['entries']]
        self.assertEqual([row.address for row in rows], ['s1', 's2', 's3'])
        self.assertTrue(all(row.speaker_id is None for row in rows))
        self.assertEqual(score(rows, rows, 'renpy')['structure']['speaker_id']['status'], 'pending')


class ReportReplays(unittest.TestCase):
    def test_cli_replays_report_excerpts_without_external_samples_or_text_in_output(self):
        output = io.StringIO()
        with patch('sys.argv', ['audit_text', '--replay-reports']), redirect_stdout(output):
            code = main()
        report = json.loads(output.getvalue())
        self.assertEqual(code, 0, report['samples'])
        self.assertEqual(set(report['samples']), {'cultivator_164', 'home_165'})
        self.assertEqual(report['engines']['tyrano']['mode'], 'report_excerpt')
        for sample in report['samples'].values():
            self.assertEqual(sample['mode'], 'report_excerpt')
            self.assertEqual(sample['metrics']['dialogue']['recall']['hits'], 1)
            self.assertEqual(sample['metrics']['dialogue']['precision']['total'], 1)
            self.assertEqual(sample['structure']['speaker_id']['rate'], 1)
            self.assertEqual(sample['structure']['branch']['status'], 'pending')
        for private in ('アルロ', '凪', 'actor_1', 'start.ks', 'Map002.json'):
            self.assertNotIn(private, str(report))

    def test_two_choices_include_the_read_only_numeric_position(self):
        # Map805 event/page and group size from test_script_reader and the
        # 2026-12-30 report. Substitute the 12/Go pair from direction 3.
        command = dict(code=102, parameters=[['12', 'Go']])
        event = dict(id=9, pages=[dict(list=[command])])
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / 'game/data'
            data.mkdir(parents=True)
            (data / 'System.json').write_text('{}', encoding='utf-8')
            (data / 'Map805.json').write_text(json.dumps(dict(events=[event])), encoding='utf-8')
            rows = [row for row in outputs('cube', root / 'game', root) if row.file == 'Map805.json']
        expected = [Position('Map805.json', 'Map805.json::ev9_p0:0#0', 'choice', '12', branch=0),
                    Position('Map805.json', 'Map805.json::ev9_p0:0#1', 'choice', 'Go', branch=1)]
        result = score(expected, rows, 'rpgmaker')
        self.assertEqual(result['metrics']['choice']['recall']['hits'], 2)
        self.assertEqual(result['structure']['branch']['hits'], 2)
        self.assertEqual(result['errors']['duplicates'], 0)

    def test_butterfly_dynamic_alias_is_scoped_to_reviewed_coordinates(self):
        # Redacted dialogue at real manifest lines. cSame changes by position.
        name = '4_min.rpy'
        labels = annotations('butterfly')[name]['dialogue']
        locations = [1086, 1087, 1116]
        self.assertTrue(set(locations) <= set(labels))
        lines = [''] * max(locations)
        for number in locations:
            lines[number - 1] = '    cSame "redacted"'
        files = {name: '\n'.join(lines).encode()}
        gold = list(script_literals(files, {name: {'dialogue': locations}}, sample='butterfly'))
        self.assertEqual([row.speaker_id for row in gold], ['Diya', None, 'Diya'])
        actual = [gold[0]._replace(speaker_id='cSame'), gold[1], gold[2]._replace(speaker_id=None)]
        result = score(gold, actual, 'renpy')
        self.assertEqual(result['metrics']['dialogue']['recall']['hits'], 3)
        actor = result['structure']['speaker_id']
        self.assertEqual((actor['total'], actor['wrong'], actor['unknown']), (2, 1, 1))

    def test_w3_real_offsets_event_zero_branch_zero_and_chest_page(self):
        # test_adapter_wolf_events records 14665, choice node 15082 and the
        # chest page range. Keep the public fragments and mask option text.
        labels = annotations('wolf')[SAMPLE_MAP]
        window = {'dialogue': [14665, 30982], 'choice': [15082]}
        for kind, offsets in window.items():
            self.assertTrue(set(offsets) <= set(labels[kind]))
        data = bytearray(31158)
        for offset, texts in [(14665, ['何か食べ']), (30982, ['ダンジョンのカギ']), (15082, ['X', 'X'])]:
            command = b'\x02f' + bytes(8) if offset == 15082 else b'\x01e' + bytes(4)
            command += bytes([len(texts)])
            for text in texts:
                encoded = text.encode() + b'\0'
                command += len(encoded).to_bytes(4, 'little') + encoded
            data[offset:offset + len(command)] = command
        expected = list(wolf_commands(SAMPLE_MAP, data, window))
        self.assertEqual([row.segment for row in expected], ['ev0_p0', 'ev12_p0', 'ev0_p0', 'ev0_p0'])
        self.assertEqual(expected[0].speaker_id, 'name:夕一')
        self.assertEqual([row.branch for row in expected[2:]], [0, 1])
        actual = []
        for row in expected:
            offset, parameter = row.address.split('#')
            entry = dict(file=SAMPLE_MAP, position=int(offset), text=row.text, kind=row.kind,
                         source=dict(event_id=12 if offset == '30982' else 0, page=0, parameter=int(parameter)))
            if offset == '14665':
                entry['speaker_id'] = 'name:夕一'
            if offset == '30982':
                entry['source']['page'] = 1
            if offset == '15082':
                entry['id'] = 'event:8#c' + parameter
                entry['source']['parameter'] = 1 - int(parameter)
            actual.append(_position(entry))
        result = score(expected, actual, 'wolf')
        self.assertEqual(result['metrics']['choice']['precision']['hits'], 2)
        self.assertEqual(result['structure']['speaker_id']['hits'], 1)
        self.assertEqual(result['structure']['segment']['wrong'], 1)
        self.assertEqual(result['structure']['branch']['wrong'], 2)

    def test_may_sky_preview_checks_independent_line_groups_and_bracketed_names(self):
        labels = annotations('may_sky')
        # The short excerpt uses the preview syntax and manifest start line.
        marker = chr(96)
        lines = [''] * (labels['start'] - 1) + ['*start']
        lines.extend(marker + text for text in ('[A]', 'one/', 'two\\', '[B]', 'two\\'))
        raw = '\n'.join(lines).encode()
        expected = list(preview_lines({'0.txt': raw}, labels))
        with TemporaryDirectory() as tmp:
            game = Path(tmp)
            (game / '0.txt').write_bytes(raw)
            rows = list(outputs('may_sky', game, game))
        self.assertEqual([row.segment for row in expected], ['57', '57', '60'])
        self.assertEqual([row.speaker_id for row in expected], ['name:A', 'name:A', 'name:B'])
        result = score(expected, rows, 'nscripter')
        self.assertEqual(result['structure']['segment']['hits'], 3)
        self.assertEqual(result['structure']['speaker_id']['hits'], 3)
        broken = {'rows': [dict(line=57, file='0.txt', text='one/', speaker='A'),
                           dict(line=58, file='0.txt', text='two\\', speaker='A')],
                  'segments': [dict(line=57, end_line=57), dict(line=58, end_line=58)]}
        result = score(expected[:2], preview_positions(broken), 'nscripter')
        self.assertEqual(result['structure']['segment']['wrong'], 1)
        self.assertEqual(result['metrics']['dialogue']['precision']['hits'], 2)

    def test_rgss_empty_continuation_and_branch_swap(self):
        # Direction 3 reproduction. Preserve the empty 401 between two lines.
        commands = [{'@code': code, '@parameters': [text]} for code, text in
                    [(101, ''), (401, 'A'), (401, ''), (401, 'B'), (102, ['Go', 'Go'])]]
        name = 'Map001.rvdata'
        expected = list(event_commands(name, 'ev1_p0', commands, annotations('witch')))
        self.assertEqual(expected[0].text, 'A\n\nB')
        base = dict(file=name, scene_id=name + '::ev1_p0')
        rows = [_position(dict(base, node=0, kind='dialogue', text='A\nB'))]
        for index in (0, 1):
            rows.append(_position(dict(base, node=4, id=f'4#c{index}', kind='choice', text='Go', branch=1 - index)))
        result = score(expected, rows, 'rpgmaker_rgss')
        self.assertEqual(result['errors']['line_join'], 1)
        self.assertEqual(result['structure']['segment']['wrong'], 1)
        self.assertEqual(result['structure']['branch']['wrong'], 2)
        self.assertEqual(result['errors']['missing'], 0)

    def test_nested_renpy_arms_do_not_credit_a_duplicate_or_cross_branch_join(self):
        raw = b'''label start:
    if route:
        menu:
            "12":
                "again"
            "Go":
                "again"
    "end"
'''
        labels = {'story.rpy': {'choice': [4, 6], 'narration': [5, 7, 8]}}
        expected = list(script_literals({'story.rpy': raw}, labels))
        _, second, left, right, end = expected
        self.assertIsNone(end.branch)
        self.assertEqual(left.branch, 'if route | "12"')
        self.assertEqual(right.branch, 'if route | "Go"')
        rows = [second, second, left, right._replace(branch=left.branch), end]
        result = score(expected, rows, 'renpy')
        self.assertEqual(result['metrics']['choice']['recall']['rate'], .5)
        self.assertEqual(result['structure']['branch']['wrong'], 1)
        self.assertEqual(result['structure']['branch']['missing'], 1)
        self.assertEqual(result['structure']['branch']['total'], 4)
        self.assertNotIn('route', str(result))
