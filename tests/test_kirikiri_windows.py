"""K1 static annotations, by source location. No script text is stored in the repo."""
from collections import Counter
import os
from pathlib import Path
import re
import unittest

from adapters.kirikiri.decoding import decode_script
from adapters.kirikiri.resources import read_scripts
from scripts.audit_kirikiri import rates, snapshot


# Source review: spoken lines following a named ＜…＞ cue. The opening quotation
# on ichi:13 has no character cue. Each [l] / [p] ends a display segment.
_DIALOGUE = {
    'scenario/pro.ks': {151, 160, 169, 175, 188, 194, 200, 209, 215},
    'scenario/ichi.ks': {
        141, 153, 159, 165, 189, 247, 260, 275, 281, 287, 297, 308, 314, 320, 335, 341,
        347, 357, 372, 383, 390, 431, 441, 456, 469, 506, 516, 527, 538, 544, 550,
    },
    'scenario/last.ks': {
        59, 69, 79, 85, 108, 117, 126, 139, 145, 151, 170, 180, 186, 195, 201, 211, 221,
        227, 233, 239, 249, 258, 267, 276, 289, 295, 304, 356, 389, 401, 407, 419, 429,
        439, 454, 464, 482, 492, 547,
    },
}
_BUTTONS = {
    'scenario/first.ks': [99, 107, 113, 120],
    'scenario/extra.ks': [15, 19, 23, 27],
    'scenario/gallery.ks': [84],
    'scenario/setting.ks': [9, 14, 25, 29, 33, 49, 53, 57, 72, 76, 80, 95, 99, 103, 118,
                            122, 126, 141, 145, 149, 164, 168, 172, 187, 191, 195, 210, 214],
}


def _expected(source):
    for window in source.values():
        file = window['file']
        for number, raw in window['lines'].items():
            line = int(number)
            if file in _BUTTONS:
                if line in _BUTTONS[file]:
                    yield file, line, 'ui', re.search(r'hint="([^"]+)"', raw)[1]
                continue
            if not raw.startswith('[wrap ') or raw.startswith('[wrap text="＜'):
                continue
            kind = 'dialogue' if line in _DIALOGUE[file] else 'narration'
            for part in re.split(r'\[[lp]\]', raw):
                # ichi:141 includes an image change between two clicks.
                text = re.sub(r'\[[^\]]+\]', '', part).rstrip('\\').strip()
                if text:
                    yield file, line, kind, text


def _positions(rows):
    return Counter((file, line, kind, ' '.join(text.split())) for file, line, kind, text in rows)


class TrueRemembranceWindows(unittest.TestCase):
    def test_k1_opening_chapter_finale_and_all_button_hints(self):
        root = Path(os.getenv('KOTODECK_REAL_SAMPLES', 'D:/download/KotoDeck测试'))
        game = root / 'kirikiri-true-remembrance/game'
        if not (game / 'true.exe').is_file():
            self.skipTest('需要 True Remembrance 隔离样本')
        evidence, rows = snapshot(game, ['opening:scenario/pro.ks:1-270', 'middle:scenario/ichi.ks:1-550',
                                         'branch:scenario/last.ks:1-550'], 42, 'auto')
        self.assertEqual(evidence['summary']['source_sha256'],
                         'ed63e6423454532cbd1f2fd1f6535ab0d7a70cfc36460f7ae3dcdcf077144d2b')
        scripts, _, _ = read_scripts(str(game))
        expected = list(_expected(evidence['source']))
        for script in scripts:
            file = script['path']
            if file in _BUTTONS:
                lines = decode_script(script['data'], 'auto')[0].splitlines()
                expected.extend(_expected({'ui': dict(file=file, lines=dict(enumerate(lines, 1)))}))
        targets = _positions(expected)
        outputs = _positions((r['file'], r['line'], r['type'], r['text']) for r in rows
                             if r['type'] == 'ui' or (r['file'] in _DIALOGUE and r['line'] <= 550))
        hits = targets & outputs
        for population in (outputs, targets):
            metrics = rates([(key[2], i < hits[key]) for key, count in population.items() for i in range(count)])
            for kind, total in [('dialogue', 127), ('narration', 224), ('ui', 37), ('overall', 388)]:
                self.assertEqual(metrics[kind], dict(hits=total, total=total, rate=1.0))
            self.assertIsNone(metrics['choice']['rate'])
