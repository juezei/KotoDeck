"""Offline annotations for the reported excerpts, independent of extractor output.

The two Japanese excerpts include the report's ellipses. Script containers and
coordinates are local to this replay, not complete game files or line numbers.
"""
from collections import Counter
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from adapters import get_adapter
from core.common import load_json
from core.project import Project
from scripts.audit_kirikiri import rates


def score_window(expected, extracted):
    """Compare all positions in an isolated source window, consuming each match once."""
    targets = Counter(expected)
    output = Counter((e['file'], e['position'], e['kind'], e['text']) for e in extracted)
    hits = targets & output

    def metric(population):
        return rates([(key[2], index < hits[key]) for key, count in population.items() for index in range(count)])

    return metric(output), metric(targets)


class TextWindowAudit(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))

    def replay(self, engine, files, targets):
        directory = self.root / engine
        for name, content in files.items():
            path = directory / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding='utf-8')
        project = Project(engine, projects_dir=self.root / 'projects')
        project.save_meta(engine=engine, game_dir=str(directory))
        get_adapter(engine).extract(project, str(directory))
        entries = [e for scene in load_json(project.contexts_path)['scenes'] for e in scene['entries']]
        # Include misclassified UI output from the same source, exclude unrelated system files.
        entries.extend(e for e in load_json(project.ui_path)['items'] if e['file'] in {t[0] for t in targets})
        precision, recall = score_window(targets, entries)
        for metric in (precision, recall):
            self.assertEqual(metric['overall'], dict(hits=len(targets), total=len(targets), rate=1.0))
            self.assertIsNone(metric['choice']['rate'])

    def test_charlie_narration(self):
        # desktop/tests/unit/runtimeObservations.test.ts, The Charlie’s Trial.
        script = '''label start:
    "Charlie's parents' house always smelled of reheated coffee and machine oil."
    "Charlie always said no, and always ended up saying yes."
'''
        self.replay('renpy', {'game/script.rpy': script}, [
            ('script.rpy', 2, 'narration', "Charlie's parents' house always smelled of reheated coffee and machine oil."),
            ('script.rpy', 3, 'narration', 'Charlie always said no, and always ended up saying yes.'),
        ])

    def test_cultivator_signed_message(self):
        # v0.20.23 report #164, カルティベーター.
        commands = [dict(code=101, parameters=['', 0, 0, 2]), dict(code=401, parameters=['アルロ「柚月。…」'])]
        self.replay('rpgmaker', {
            'data/System.json': '{}',
            'data/Actors.json': '[null, {"id":1,"name":"アルロ"}]',
            'data/Map002.json': json.dumps({'events': [dict(id=1, pages=[{'list': commands}])]}),
        }, [('Map002.json', 0, 'dialogue', 'アルロ「柚月。…」')])

    def test_home_speaker_tag(self):
        # v0.20.23 report #165, HOME.
        self.replay('tyrano', {
            'data/scenario/start.ks': '[chara_new name="nagi" jname="凪"]\n*start\n[凪]「そういえば…」[p]\n',
        }, [('start.ks', 3, 'dialogue', '[凪]「そういえば…」')])

    def test_extra_duplicate_wrong_kind_and_missing_position(self):
        line = '[凪]「そういえば…」'
        target = [('start.ks', n, 'dialogue', line) for n in [3, 4, 5]]
        correct = dict(file='start.ks', position=3, text=line, kind='dialogue')
        precision, recall = score_window(target, [correct, correct, dict(correct, position=4, kind='narration')])
        self.assertEqual(precision['dialogue']['rate'], 1 / 2)
        self.assertEqual(precision['narration']['rate'], 0)
        self.assertEqual(recall['dialogue']['rate'], 1 / 3)
        self.assertIsNone(recall['narration']['rate'])
