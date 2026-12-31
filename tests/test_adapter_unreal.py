"""UE5 Game.locres and IoStore bounds through the Generic adapter."""
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

from adapters import get_adapter
from adapters.generic.unreal_text import localized_strings
from core.common import load_json
from core.project import Project


def locres(text, checksum=7):
    def string(value):
        data = value.encode() + b'\0'
        return struct.pack('<i', len(data)) + data

    magic = bytes.fromhex('0e147475674a03fc4a15909dc3377f1b03')
    keys = struct.pack('<II', 1, 0) + string('Menu') + struct.pack('<II', 1, 0) + string('start')
    keys += struct.pack('<II', checksum, 0)
    pool = struct.pack('<I', 1) + string(text) + struct.pack('<I', 1)
    return magic + struct.pack('<QI', len(magic) + 12 + len(keys), 1) + keys + pool


class UnrealTextTests(unittest.TestCase):
    def test_loose_language_pair_requires_matching_source_checksum(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        game = root / 'game'
        folder = game / 'Content/Localization/Game'
        for lang, text, checksum in [('en', 'Start game', 7), ('zh-CN', '旧版', 8), ('zh-TW', '開始遊戲', 7)]:
            (folder / lang).mkdir(parents=True)
            (folder / lang / 'Game.locres').write_bytes(locres(text, checksum))
        (game / 'Content/Paks').mkdir()
        (game / 'Content/Paks/bad.pak').write_bytes(bytes(6))
        project = Project('ue', projects_dir=root / 'projects')
        project.save_meta(game_dir=str(game), engine='generic')
        result = get_adapter('generic').extract(project, str(game))
        self.assertTrue(result['sealed'])
        rows = load_json(project.ui_path)['items']
        self.assertEqual([(r['text'], r['dst']) for r in rows], [('Start game', '開始遊戲')])
        self.assertIn('Content/Paks/bad.pak', [r['file'] for r in load_json(project.audit_path)['failed_files']])

    def test_invalid_locres_refcount_and_truncation(self):
        data = locres('Exit')
        for damaged in (data[:-1], data[:-4] + bytes(4), data + b'x'):
            with self.assertRaises(ValueError):
                localized_strings(damaged)
