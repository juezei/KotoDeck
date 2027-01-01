"""Additive regressions for the original-language Ren'Py closeout."""
from collections import Counter
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from adapters import get_adapter
from adapters.renpy.extractor import extract_renpy_game
from core.common import load_json, save_json, unique_source_texts
from core.project import Project
from tests.original_samples import original_sample


class VisibleConstantsTests(unittest.TestCase):
    def extract(self, script):
        return extract_renpy_game('', sources={'story.rpy': script.splitlines(keepends=True)})

    def test_names_are_translation_sources_without_resolving_dynamic_expressions(self):
        result = self.extract('''define a = Character("Alice")
define alias = a
define b = Character(_("Bea"), color="#ffffff")
define c = Character(name="Carol")
define d = Character(
    "Dora", color="#000000")
define dynamic = Character("actor_name", dynamic=True)
define opaque = Character("opaque_name", dynamic=flag)
define reference = DynamicCharacter("other_name")
define interpolated = Character("[player]")
define computed = Character("Prefix" + player)
define resource = Character("images/face.png")
define kwargs = Character("not_proven", **options)
label start:
    a "Hello there"
''')
        names = [e for e in result['ui']['items'] if e['type'] == 'character_name']
        self.assertEqual([e['text'] for e in names], ['Alice', 'Bea', 'Carol', 'Dora'])
        self.assertEqual([e['line'] for e in names], [1, 3, 4, 5])
        self.assertEqual(result['glossary'][0]['aliases'], ['alias'])
        entry = result['contexts']['scenes'][0]['entries'][0]
        self.assertEqual((entry['speaker_var'], entry['speaker'], entry['id']), ('a', 'Alice', 'story.rpy:15'))

    def test_mailbox_data_requires_its_renderer_and_excludes_payload_and_credentials(self):
        result = self.extract('''init python:
    def message(text):
        ui.text(text)
    def fake_message(title, sender, text):
        ui.text(text)
    def make_window(name):
        ui.text(name)
    def render(record):
        ui.text(record[0].split("^")[0].strip("1234567890"))
        ui.text(record[1])
        ui.text("Attachment: " + current_label[2][1])
        ui.text(SONGS[current_song][0])
        for i in notepad[notepad_screen]:
            ui.text(i)
        name = BBS_NAMES[open_bbs]
    BBS_NAMES = {BOARD: "Boardname"}
    SONGS = {TRACK: ("Title", "Composer")}
    notepad = {"Phone #s": [], "Passwords": []}
    messages = [("Subject2", "Sender", ("internal_payload", "Visible attachment"))]
    secret = "credential"
label start:
    $ bbs[BOARD].queue("Next^99", "Writer", ("payload_key", "Readable attachment"))
    $ fake_message("Final", "Narrator", "First" + player + "CONCLUSION")
    $ notepad["Phone #s"].append("Board phone")
''')
        texts = set(unique_source_texts(result['contexts'], result['ui']))
        self.assertTrue({'Boardname', 'Title', 'Composer', 'Phone #s', 'Passwords', 'Subject', 'Sender',
                         'Visible attachment', 'Next', 'Writer', 'Readable attachment', 'Final', 'Narrator',
                         'First', 'CONCLUSION', 'Board phone'} <= texts)
        self.assertFalse({'internal_payload', 'payload_key', 'credential'} & texts)
        self.assertEqual(sum(e['text'] == 'First' for e in result['ui']['items']), 1)
        self.assertEqual(len({e['id'] for e in result['ui']['items']}), len(result['ui']['items']))

    def test_character_cards_survive_reextraction_with_manual_fields(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            game = root / 'game'
            game.mkdir()
            (game / 'script.rpy').write_text('''define a = Character("Alice")
define friend = a
label start:
    friend "Hello there"
''', encoding='utf-8')
            project = Project('names', projects_dir=root / 'projects')
            project.save_meta(engine='renpy', game_dir=str(root))
            adapter = get_adapter('renpy')
            adapter.extract(project, str(root))
            [card] = load_json(project.glossary_path)
            edits = dict(zh='爱丽丝', note='手工备注', style='温和', relations='同伴',
                         manual_aliases=['custom'], custom={'keep': True})
            card.update(edits)
            save_json(project.glossary_path, [card])
            before = load_json(project.contexts_path)['scenes']
            for _ in range(2):
                adapter.extract(project, str(root))
                [saved] = load_json(project.glossary_path)
                self.assertEqual(saved['speaker_id'], card['speaker_id'])
                self.assertEqual({k: saved[k] for k in edits}, edits)
                self.assertEqual(load_json(project.contexts_path)['scenes'], before)
                self.assertIn('Alice', project.extracted_sources())


class VisibleConstantSamples(unittest.TestCase):
    def test_frozen_denominators_and_appended_visible_positions(self):
        tools = Path(__file__).resolve().parents[1] / '测试/官中对照试验/official_comparison'
        with patch.object(sys, 'path', [str(tools), *sys.path]):
            from gold_original_ren import read, read_visible_constants
        for key, hits, names in [('scarlet-041', 21812, 79), ('charlie', 362, 4), ('digital', 380, 0)]:
            with self.subTest(key=key), TemporaryDirectory() as folder:
                root = original_sample(key)
                rows, _ = read({'id': key}, root)
                project = Project(key, projects_dir=folder)
                project.save_meta(engine='renpy', game_dir=str(root))
                get_adapter('renpy').extract(project, str(root))
                found = set(project.extracted_sources())
                self.assertEqual(len({r['src'] for r in rows} & found), hits)
                character_rows = [r for r in rows if r['reference_group'] == 'character']
                self.assertEqual(len(character_rows), names)
                self.assertTrue(all(r['src'] in found for r in character_rows))
                self.assertTrue(all(r['src'] in found for r in rows if r['reference_group'] in ('screen', 'chapter')))
                extra, _ = read_visible_constants({'id': key}, root)
                if key == 'digital':
                    self.assertEqual((len(extra), len({r['src'] for r in extra})), (207, 103))
                    self.assertTrue(all(r['src'] in found for r in extra))
                    counts = Counter(r['reference_group'] for r in extra)
                    self.assertTrue({'sender', 'attachment', 'board', 'song', 'notepad', 'interface_fragment'} <= counts.keys())
                else:
                    self.assertFalse(extra)
