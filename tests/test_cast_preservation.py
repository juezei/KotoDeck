"""Isolated workbench → snapshot → reopen regressions for saved character cards."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from adapters import get_adapter
from core.common import load_json, save_json
from core.project import Project
from core.library.project_lifecycle import ProjectConflict
from core.translation.profiler import build_profiles
from server.routes_translate import handle_project_translate_post
from tests.test_adapter_rpgmaker_rgss import _m_arr, _m_dump, _m_long, _m_obj, _m_str


class CastPreservationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.game = self.root / 'game'
        self.game.mkdir()
        self.project = Project('cast', projects_dir=self.root / 'projects')

    def extract(self, engine):
        self.project.save_meta(engine=engine, game_dir=str(self.game))
        get_adapter(engine).extract(self.project, str(self.game))
        self.project = Project('cast', projects_dir=self.root / 'projects')
        return load_json(self.project.glossary_path)

    def save(self, cards, **options):
        handler = Mock()
        handle_project_translate_post(handler, self.project, None, str(self.game), 'glossary',
                                      dict(glossary=cards, **options), load_settings_fn=None,
                                      live_lock=None, live_recent=None, live_overrides=None)
        status, response = handler._send_json.call_args.args
        self.assertEqual(status, 200)
        return response

    def rpg(self, actors):
        data = self.game / 'data'
        data.mkdir(exist_ok=True)
        save_json(data / 'System.json', {})
        save_json(data / 'Actors.json', [None, *actors])

    def check_actor(self, engine):
        [actor] = self.extract(engine)
        edited = dict(name='Custom Name', manual_name=True, zh='米拉', note='手工备注',
                      style='温和', relations='同伴', aliases=['M'], manual_aliases=['friend'],
                      pronoun='我', tone='轻声', catchphrase='你好', custom={'old': True})
        self.save([{**actor, **edited}])
        for _ in range(3):
            [saved] = self.extract(engine)
            self.assertEqual({key: saved.get(key) for key in edited}, edited)

    def test_mira_mz_workbench_reopen(self):
        self.rpg([dict(id=1, name='Mira', profile='游戏简介')])
        self.check_actor('rpgmaker')

    def test_rgss_workbench_reopen(self):
        data = self.game / 'Data'
        data.mkdir()
        (data / 'System.rvdata2').write_bytes(_m_dump(_m_obj('RPG::System', {})))
        actor = _m_obj('RPG::Actor', {'@id': b'i' + _m_long(1), '@name': _m_str('Mira'),
                                      '@description': _m_str('游戏简介')})
        (data / 'Actors.rvdata2').write_bytes(_m_dump(_m_arr([b'0', actor])))
        self.check_actor('rpgmaker_rgss')

    def tyrano(self):
        scenario = self.game / 'data/scenario'
        scenario.mkdir(parents=True)
        # HOME #165, replay the signed line from tests/test_extraction_162_167.py.
        (scenario / 'start.ks').write_text('[chara_new name="nagi" jname="凪"]\n[凪]「そういえば」[p]\n',
                                           encoding='utf-8')

    def test_tyrano_empty_identifiers_survive_three_reopens(self):
        self.tyrano()
        self.save([dict(var='', name='Alpha', zh='甲', style='轻声'),
                   dict(var='', name='Beta', zh='乙', style='大声')])
        for _ in range(3):
            cards = self.extract('tyrano')
            self.assertCountEqual([(c['name'], c.get('zh'), c.get('style')) for c in cards if not c.get('var')],
                                  [('Alpha', '甲', '轻声'), ('Beta', '乙', '大声')])

    def test_legacy_duplicates_and_namesake_of_live_actor(self):
        self.tyrano()
        rows = [dict(var='', name='凪', zh='甲'), dict(name='凪', zh='乙'), dict(var='', name='凪')]
        save_json(self.project.glossary_path, rows)
        for _ in range(3):
            cards = self.extract('tyrano')
            self.assertEqual(len(cards), 4)
            self.assertCountEqual([card.get('zh') for card in cards if not card.get('var')], ['甲', '乙', None])

    def test_renpy_legacy_namesakes_and_v095_card(self):
        # Repository legacy project and #162 protagonist from Goddesses’ Whim.
        legacy = load_json(Path(__file__).parent / 'fixtures/legacy/v095_project/glossary.json')[0]
        (self.game / 'story.rpy').write_text('define mc = Character("Ryo")\ndefine misaki = Character("美咲")\n'
                                            'label start:\n    mc "Hello."\n    misaki "Good morning."\n',
                                            encoding='utf-8')
        save_json(self.project.glossary_path, [legacy, dict(var='', name='Ryo', zh='甲'),
                                              dict(var='', name='Ryo', zh='乙')])
        for _ in range(3):
            cards = self.extract('renpy')
            self.assertEqual(len(cards), 4)
            self.assertCountEqual([c['zh'] for c in cards if c['name'] == 'Ryo'], ['', '甲', '乙'])
            [misaki] = [c for c in cards if c['var'] == 'misaki']
            self.assertEqual({key: misaki[key] for key in legacy}, legacy)

    def test_unknown_legacy_fields_survive_and_conflicts_can_be_confirmed(self):
        # カルティベーター #164，保留记录中的角色编号和日文署名。
        self.rpg([dict(id=1, name='アルロ', profile='新简介')])
        old = dict(var='actor_1', name='旧原名', note='旧备注', aliases=['arlo'], zh='阿尔罗')
        save_json(self.project.glossary_path, [old])
        for _ in range(3):
            [card] = self.extract('rpgmaker')
            self.assertEqual({key: card[key] for key in old}, old)
            self.assertEqual(card['field_conflicts'], dict(name='アルロ', note='新简介', aliases=[]))
        self.save([{**card, 'manual_fields': ['name', 'aliases'], 'note': ''}])
        [confirmed] = self.extract('rpgmaker')
        self.assertNotIn('field_conflicts', confirmed)
        self.assertEqual((confirmed['name'], confirmed['note'], confirmed['aliases']), ('旧原名', '', ['arlo']))

    def test_only_sourced_fields_refresh_and_manual_clears_survive(self):
        self.rpg([dict(id=i, name='リン', profile='初始') for i in (1, 2)])
        a, b = self.extract('rpgmaker')
        self.save([{**b, 'name': '', 'note': '手工'}, {**a, 'note': ''}])
        self.rpg([dict(id=i, name='改名', profile='更新') for i in (1, 2)])
        for _ in range(3):
            first, second = self.extract('rpgmaker')
            self.assertEqual((first['card_id'], first['name'], first['note']), (a['card_id'], '改名', ''))
            self.assertEqual((second['card_id'], second['name'], second['note']), (b['card_id'], '', '手工'))
            self.assertNotIn('field_conflicts', first)

    def test_duplicate_card_id_and_stale_save_cannot_overwrite(self):
        response = self.save([dict(name='Alpha', var=''), dict(name='Alpha', var='')])
        first, second = response['glossary']
        self.assertNotEqual(first['card_id'], second['card_id'])
        self.save([first, {**second, 'note': '最新'}], revision=response['revision'])
        saved = Path(self.project.glossary_path).read_bytes()
        with self.assertRaises(ProjectConflict):
            self.save([first, first])
        with self.assertRaises(ProjectConflict):
            self.save([first, second], revision=response['revision'])
        with self.assertRaises(ProjectConflict):
            self.save([{**first, 'var': 'actor_2'}])
        self.assertEqual(Path(self.project.glossary_path).read_bytes(), saved)

    def test_renpy_clear_manual_link_and_separate_same_name_declarations(self):
        (self.game / 'story.rpy').write_text('define a = Character("Ryo")\ndefine b = Character("Ryo")\n'
                                            'label start:\n    a "Hello."\n    b "Good morning."\n',
                                            encoding='utf-8')
        a, b = self.extract('renpy')
        self.save([{**a, 'manual_aliases': ['b'], 'note': '甲'}, {**b, 'note': '乙'}])
        for _ in range(3):
            [merged] = self.extract('renpy')
            self.assertEqual(merged['previous_edits'], [{'note': '乙'}])
        self.save([{**merged, 'manual_aliases': []}])
        for _ in range(3):
            cards = self.extract('renpy')
            self.assertEqual({c['speaker_id'] for c in cards}, {'a', 'b'})
            self.assertEqual(next(c for c in cards if c['var'] == 'a')['aliases'], [])

    def test_tyrano_same_display_names_have_distinct_speakers(self):
        self.tyrano()
        story = self.game / 'data/scenario/start.ks'
        story.write_text('[chara_new name="left" jname="凪"]\n[chara_new name="right" jname="凪"]\n'
                         '#left\nそういえば[p]\n#right\nこんにちは[p]\n', encoding='utf-8')
        left, right = self.extract('tyrano')
        self.save([{**left, 'note': '甲'}, {**right, 'note': '乙'}])
        for _ in range(3):
            cards = self.extract('tyrano')
            self.assertEqual({c['var']: c['note'] for c in cards}, {'left': '甲', 'right': '乙'})
            self.assertEqual(len({c['speaker_id'] for c in cards}), 2)
            entries = load_json(self.project.contexts_path)['scenes'][0]['entries']
            self.assertEqual([e['speaker_id'] for e in entries], [c['speaker_id'] for c in cards])

    def test_profile_fill_protects_edits_clears_and_legacy_cards(self):
        self.save([dict(name='手工卡'), dict(var='mc', name='Ryo', zh='', style='低声')])
        save_json(self.project.contexts_path, {'scenes': [{'entries': [dict(speaker_var='mc', text='Long enough.')]*3}]})
        model = '{"zh":"自动","style":"大声","relations":"同伴"}'
        with patch('core.translation.prompt_registry.tracked_call', return_value=model):
            build_profiles(self.project, {})
        _, mc = load_json(self.project.glossary_path)
        self.assertEqual((mc['zh'], mc['style'], mc['relations']), ('', '低声', '同伴'))

    def test_late_profile_generation_cannot_replace_workbench_save(self):
        self.save([dict(var='mc', name='Ryo')])
        save_json(self.project.contexts_path, {'scenes': [{'entries': [dict(speaker_var='mc', text='Long enough.')]*3}]})

        def during_request(*args):
            self.save([dict(var='mc', name='Ryo', style='手改')])
            return '{"style":"自动"}'

        with patch('core.translation.prompt_registry.tracked_call', side_effect=during_request):
            with self.assertRaises(ProjectConflict):
                build_profiles(self.project, {})
        self.assertEqual(load_json(self.project.glossary_path)[0]['style'], '手改')

    def test_legacy_speaker_id_only_and_conflicting_actor_numbers(self):
        self.rpg([dict(id=1, name='アルロ')])
        save_json(self.project.glossary_path, [dict(speaker_id='actor_1', name='旧名', zh='阿尔罗')])
        for _ in range(3):
            [actor] = self.extract('rpgmaker')
            self.assertEqual((actor['var'], actor['zh']), ('actor_1', '阿尔罗'))
        save_json(self.project.glossary_path, [{**actor, 'speaker_id': 'actor_2'}])
        before = Path(self.project.glossary_path).read_bytes()
        with self.assertRaisesRegex(ValueError, '编号冲突'):
            self.extract('rpgmaker')
        self.assertEqual(Path(self.project.glossary_path).read_bytes(), before)

    def test_shared_cards_and_manual_locks_across_installations(self):
        a, b = self.game, self.root / 'other'
        for folder, name in ((a, 'Ryo'), (b, 'Charlotte')):
            folder.mkdir(exist_ok=True)
            (folder / 'story.rpy').write_text(f'define mc = Character("{name}")\nlabel start:\n'
                                              f'    mc "Hello {name}."\n', encoding='utf-8')
        project = self.project
        adapter = get_adapter('renpy')
        key = project.add_or_update_installation(str(a), engine='renpy')['id']
        adapter.extract(project, str(a))
        [mc] = load_json(project.glossary_path)
        saved = self.save([{**mc, 'name': '手改', 'note': '备注'}, dict(var='', name='Ryo')])['glossary']
        project.update_cache({'Hello Ryo.': '锁定'}, source='manual', status='locked')
        project.add_or_update_installation(str(b), engine='renpy')
        adapter.extract(project, str(b))
        self.assertEqual(project.extracted_sources(), ('Hello Charlotte.', 'Charlotte'))
        project.activate_installation(key)
        adapter.extract(project, str(a))
        reopened = Project('cast', projects_dir=self.root / 'projects')
        self.assertEqual(load_json(reopened.glossary_path), saved)
        self.assertEqual(reopened.extracted_sources(), ('Hello Ryo.', 'Ryo'))
        self.assertEqual(reopened.get_cached('Hello Ryo.'), '锁定')
        self.assertIn('Hello Ryo.', reopened.get_locked_keys())

    def test_renpy_alias_merge_keeps_secondary_manual_name_in_history(self):
        (self.game / 'story.rpy').write_text('define a = Character("Alice")\ndefine b = Character("Betty")\n'
                                            'label start:\n    a "Hello."\n    b "Good morning."\n',
                                            encoding='utf-8')
        a, b = self.extract('renpy')
        self.save([{**a, 'manual_aliases': ['b']}, {**b, 'name': '手改乙', 'aliases': ['昵称']}])
        for _ in range(3):
            [merged] = self.extract('renpy')
            self.assertEqual(merged['name'], 'Alice')
            self.assertEqual(merged['previous_edits'], [{'name': '手改乙', 'aliases': ['昵称']}])

    def test_legacy_read_assigns_stable_ids_without_mutating_file(self):
        from server.routes_translate import handle_project_translate_get

        same = dict(var='', name='凪', note='同名')
        save_json(self.project.glossary_path, [same, same])
        before = Path(self.project.glossary_path).read_bytes()

        def read():
            handler = Mock()
            handle_project_translate_get(handler, self.project, 'glossary', '', load_settings_fn=None,
                                         live_lock=None, live_recent=None)
            status, response = handler._send_json.call_args.args
            self.assertEqual(status, 200)
            return response

        first = read()
        self.assertEqual(first, read())
        self.assertEqual(before, Path(self.project.glossary_path).read_bytes())
        a, b = first['glossary']
        self.assertNotEqual(a['card_id'], b['card_id'])
        response = self.save([{**b, 'name': '改名'}, a], revision=first['revision'])
        self.assertEqual(read()['glossary'], response['glossary'])
        self.assertEqual([c['card_id'] for c in read()['glossary']], [b['card_id'], a['card_id']])
        self.assertNotEqual(first['revision'], read()['revision'])

    def test_duplicate_source_actor_does_not_commit(self):
        self.rpg([dict(id=1, name='Mira')])
        [old] = self.extract('rpgmaker')
        self.save([{**old, 'name': '手改'}])
        before = Path(self.project.glossary_path).read_bytes()
        self.rpg([dict(id=1, name='Mira'), dict(id=1, name='Ryo')])
        with self.assertRaisesRegex(ValueError, '重复角色编号'):
            self.extract('rpgmaker')
        self.assertEqual(Path(self.project.glossary_path).read_bytes(), before)
