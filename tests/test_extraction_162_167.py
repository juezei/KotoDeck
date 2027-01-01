"""Regression fixtures for issues 162–167. Game paths and projects are isolated."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from adapters import get_adapter
from core.cache_store import compute_context_hash
from core.common import load_json, save_json
import core.library.project as projects
from server.workbench_queries import get_scene_entries, search_entries


class ExtractionRegressions(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))

    def write(self, path, text):
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding='utf-8')
        return target

    def project(self, path, engine):
        project = projects.Project(engine, projects_dir=self.root / 'projects')
        project.save_meta(game_dir=str(self.root / path), engine=engine)
        return project

    def extract(self, project):
        meta = project.meta
        return get_adapter(meta['engine']).extract(project, meta['game_dir'])

    def test_162_dynamic_protagonist_and_non_character_roles(self):
        self.write('novel/game/cast.rpy', '''default mc_name = "Ryo"
define mc = Character(mc_name)
define c = Character("C harlotte")
define t = Character("Thinking")
define unknown = Character("???")
define nc = Character("NCrow")
''')
        self.write('novel/game/story.rpy', '''label start:
    mc "Hello."
    mc "Oh!" with hpunch
    c "Hello, Ryo."
    t "I should wait."
    unknown "Who are you?"
    nc "Thanks for playing."
''')
        project = self.project('novel', 'renpy')
        old_hash = compute_context_hash('Hello.', speaker='未知人物', scene_id='story.rpy::start',
                                        next_src='Hello, Ryo.', engine='renpy')
        project.update_context_cache([dict(src='Hello.', dst='场景译文', context_hash=old_hash)],
                                     source='manual', status='locked')
        report = self.extract(project)['coverage_summary']
        self.assertEqual((report['unknown_speaker'], report['missed']), (0, 0))
        page = search_entries(project, '', 'all', 1, 10, speaker_id='mc', positions=True)
        self.assertEqual([(r['speaker'], r['src']) for r in page['items']], [('Ryo', 'Hello.'), ('Ryo', 'Oh!')])
        self.assertEqual({c['name'] for c in load_json(project.glossary_path)}, {'Charlotte', 'Ryo'})
        page = search_entries(project, '', 'all', 1, 10, positions=True)
        self.assertEqual([(r['speaker'], r['kind']) for r in page['items'] if r['kind'] != 'ui'][3:],
                         [('内心独白', 'narration'), ('未揭名', 'dialogue'), ('作者提示', 'system')])
        self.assertEqual({r['src'] for r in page['items'] if r['kind'] == 'ui'},
                         {'C harlotte', 'Thinking', 'NCrow'})
        self.assertEqual(get_scene_entries(project, 0)['items'][0]['context_dst'], '场景译文')
        self.extract(project)
        self.assertEqual(get_scene_entries(project, 0)['items'][0]['context_dst'], '场景译文')

    def test_163_unity_dictionary_and_text_asset_counts_agree_with_workbench(self):
        self.write('unity/AutoTranslator/Translation/zh/Text/test.txt', 'Open the door=打开门\n')
        self.write('unity/ManualTransFile.json', json.dumps({'Talk to the guard': '跟守卫说话'}))
        self.write('unity/Test_Data/resources.assets', '')
        def asset(name, script):
            return SimpleNamespace(type=SimpleNamespace(name='TextAsset'), read=lambda: SimpleNamespace(
                m_Name=name, m_Script=script))

        assets = [asset('Lines', 'Open the door\nWhere are we?\nWhere are we?'),
                  asset('Story', json.dumps({'narration': 'The door creaks.'}))]
        fake = SimpleNamespace(load=lambda _: SimpleNamespace(objects=assets))
        project = self.project('unity', 'unity')
        project.update_cache({'Open the door': '请开门'}, source='manual', status='locked')
        with patch.dict('sys.modules', {'UnityPy': fake}):
            report = self.extract(project)['coverage_summary']
        self.assertEqual((report['ui'], report['narration'], report['by_kind']['unknown']), (0, 1, 5))
        self.assertEqual(report['unity_text'], dict(unique=4, xunity=1, mtool=1, text_asset=4))
        for kind in ('ui', 'narration', 'unknown'):
            positions = search_entries(project, '', 'all', 1, 10, kind=kind, positions=True)
            self.assertEqual(positions['total'], report['by_kind'].get(kind, 0))
        page = search_entries(project, '', 'all', 1, 10, kind='unknown')
        self.assertEqual(page['total'], 3)
        by_source = {row['src']: (row['origin'], row['dst']) for row in page['items']}
        self.assertEqual(by_source['Open the door'], ('runtime', '请开门'))
        dictionary, manual = load_json(project.ui_path)['items'][:2]
        self.assertEqual((dictionary['text'], dictionary['dst']), ('Open the door', '打开门'))
        self.assertEqual((manual['text'], manual['dst']), ('Talk to the guard', '跟守卫说话'))
        from core.library.chinese_localization import preview_translations
        [reference] = preview_translations(project)["rows"]
        self.assertEqual((reference["src"], reference["dst"], reference["cached"]),
                         ("Open the door", "打开门", "请开门"))
        self.assertEqual(by_source['Talk to the guard'][0], 'imported')
        self.assertEqual(by_source['Where are we?'], ('static', ''))
        self.assertEqual(load_json(project.glossary_path), [])

    def test_plain_text_signatures_require_evidence_and_preserve_each_position(self):
        # #164 / #165 原文形态跨入口重放。看板、引文、占位符和无署名句不推断人物。
        lines = ['[凪]「そういえば」', 'アルロ「じゃあね」', 'Press Start', 'Where are we?',
                 '「これは引用です」', 'アルロは「こんにちは」と言った。', '[mc]「違うよ」', '看板「南へ」',
                 'Where are we?']
        text = '\n'.join(lines)
        self.write('generic/data/story.txt', text)
        self.write('unity/Test_Data/resources.assets', '')
        asset = SimpleNamespace(type=SimpleNamespace(name='TextAsset'),
                                read=lambda: SimpleNamespace(m_Name='Lines', m_Script=text))
        fake = SimpleNamespace(load=lambda _: SimpleNamespace(objects=[asset]))
        for engine in ('generic', 'unity'):
            with self.subTest(engine=engine), patch.dict('sys.modules', {'UnityPy': fake}):
                project = self.project(engine, engine)
                report = self.extract(project)['coverage_summary']
                self.assertEqual(report['by_kind'], {'dialogue': 2, 'ui': 1, 'unknown': 6})
                self.assertEqual(report['by_speaker'], {'name:凪': 1, 'name:アルロ': 1})
                rows = search_entries(project, '', 'all', 1, 20, positions=True)['items']
                self.assertEqual([r['src'] for r in rows], lines)
                self.assertEqual(len({r['position_id'] for r in rows}), len(lines))
                self.assertEqual([r['position'] for r in rows], list(range(1, len(lines) + 1)))

    def test_generic_explicit_types_take_precedence_over_surface_form(self):
        self.write('generic/data/story.json', json.dumps([
            dict(speaker='凪', text='「そういえば」', choices=['Press Start']),
            dict(speaker='[mc]', line='Hello.'), dict(narration='アルロ「じゃあね」'),
            dict(code=401, parameters=['Press Start']), dict(code=102, parameters=[['アルロ「じゃあね」']]),
            dict(text='Hello.'), dict(speaker='凪', text='アルロ「じゃあね」'),
            dict(speaker='unknown', line='Hello.'),
        ]))
        project = self.project('generic', 'generic')
        report = self.extract(project)['coverage_summary']
        self.assertEqual(report['by_kind'], dict(dialogue=5, choice=2, narration=1, unknown=1))
        self.assertEqual(report['by_speaker'], {'name:凪': 1})
        self.assertEqual(report['unknown_speaker'], 4)
        entries = load_json(project.contexts_path)['scenes'][0]['entries']
        self.assertEqual(entries[2]['gap']['name'], '[mc]')
        self.assertEqual(entries[5]['source']['node'], [4, 'parameters', 0, 0])

    def test_164_rpgmaker_speaker_headers_share_actor_id_and_keep_source(self):
        self.write('rpg/data/System.json', '{}')
        self.write('rpg/data/Actors.json', json.dumps([None, {'id': 1, 'name': 'アルロ'}]))
        commands = []
        for lines in [['アルロ', '「こんにちは」'], [r'\n[1]', '「違うよ」'], ['アルロ「じゃあね」'],
                      ['アルロは「こんにちは」と言った。'], ['看板', '「南へ」']]:
            commands.append(dict(code=101, parameters=['', 0, 0, 2]))
            commands.extend(dict(code=401, parameters=[line]) for line in lines)
        self.write('rpg/data/Map001.json', json.dumps({'events': [dict(id=1, pages=[{'list': commands}])]}))
        project = self.project('rpg', 'rpgmaker')
        report = self.extract(project)['coverage_summary']
        self.assertEqual((report['dialogue'], report['narration']), (3, 2))
        [card] = load_json(project.glossary_path)
        self.assertEqual((card['speaker_id'], card['name']), ('actor_1', 'アルロ'))
        page = search_entries(project, '', 'all', 1, 10, speaker_id='actor_1', positions=True)
        self.assertEqual([(r['src'], r['dialogue_text']) for r in page['items']], [
            ('アルロ\n「こんにちは」', '「こんにちは」'), (r'\n[1]' + '\n「違うよ」', '「違うよ」'),
            ('アルロ「じゃあね」', '「じゃあね」'),
        ])

    def test_165_tyrano_signed_dialogue_and_glossary_cleanup(self):
        self.write('tyrano/tyrano/tyrano.js', '')
        self.write('tyrano/data/scenario/start.ks', '''[chara_new name="com"]
@chara_new name="base"
[chara_new name="base_para"]
[chara_new name="nagi" jname="凪"]
*start
[凪]「そういえば」[p]
[font size="30"]凪「こんにちは」[p]
[font size="30"]「これは引用です」[p]
#nagi
じゃあね[p]
''')
        project = self.project('tyrano', 'tyrano')
        save_json(project.glossary_path, [dict(var=k, name=k) for k in ('com', 'base', 'base_para')]
                  + [dict(var='nagi', name='凪', zh='小凪')])
        for _ in range(2):
            report = self.extract(project)['coverage_summary']
            self.assertEqual((report['dialogue'], report['narration']), (3, 1))
            [card] = load_json(project.glossary_path)
            self.assertEqual((card['speaker_id'], card['zh']), ('name:凪', '小凪'))
            page = search_entries(project, '', 'all', 1, 10, speaker_id=card['speaker_id'], positions=True)
            self.assertEqual(page['total'], 3)
            self.assertEqual((page['items'][0]['src'], page['items'][0]['dialogue_text']),
                             ('[凪]「そういえば」', '「そういえば」'))

    def test_166_scarlet_local_titles_converge_without_overwriting_manual_titles(self):
        with patch.object(projects, 'PROJECTS_DIR', str(self.root / 'projects')):
            for version, name in [('0.4.0', '猩红法则0.4.0'), ('0.4.1', '绯红法则v0.4.1')]:
                options = self.write(f'ScarletLaw-{version}-pc/game/options.rpy', f'define config.name = _("{name}")\n')
                project = projects.open_or_create_project(str(options.parents[1]), 'renpy')
                expected = f'猩红法则 v{version}'
                self.assertEqual(project.meta['title_zh'], expected)
                project.save_meta(title_zh=name, title_zh_kind='local')
                self.assertEqual(project.stats()['title_zh'], expected)
                project.save_meta(title_zh=name, title_zh_kind='manual')
                self.assertEqual(project.stats()['title_zh'], name)

    def test_167_unreal_zero_result_reports_observed_files(self):
        (self.root / 'unreal/Engine').mkdir(parents=True)
        binary = self.write('unreal/Game/Binaries/Win64/Game-Win64-Shipping.exe', 'MZ')
        pack = self.write('unreal/Game/Content/Paks/pakchunk0-Windows.utoc', '')
        self.write('unreal/Game.exe', 'MZ')
        project = self.project('unreal', 'generic')
        result = self.extract(project)
        self.assertEqual(result['coverage_summary']['total_positions'], 0)
        for clue in ('Unreal Engine', 'Engine/', binary.name, pack.name):
            self.assertIn(clue, result['reason'])
