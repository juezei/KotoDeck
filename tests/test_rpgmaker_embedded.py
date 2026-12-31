"""Plain RPG Maker databases and data-plugin dialogue in NW.js containers."""
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

from adapters import get_adapter
from adapters.rpgmaker.events import visible_message
from adapters.rpgmaker.tables import _embedded
from core.common import load_json
from core.project import Project


def fixture():
    event = dict(id=5, list=[dict(code=101, parameters=['', 0, 0, 2, 'Ann']),
                             dict(code=401, parameters=['Good day']), dict(code=401, parameters=['Please wait'])])
    script = r'''class Chat { constructor(sSpeaker, sMessage1, sMessage2, image) {} }
messages[5] = new Chat('Ann', 'Wait, please!', 'I\'ll come.', 'picture.jpg');
messages.push(new Chat('Alex', 'Come here.', '', 'sound.ogg'));
messages[7] = new Chat('Ann', func('Ignored text'), '', '');
'''
    resources = {
        'System.json': json.dumps(dict(advanced={}, gameTitle='My game', terms={})),
        'Actors.json': json.dumps([None, dict(id=1, name='Ann')]),
        'CommonEvents.json': json.dumps([None, event]),
        'plugins.js': 'var $plugins = [{"name":"demo_Data","status":true}];',
        'demo_Data.js': script,
    }
    index = bytearray(b'MZ.enigma1')
    payload = bytearray()
    for name, content in resources.items():
        data = content.encode()
        index.extend(struct.pack('<Q', 4 if name.endswith('_Data.js') else 3))
        index.extend(name.encode('utf-16-le') + b'\0\0\x02\0\0')
        index.extend(struct.pack('<Q31xQQ', len(data), len(payload), len(data)))
        payload.extend(data)
    return bytes(index + payload)


class EmbeddedDatabaseTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.game = root / 'game'
        self.game.mkdir()
        (self.game / 'package.json').write_text('{"name":"rmmz-game"}')
        self.project = Project('game', projects_dir=root / 'projects')
        self.project.save_meta(engine='generic', game_dir=str(self.game))

    def test_generic_import_uses_embedded_database_without_loose_files(self):
        exe = self.game / 'Game.exe'
        exe.write_bytes(fixture())
        result = get_adapter('generic').extract(self.project, str(self.game))
        self.assertTrue(result['sealed'])
        self.assertEqual(exe.read_bytes(), fixture())
        self.assertEqual(len(list(self.game.iterdir())), 2)
        scenes = load_json(self.project.contexts_path)['scenes']
        rows = {row['text']: row for scene in scenes for row in scene['entries']}
        self.assertEqual(set(rows), {'Good day\nPlease wait', 'Good day', 'Please wait', 'Wait, please!',
                                     "I'll come.", 'Come here.'})
        self.assertEqual(rows['Please wait']['speaker'], 'Ann')
        self.assertEqual(rows['Come here.']['speaker'], 'Alex')
        self.assertEqual(rows["I'll come."]['speaker_id'], 'actor_1')

    def test_truncated_executable_does_not_publish_partial_database(self):
        (self.game / 'Game.exe').write_bytes(fixture()[:-10])
        get_adapter('generic').extract(self.project, str(self.game))
        self.assertFalse(list(self.project.extracted_sources()))

    def test_nested_locale_arrays_and_visible_messages(self):
        actors = {}
        record = {'id': 7, 'name': 'Alice', 'name_Locs': [{'name': 'cn', 'str': '小爱'}]}
        self.assertEqual(list(_embedded(record, actors)), [(('name_Locs',), 'Alice', '小爱')])
        self.assertEqual(actors, {7: '小爱'})
        other = {'jp': '行こう', 'trnDatas': [{'locName': 'en', 'value': 'Go'}, {'locName': 'cn', 'value': '走吧'}]}
        self.assertEqual(list(_embedded(other, None)), [(('trnDatas',), '行こう', '走吧')])
        self.assertTrue(visible_message(r'\pop[3]\C[18]【302】\.\^'))
        self.assertTrue(visible_message(r'\TRN[45]「……！」'))
        self.assertFalse(visible_message(r'\w[120]\!\^'))
