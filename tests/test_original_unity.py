"""Static Unity scene text without a localization table or captured dictionary."""
from collections import Counter
import importlib.util
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from adapters.unity.adapter import UnityAdapter
from adapters.unity.assets import _extract_unity_text_assets
from core.common import load_json, tokens
from core.library.project import Project
from tests.original_samples import original_sample


def _string(text):
    data = text.encode('utf-8')
    return struct.pack('<i', len(data)) + data + bytes(-len(data) % 4)


def _script(path_id, namespace, cls, assembly):
    script = SimpleNamespace(m_Namespace=namespace, m_ClassName=cls, m_AssemblyName=assembly)
    return SimpleNamespace(path_id=path_id, type=SimpleNamespace(name='MonoScript'),
                           byte_size=96, read=lambda: script)


def _component(path_id, script, payload, signature, *, external='globalgamemanagers.assets', tree=None):
    ptr = SimpleNamespace(m_FileID=1, m_PathID=script)
    assets = SimpleNamespace(externals=[SimpleNamespace(path=external)], header=SimpleNamespace(endian='<'))
    raw = struct.pack('<iqIiq', 0, 1, 1, 1, script) + _string('') + payload
    return SimpleNamespace(
        path_id=path_id, type=SimpleNamespace(name='MonoBehaviour'), assets_file=assets,
        serialized_type=SimpleNamespace(node=tree, old_type_hash=bytes.fromhex(signature)),
        byte_size=len(raw), get_raw_data=lambda: raw, read_typetree=lambda: tree or {},
        parse_monobehaviour_head=lambda: SimpleNamespace(m_Script=ptr),
    )


class SceneTextTests(unittest.TestCase):
    def extract(self, files):
        root = Path(self.enterContext(TemporaryDirectory()))
        data = root / 'Demo_Data'
        data.mkdir()
        files['globalgamemanagers.assets'] = [
            _script(3, 'UnityEngine.UI', 'Text', 'UnityEngine.UI.dll'),
            _script(4, 'TMPro', 'TextMeshProUGUI', 'Unity.TextMeshPro.dll'),
            _script(5, 'UnityEngine.UI', 'Text', 'Other.dll'),
            _script(6, '', 'DialogueInteractions', 'Assembly-CSharp.dll'),
        ]
        for name in files:
            (data / name).touch()

        def load(stream):
            return SimpleNamespace(objects=files[Path(stream.name).name])

        items = []
        result = _extract_unity_text_assets(root, items, set(), unitypy_module=SimpleNamespace(load=load))
        return items, result['scan']

    def test_stripped_labels_keep_positions_and_tokens(self):
        value = '<b>{count}</b>\nLoad [player] %s'
        ui = _component(11, 3, bytes(112) + _string(value), '699619b86d9359741a4f58540298c80b')
        tmp = _component(12, 4, bytes(36) + _string(value) + bytes(552), '3b760e6526e13f7504f59e210145899a')
        rows, scan = self.extract({'level0': [ui, tmp], 'level1': [ui]})
        self.assertEqual([row['text'] for row in rows], [value] * 3)
        self.assertEqual(len(tokens(rows[0]['text'], 'unity')), 5)
        self.assertEqual(len({(r['file'], *r['node']) for r in rows}), 3)
        self.assertEqual(scan['failed_files'], [])

    def test_known_schema_and_builtin_mesh_ignore_non_text_and_unbound_scripts(self):
        labels = ['Go', '42:03', '<b>{name}</b>', 'Assets/icon.png', 'New Text (TMP)', '\x01bad']
        objects = [_component(i, 4, b'', '', tree={'m_text': label, 'm_Name': 'Metadata'})
                   for i, label in enumerate(labels, 1)]
        objects.append(SimpleNamespace(type=SimpleNamespace(name='TextMesh'), path_id=9, byte_size=96,
                                       read=lambda: SimpleNamespace(m_Text='看板')))
        objects.append(_component(10, 5, b'', '', tree={'m_Text': 'Wrong assembly'}))
        objects.append(_component(11, 3, b'', '', external='other.assets', tree={'m_Text': 'Wrong file'}))
        rows, scan = self.extract({'level4': objects, 'resources.assets': objects[:1]})
        self.assertEqual([row['text'] for row in rows], ['Go', '看板'])
        self.assertEqual(scan['failed_files'], [])

    def test_stripped_dialogue_requires_complete_layout_and_bound_target(self):
        message = bytes(36) + _string('Hello {player}!')
        body = message + struct.pack('<iq', 0, 99)
        signature = '36b104bf468bd69af66bcdc1e07c0392'
        rows, scan = self.extract({'level1': [
            _component(1, 6, body, '00' * 16),
            _component(2, 6, body[:-1], signature),
            _component(3, 6, body + bytes(4), signature),
            _component(4, 6, message + bytes(12), signature),
            _component(5, 6, body, signature),
        ]})
        self.assertEqual([(r['node'], r['kind'], r['text']) for r in rows],
                         [([5, 'dialogue'], 'dialogue', 'Hello {player}!')])
        self.assertEqual(scan['unread_components'], 3)


class OriginalUnitySamples(unittest.TestCase):
    def check_sample(self, game, count, unique, files):
        root = original_sample(game)
        if importlib.util.find_spec('UnityPy') is None:
            self.skipTest('需要 UnityPy')
        from 测试.官中对照试验.official_comparison.gold_original_unity import read

        rows, paths = read({'id': game}, root)
        self.assertEqual(len(set(paths)), files)
        self.assertEqual((len(rows), len({r['position'] for r in rows}), len({r['src'] for r in rows})),
                         (count, count, unique))
        temp = self.enterContext(TemporaryDirectory())
        project = Project(game, projects_dir=Path(temp) / 'projects')
        project.save_meta(engine='unity', game_dir=str(root))
        UnityAdapter().extract(project, str(root))
        items = load_json(project.ui_path)['items']
        expected = Counter((r['position'], r['src'], r['kind'], r['dst']) for r in rows)
        actual = Counter()
        for item in items:
            self.assertEqual(item['origin'], 'static')
            obj_id, field = item['node']
            cls = {'Text': 'UnityEngine.UI.Text', 'TextMeshProUGUI': 'TMPro.TextMeshProUGUI'}.get(
                item['asset'], item['asset'])
            position = f"{item['file']}#{obj_id}/{cls}.{field}"
            actual[position, item['text'], item['kind'], item['dst']] += 1
        self.assertEqual(actual, expected)
        self.assertEqual(project.stats()['total_unique'], unique)

    def test_untrust(self):
        self.check_sample('untrust', 71, 58, 6)

    def test_karlson(self):
        self.check_sample('karlson', 59, 51, 14)
