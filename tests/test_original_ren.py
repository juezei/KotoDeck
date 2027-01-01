"""Offline original-script regressions. Samples are opt-in, isolated game-input copies."""
import sys
import unittest
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from adapters import get_adapter
from adapters.renpy.extractor import extract_renpy_game
from core.common import load_json, unique_source_texts
from core.project import Project
from tests.original_samples import original_sample


def _extract(script):
    return extract_renpy_game('', sources={'story.rpy': script.splitlines(keepends=True)})


class OriginalRenPy(unittest.TestCase):
    def test_centered_argument_needs_display_evidence_and_preserves_context(self):
        result = _extract('''label chapter(t):
    scene black with fade
    centered "{size=+18}[t]{/size}"
    return
label track(t):
    centered "[other]"
label start:
    "Before"
    call chapter("Act [number]") from _chapter_1
    call chapter(t="Epilogue")
    call chapter(dynamic)
    call chapter("Act " + player)
    call chapter("images/cover.png")
    call chapter("[only_variable]")
    call track("unused argument")
    "After"
''')
        entries = result['contexts']['scenes'][-1]['entries']
        self.assertEqual([e['text'] for e in entries], ['Before', 'Act [number]', 'Epilogue', 'After'])
        self.assertEqual([e['line'] for e in entries[1:3]], [9, 10])
        self.assertEqual(entries[0]['context_next_src'], 'After')
        self.assertEqual(entries[-1]['context_prev_src'], 'Before')
        self.assertEqual(entries[-1]['position_ordinal'], 2)

    def test_label_is_a_widget_only_in_screen_scope(self):
        result = _extract('''screen help():
    label "Shift+A"
    label "Key [key]" xalign 0.5
    label "[variable]"
    label "assets/icon.png"
    label "prefix" + suffix
    label _("Settings")
label start:
    "Go"
translate other strings:
    old "Settings"
    new "Paramètres"
''')
        self.assertEqual([r['text'] for r in result['ui']['items']], ['Shift+A', 'Key [key]', 'Settings'])

    def test_legacy_inbox_subjects_and_end_credits(self):
        result = _extract('''init python:
    def message(text):
        ui.text(text)
    def fake_message(subject, sender, body):
        ui.text(body)
    def render(record):
        ui.text(record[0].split("^")[0].strip("1234567890"))
label start:
    message "Hello %(player)s!"
    $ bbs[board].queue("Subject2", "Sender", (None, "hidden.png"))
    $ bbs[board].store("Followup^99", sender)
    $ messages.append(("Reply!", sender))
    $ bbs[board].store(variable, "Unused")
    $ bbs[board].store("images/splash.jpg", sender)
    $ bbs[board].queue("prefix" + str(n), sender)
    $ music.queue("secret", sender)
    $ write("unverified")
    python:
        # Keep physical positions in Python blocks.
        messages = [("Intro", sender), ("Reminder", sender)]
        bbs[board].stored = [("No access", sender)]
        messages += [("Late", sender)]
        fake_message("End", "Sender", "Farewell!")
        system_message("Saved!")
''')
        self.assertEqual(result['contexts']['scenes'][0]['entries'][0]['text'], 'Hello %(player)s!')
        items = result['ui']['items']
        self.assertCountEqual([e['text'] for e in items], [
            'Subject', 'Followup', 'Reply!', 'Intro', 'Reminder', 'No access', 'Late', 'End', 'Farewell!', 'Saved!',
        ])
        self.assertEqual(len({e['id'] for e in items}), len(items))
        self.assertEqual([e['line'] for e in items if e['text'] == 'No access'], [21])

    def test_no_mailbox_inference_from_an_arbitrary_queue(self):
        result = _extract('''init python:
    def message(text):
        ui.text(text)
label start:
    $ bbs[t].queue("Hidden subject", sender)
    $ messages.append(("Internal", "Sender"))
''')
        self.assertFalse(unique_source_texts(result['contexts'], result['ui']))


class OriginalRenPySamples(unittest.TestCase):
    def check_sample(self, key, positions, keys, minimum_hits):
        root = original_sample(key).resolve()
        if not (root / 'game/script.rpy').is_file():
            self.skipTest(f'missing {key} snapshot')
        tools = Path(__file__).resolve().parents[1] / '测试/官中对照试验/official_comparison'
        with patch.object(sys, 'path', [str(tools), *sys.path]):
            from gold_original_ren import read
        rows, paths = read({'id': key}, root)
        self.assertTrue(paths and all(p.is_file() and p.is_relative_to(root) for p in paths))
        self.assertTrue(all(r['dst'] == '' for r in rows))
        self.assertEqual(len(rows), positions)
        self.assertEqual(len({r['position'] for r in rows}), positions)
        expected = {r['src'] for r in rows}
        self.assertEqual(len(expected), keys)
        directory = self.enterContext(TemporaryDirectory())
        project = Project(key, projects_dir=directory)
        project.save_meta(engine='renpy', game_dir=str(root))
        get_adapter('renpy').extract(project, str(root))
        found = set(project.extracted_sources())
        self.assertGreaterEqual(len(expected & found), minimum_hits)
        return rows, found, project

    def test_scarlet_041(self):
        rows, found, _ = self.check_sample('scarlet-041', 27697, 21848, 21739)
        for group in ('screen', 'prompt', 'strings'):
            self.assertEqual(sum(r['src'] not in found for r in rows if r['reference_group'] == group), 0)

    def test_charlie(self):
        rows, _, project = self.check_sample('charlie', 389, 363, 358)
        chapters = {r['api_position']: r['src'] for r in rows if r['reference_group'] == 'chapter'}
        self.assertEqual(len(chapters), 10)
        entries = [e for scene in load_json(project.contexts_path)['scenes'] for e in scene['entries']]
        self.assertEqual(sum(e['type'] == 'narration' and chapters.get(e['line']) == e['text'] for e in entries), 10)

    def test_digital(self):
        rows, _, project = self.check_sample('digital', 414, 383, 379)
        items = load_json(project.ui_path)['items']
        subjects = Counter((e['file'], e['line'], e['text']) for e in items if e['type'] == 'mail_subject')
        expected = Counter((r['file'], r['api_position'], r['src']) for r in rows if r['reference_group'] == 'subject')
        self.assertEqual(sum(subjects.values()), 141)
        self.assertTrue(subjects == expected, 'mailbox subject text or position changed')
        entries = [e for scene in load_json(project.contexts_path)['scenes'] for e in scene['entries']]
        self.assertEqual(Counter(e['command'] for e in entries), {'message': 141, 'last_message': 1})
        self.assertEqual(sum('%(' in e['text'] for e in entries), 26)
