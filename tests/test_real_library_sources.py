"""Read-only acceptance of the 15 external copies, including the empty results."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from collections import Counter

from adapters import get_adapter
from core.common import load_json
from core.identity import scan_games_root
from core.library.cover_extractor import extract_and_save_auto_cover, is_rpgmaker_default_icon, local_art
from core.library.local_anchors import extract_local_game_anchors
from core.library.chinese_detector import extract_local_chinese_title
from core.project import Project
from scripts.text_audit_sources import targets
from tests.extraction_counts import CURRENT_0_20_42, current_count


class LibrarySources(unittest.TestCase):
    def test_external_installations(self):
        root = Path(os.environ.get('KOTODECK_REAL_SAMPLES', 'D:/download/KotoDeck测试'))
        if not (root / 'renpy-butterfly-soup').exists() or not (root / 'rpgvx-witchhouse').exists():
            self.skipTest('需完整的 15 款库外副本')
        def inventory():
            return {p: (p.stat().st_size, p.stat().st_mtime_ns) for p in root.rglob('*') if p.is_file()}
        before = inventory()
        temp = self.enterContext(TemporaryDirectory())
        games = scan_games_root(str(root), [])
        self.assertEqual(len(games), 15)
        expected = {'kirikiri-true-remembrance': 5157, 'renpy-butterfly-soup': 5202, 'renpy-old-digital': 323,
                    'godot4-survivor-wuxia': 1360,
                    'renpy8-charlies-trial': 344, 'rpgmv-3dcube': 175, 'rpgvx-witchhouse': 967, 'tyrano-sky-above': 182}
        available = {Path(game['game_dir']).relative_to(root).parts[0] for game in games}
        expected.update({name: current_count(name, expected.get(name, 0))
                         for name in CURRENT_0_20_42 if name in available})
        titles = {'renpy-old-digital': 'Digital: A Love Story', 'rpgvx-witchhouse': "The Witch's House",
                  'nscripter-maysky': 'May Sky', 'tyrano-christmas-eve': '文字の消えた聖夜に捧ぐ',
                  'tyrano-sky-above': 'The_Sky_Above'}
        covers = Counter()
        stock_icons = 0
        templates = []
        for item in games:
            engine, path = item['engine'], item['game_dir']
            name = Path(path).relative_to(root).parts[0]
            with self.subTest(sample=name):
                project = Project(name, projects_dir=temp)
                project.save_meta(engine=engine, game_dir=path)
                if name in titles:
                    self.assertEqual(extract_local_game_anchors(path, engine)['internal_title'], titles[name])
                self.assertEqual(extract_local_chinese_title(path, engine), '3D魔方rmmv' if name == 'rpgmv-3dcube' else '')
                if engine == 'tyrano':
                    art = list(local_art(path, engine))
                    self.assertEqual(art[0]['cover_role'], '通用模板')
                    templates.append(art[0]['raw'])
                if name == 'renpy-butterfly-soup':
                    art = list(local_art(path, engine))
                    self.assertEqual((art[0]['cover_role'], art[0]['cover_reason']), ('标题层', '主菜单引用'))
                    self.assertTrue(art[0]['external_id'].endswith('/gui/title.png'))
                extract_and_save_auto_cover(project, path)
                if name in ('rpgmv-3dcube', 'rpgmz-nothing'):
                    icon = 'www/icon/icon.png' if name == 'rpgmv-3dcube' else 'icon/icon.png'
                    self.assertTrue(is_rpgmaker_default_icon(Path(path) / icon))
                    self.assertFalse(project.cover_path())
                    stock_icons += 1
                covers[project.meta.get('cover_source') or 'empty'] += 1
                result = get_adapter(engine).extract(project, path)
                self.assertEqual(project.stats()['total_unique'], expected.get(name, 0))
                if name == 'rpgmv-3dcube':
                    self.assertEqual(project.stats()['existing_chinese'], 175)
                    self.assertNotIn('MAP001', project.extracted_sources())
                if name not in expected:
                    self.assertTrue(result.get('reason'))
                dc = load_json(project.contexts_path, {})
                entries = [e for sc in dc.get('scenes', []) for e in sc['entries']]
                self.assertEqual(len({e['position_id'] for e in entries}), len(entries))
                if name == 'tyrano-sky-above':
                    self.assertEqual(dc['stats']['by_kind'], {'narration': 153, 'choice': 32, 'ui': 13})
                    words = [p for p in targets('sky', Path(path)) if p.file == 'tyrano/lang.js']
                    ui = [row for row in load_json(project.ui_path)['items'] if row['raw_type'] == 'tyrano_lang']
                    self.assertEqual([(row['id'], row['text']) for row in ui],
                                     [(f'{p.file}:{p.address}:{i}', p.text) for i, p in enumerate(words, 1)])
                if name == 'tyrano-christmas-eve':
                    self.assertEqual(result['coverage_summary']['scan']['iscript_blocks'], 48)
        self.assertEqual(len(templates), 2)
        self.assertEqual(templates[0], templates[1])
        self.assertEqual(covers, {'icon': 10 - stock_icons, 'local': 1, 'empty': 4 + stock_icons})
        self.assertEqual(inventory(), before)
