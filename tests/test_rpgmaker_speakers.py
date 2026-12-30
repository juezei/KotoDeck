"""RPG Maker speaker identity through Show Text, snapshot annotation and filtering."""
from unittest import TestCase

from adapters.rpgmaker.adapter import _extract_event_list
from adapters.rpgmaker.speakers import EventSpeakers
from core.library.text_structure import annotate
from server.workbench_scenes import matching_scene_entries


class RpgMakerSpeakerTests(TestCase):
    def setUp(self):
        self.speakers = EventSpeakers([
            None, {'id': 1, 'name': 'リン'}, {'id': 2, 'name': 'リン'}, {'id': 3, 'name': 'サラ'},
        ])

    def extract(self, *messages):
        scene = dict(file='Map002.json', scene_id='Map002.json::ev3_p0', entries=[])
        commands = []
        for speaker, text in messages:
            commands.append(dict(code=101, parameters=['', 0, 0, 2, speaker]))
            commands.extend(dict(code=401, parameters=[line]) for line in text.splitlines())
        _extract_event_list(commands, scene['scene_id'], scene['entries'], speakers=self.speakers)
        annotate({'scenes': [scene]}, {}, {}, 'sample')
        return scene['entries']

    def test_numbered_headers_preserve_distinct_ids_for_same_name(self):
        first = r'\N[1]「最初」'
        second = r'\n[2]' + '\n「次」'
        entries = self.extract(('', first), ('リン', second))
        for actor_id, text in [('actor_1', first), ('actor_2', second)]:
            rows = matching_scene_entries(entries, 'rpgmaker', speaker_id=actor_id)
            self.assertEqual([row['text'] for _, row, _ in rows], [text])
        self.assertEqual([row['speaker'] for row in entries], ['リン', 'リン'])
        self.assertEqual([row['speaker_raw'] for row in entries], [r'\N[1]', r'\n[2]'])
        self.assertEqual([row['dialogue_text'] for row in entries], ['「最初」', '「次」'])
        self.assertEqual(entries[0]['context_speaker'], '旁白')

    def test_name_only_uses_actor_id_only_for_unique_name(self):
        entries = self.extract(('', 'リン「こんにちは」'), ('リン', 'おはよう'), ('', 'サラ「またね」'))
        self.assertEqual([row['speaker_id'] for row in entries], ['name:リン', 'name:リン', 'actor_3'])
        self.assertEqual(self.speakers.extra_cards({}), [])

    def test_mz_speaker_escape_keeps_original_context_and_conflicting_header(self):
        text = r'\N[1]「違う人」'
        row, = self.extract((r'\N[2]', text))
        self.assertEqual((row['speaker'], row['speaker_id']), ('リン', 'actor_2'))
        self.assertEqual((row['speaker_raw'], row['context_speaker']), (r'\N[2]', r'\N[2]'))
        self.assertEqual(row['text'], text)
        self.assertNotIn('dialogue_text', row)

    def test_missing_actor_and_conflicting_name_do_not_claim_header(self):
        missing, conflict = self.extract(('', r'\N[9]「不明」'), ('サラ', r'\N[2]「別人」'))
        self.assertIsNone(missing['speaker_id'])
        self.assertEqual(conflict['speaker_id'], 'actor_3')
        for row in (missing, conflict):
            self.assertNotIn('dialogue_text', row)
