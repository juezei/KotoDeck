"""Offline file-level lifecycle tests. These fixtures do not run a game executable."""
import hashlib
import json
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import patch

from adapters import detect_adapter, get_adapter
from core import project
from core.common import load_json, unique_source_texts
from server.project_helpers import import_any_dict

SRC, DST = 'Welcome home!', '欢迎回家！'
GAMES = {
    'renpy': {'game/script.rpy': f'label start:\n    "{SRC}"\n'},
    'rpgmaker': {'data/System.json': json.dumps({'gameTitle': SRC}),
                 'js/plugins.js': '\ufeffvar $plugins = [\r\n{"name":"Other","parameters":{}}\r\n];\r\n'},
    'tyrano': {'index.html': '<html><body>Sample</body></html>', 'tyrano/tyrano.js': '',
               'data/scenario/start.ks': f'*start\n{SRC}[p]\n'},
    'unity': {'Demo_Data/globalgamemanagers': '', 'ManualTransFile.json': json.dumps({SRC: DST}),
              'BepInEx/config/AutoTranslatorConfig.ini': '; preserve this comment\r\n[Service]\r\nEndpoint=GoogleTranslate\r\n'},
    'generic': {'notes.txt': 'No loader'},
}


def manifest(root):
    return {p.relative_to(root): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob('*') if p.is_file()}


class EngineMatrix(unittest.TestCase):
    def test_roundtrip(self):
        for engine, layout in [('renpy', ''), ('rpgmaker', 'www'), ('rpgmaker', ''),
                               ('tyrano', ''), ('unity', ''), ('generic', '')]:
            with self.subTest(engine=engine, layout=layout), tempfile.TemporaryDirectory() as tmp:
                with patch.object(project, 'PROJECTS_DIR', str(Path(tmp) / 'projects')):
                    self.roundtrip(Path(tmp), engine, layout)

    def roundtrip(self, tmp, engine, layout):
        game = tmp / 'テスト'
        for rel, text in GAMES[engine].items():
            path = game / layout / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            if layout == 'www' and rel == 'js/plugins.js':
                text = text.replace('\r\n];', ',];')
            path.write_bytes(text.encode())
        before = manifest(game)
        proj = project.Project('matrix')
        proj.save_meta(engine=engine, game_dir=str(game))
        adapter = detect_adapter(str(game))
        if engine == 'generic':
            self.assertIsNone(adapter)
            adapter = get_adapter(engine)
            self.assertTrue(adapter.install_hook(proj, str(game))['skipped'])
            self.assertTrue(adapter.uninstall_hook(proj, str(game))['skipped'])
            self.assertEqual(before, manifest(game))
            return
        self.assertEqual(adapter.name, engine)
        adapter.extract(proj, str(game))
        self.assertIn(SRC, unique_source_texts(load_json(proj.contexts_path, {}), load_json(proj.ui_path, {})))
        pack = tmp / 'ManualTransFile.json'
        pack.write_text(json.dumps({SRC: DST, 'MTool_Meta_DO_NOT_REMOVE': 'meta', 'unrelated': '无关'}),
                        encoding='utf-8-sig')
        import_any_dict(proj, str(pack))
        self.assertEqual(proj.get_cached(SRC), DST)
        self.assertNotIn('unrelated', proj.load_cache())
        for attempt in range(2):
            result = adapter.install_hook(proj, str(game))
            if engine == 'unity':
                self.assertIn(f'{SRC}={DST}', Path(result['out']).read_text(encoding='utf-8').splitlines())
            else:
                raw = Path(result['dict']).read_bytes()
                self.assertEqual(json.loads(zlib.decompress(raw) if engine == 'renpy' else raw)[SRC], DST)
                self.assertTrue(Path(result.get('plugin') or result['loader']).stat().st_size)
            if attempt == 0:
                mounted = manifest(game)
            else:
                self.assertEqual(mounted, manifest(game))
        adapter.uninstall_hook(proj, str(game))
        self.assertEqual(before, manifest(game))
