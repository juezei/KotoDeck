"""End-to-end StringTable regression with generated UnityFS bundles and real UnityPy."""
import struct
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from adapters.unity.adapter import UnityAdapter
from core.common import load_json
from core.library.project import Project

_KEY = 37_830_025_216
_UNITY_VERSION = b'2021.3.0f1\0'


def _string(text):
    data = text.encode('utf-8')
    return struct.pack('<i', len(data)) + data + bytes(-len(data) % 4)


def _table(name, language, entries, *, script=(1, -115), smart=None, registry_version=2):
    # MonoBehaviour, LocalizationTable, TableEntryData, then SerializeReference registry.
    data = bytes(12) + b'\1\0\0\0' + struct.pack('<iq', *script)
    data += _string(name) + _string(language) + struct.pack('<iqii', 2, -111, 0, len(entries))
    for key, text in entries:
        data += struct.pack('<q', key) + _string(text)
        data += struct.pack('<iq', 1, 42) if key == smart else bytes(4)
    if registry_version == 1:
        return data + struct.pack('<i', 1) + b''.join(map(_string, ('Terminus', 'UnityEngine.DMAT', 'FAKE_ASM')))
    if smart is None:
        return data + struct.pack('<ii', 2, 0)
    typename = b''.join(map(_string, ('SmartFormatTag', 'UnityEngine.Localization.Metadata', 'Unity.Localization')))
    return data + struct.pack('<iiq', 2, 1, 42) + typename + struct.pack('<iiq', 0, 1, smart)


def _script(name, namespace='UnityEngine.Localization.Tables'):
    return _string(name) + bytes(20) + _string(name) + _string(namespace) + _string('Unity.Localization.dll')


def _asset_bundle(name):
    pointer = struct.pack('<iq', 0, 1)
    asset_info = struct.pack('<ii', 0, 1) + pointer
    return (_string('fixture') + struct.pack('<i', 1) + pointer + struct.pack('<i', 1)
            + _string(name) + asset_info + bytes(24) + _string('fixture') + bytes(20))


def _bundle(objects, external_files=('CAB-script', 'CAB-shared'), *, version=22):
    # One uncompressed UnityFS block with a SerializedFile. Neither the MonoBehaviour
    # nor the optional MonoScript has a type tree in the file.
    classes = list(dict.fromkeys(kind for kind, _, _ in objects))
    metadata = bytearray(_UNITY_VERSION + struct.pack('<i?i', 19, False, len(classes)))
    for kind in classes:
        metadata += struct.pack('<i?h', kind, False, -1) + bytes(32 if kind == 114 else 16)
    metadata += struct.pack('<i', len(objects))
    payload = bytearray()
    for kind, path_id, raw in objects:
        metadata += bytes(-len(metadata) % 4)
        offset_format = 'q' if version >= 22 else 'I'
        metadata += struct.pack('<q' + offset_format + 'Ii', path_id, len(payload), len(raw), classes.index(kind))
        payload += raw + bytes(-len(raw) % 8)
    metadata += struct.pack('<ii', 0, len(external_files))
    for name in external_files:
        metadata += bytes(21) + ('archive:/cab/' + name).encode('ascii') + b'\0'
    if version >= 20:
        metadata += bytes(4)  # no reference type tree definitions
    metadata += b'\0'  # user information
    offset = (48 if version >= 22 else 20) + len(metadata)
    offset += -offset % 16
    asset_size = offset + len(payload)
    if version >= 22:
        header = struct.pack('>IIII4xIQQQ', 0, 0, version, 0, len(metadata), asset_size, offset, 0)
    else:
        header = struct.pack('>IIII4x', len(metadata), asset_size, version, offset)
    asset = header + metadata + bytes(offset - len(header) - len(metadata)) + payload
    info = bytes(16) + struct.pack('>IIIHIQQI', 1, len(asset), len(asset), 0, 1, 0, len(asset), 4)
    info += b'CAB-tests\0'
    header = b'UnityFS\0' + struct.pack('>I', 6) + b'5.x.x\0' + _UNITY_VERSION
    size = len(header) + 20 + len(info) + len(asset)
    return header + struct.pack('>QIII', size, len(info), len(info), 64) + info + asset


class UnityRawStringTableTests(unittest.TestCase):
    def setUp(self):
        try:
            import UnityPy
        except ModuleNotFoundError as exc:
            if exc.name != 'UnityPy':
                raise
            self.skipTest('UnityPy unavailable in this source checkout')
        self.unity = UnityPy
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.game = self.root / 'game'
        self.bundles = self.game / 'Demo_Data' / 'StreamingAssets' / 'aa' / 'StandaloneWindows64'
        self.bundles.mkdir(parents=True)
        self.project = Project('fixture', projects_dir=self.root / 'projects')
        self.project.save_meta(engine='unity', game_dir=str(self.game))

    def write_bundle(self, filename, *objects, version=22):
        binary = _bundle(objects, version=version)
        loaded = self.unity.load(binary)
        self.assertEqual(len(loaded.objects), len(objects))
        for obj, (_, _, payload) in zip(loaded.objects, objects):
            self.assertIsNone(obj.serialized_type.node)
            self.assertEqual(obj.get_raw_data(), payload)
        (self.bundles / filename).write_bytes(binary)

    def extract(self):
        outcome = UnityAdapter().extract(self.project, str(self.game))
        self.assertTrue(outcome['unitypy_available'])
        audit = load_json(self.project.audit_path)
        return load_json(self.project.ui_path)['items'], audit['scan']['scan']

    def test_fallen_string_tables_pair_by_collection_and_64_bit_id(self):
        # One real CSV pair in a synthetic binary layout. Other entries are invented.
        collection = 'GameEvent_ChapterMissionData'
        self.write_bundle('localization-string-tables-english(en)_assets_all.bundle',
                          (114, 1, _table(collection + '_en', 'en', [
                              (_KEY, 'Tavern Rank {0} or higher'), (2, 'Help'), (4, 'Exit')], smart=_KEY)),
                          (142, 9, _asset_bundle(collection + '_en')))
        self.write_bundle('localization-string-tables-chinese(simplified)(zh-hans)_assets_all_a01f.bundle',
                          (114, 1, _table(collection + '_zh-Hans', 'zh-Hans', [
                              (4, '退出'), (3, '仅中文版'), (_KEY, '酒馆阶级{0}以上')], smart=_KEY)),
                          (142, 9, _asset_bundle(collection + '_zh-Hans')))
        rows, scan = self.extract()
        self.assertEqual([(row['text'], row['dst']) for row in rows], [
            ('Tavern Rank {0} or higher', '酒馆阶级{0}以上'), ('Help', ''), ('Exit', '退出')])
        self.assertEqual([row['node'] for row in rows], [[collection, str(key)] for key in (_KEY, 2, 4)])
        self.assertEqual(rows[0]['translation_source'], 'builtin')
        self.assertEqual((scan['raw_string_tables'], scan['unread_components'], scan['failed_files']), (2, 0, []))

    def test_resolved_monoscript_allows_renamed_bundle_and_version_17(self):
        self.write_bundle('renamed.bundle', (115, 10, _script('StringTable')),
                          (114, 1, _table('Menu', 'en', [(1, 'Start')], script=(0, 10), registry_version=1)),
                          version=17)
        rows, scan = self.extract()
        self.assertEqual([(row['text'], row['dst']) for row in rows], [('Start', '')])
        self.assertEqual((scan['raw_string_tables'], scan['failed_files']), (1, []))

    def test_other_components_are_rejected_even_with_plausible_payload(self):
        self.write_bundle('localization-string-tables-english(en)_assets_all.bundle',
                          (115, 10, _script('OtherComponent')),
                          (115, 11, _script('StringTable', namespace='Game.Tables')),
                          (114, 1, _table('NotATable_en', 'en', [(1, 'Do not extract')], script=(0, 10))),
                          (114, 2, _table('FakeTable_en', 'en', [(1, 'Do not extract either')], script=(0, 11))),
                          (114, 3, _table('AssetTable_en', 'en', [(1, 'a' * 32 + '[Sprite]')])))
        self.write_bundle('localization-string-tables-english(en)_assets_all_abc.bundle',
                          (114, 2, _table('Dependency_en', 'en', [(1, 'Only a dependency')])),
                          (142, 9, _asset_bundle('Menu_en')))
        self.write_bundle('localization-english(en)_assets_all.bundle',
                          (114, 1, _table('Another_en', 'en', [(1, 'No table bundle evidence')])))
        rows, scan = self.extract()
        self.assertEqual((rows, scan['raw_string_tables'], scan['unread_components']), ([], 0, 5))

    def test_corrupt_table_never_leaks_a_valid_prefix(self):
        valid = _table('Menu_en', 'en', [(1, 'Keep'), (2, 'Later')])
        length = valid.index(b'Later') - 4
        entry_count = valid.index(b'Keep') - 16
        cases = {
            'truncated tail': valid[:-1],
            'trailing bytes': valid + b'\0\0\0\0',
            'bad UTF-8': valid.replace(b'Later', b'\xffater'),
            'bad padding': valid.replace(b'Later\0', b'Later\x01'),
            'invalid length': valid[:length] + struct.pack('<i', 2**31 - 1) + valid[length + 4:],
            'invalid entry count': valid[:entry_count] + struct.pack('<i', -1) + valid[entry_count + 4:],
            'duplicate key': _table('Menu_en', 'en', [(1, 'Keep'), (1, 'Later')]),
            'wrong locale': _table('Menu_en', 'zh-Hans', [(1, 'Keep')]),
            'unknown metadata': _table('Menu_en', 'en', [(1, 'Keep')], smart=1).replace(
                b'SmartFormatTag', b'UnknownMetaTag'),
        }
        for name, bad in cases.items():
            with self.subTest(name=name):
                self.write_bundle('localization-string-tables-english(en)_assets_all.bundle',
                                  (114, 1, bad), (114, 2, _table('Other_en', 'en', [(2, 'Read this')])))
                rows, scan = self.extract()
                self.assertEqual([row['text'] for row in rows], ['Read this'])
                self.assertEqual((scan['raw_string_tables'], scan['unread_components']), (1, 1))
                self.assertEqual(scan['failed_files'][0]['stage'], 'MonoBehaviour')
                self.assertIn('StringTable raw data', scan['failed_files'][0]['reason'])


if __name__ == '__main__':
    unittest.main()
