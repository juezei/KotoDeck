"""Minimal MV/MZ control-study examples. All game and project data live in a temporary directory."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from adapters import get_adapter
from core.common import load_json, save_json
from core.library.project import Project


def command(code, *parameters):
    return dict(code=code, parameters=list(parameters))


def message(text, face='', speaker=''):
    header = command(101, face, 0, 0, 2)
    if speaker:
        header['parameters'].append(speaker)
    return [header, *(command(401, line) for line in text.split('\n'))]


def event(commands, name='', number=1):
    return dict(events=[None, dict(id=number, name=name, pages=[dict(list=commands)])])


class RPGMakerLocalizationTests(TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.game = root / 'game'
        self.data = self.game / 'www' / 'data'
        self.project = Project('control', projects_dir=root / 'projects')
        self.project.save_meta(game_dir=str(self.game), engine='rpgmaker')
        self.adapter = get_adapter('rpgmaker')

    def write(self, name, value):
        save_json(self.data / name, value)

    def extract(self):
        if not (self.data / 'System.json').exists():
            self.write('System.json', {})
        self.report = self.adapter.extract(self.project, str(self.game))
        self.scenes = load_json(self.project.contexts_path)['scenes']
        self.entries = [e for scene in self.scenes for e in scene['entries']]
        self.ui = load_json(self.project.ui_path)['items']
        self.rows = {e['text']: e for e in self.entries + self.ui}

    def assert_builtin(self, src, dst=None):
        row = self.rows[src]
        self.assertEqual(row['dst'], src if dst is None else dst)
        self.assertEqual(row['translation_source'], 'builtin')

    def test_chinese_system_keeps_playable_stat_abbreviations_and_currency(self):
        self.write('System.json', dict(locale='zh_CN', currencyUnit='G',
                                       terms=dict(basic=['Lv', 'HP', 'MP', 'TP', 'EXP'],
                                                  messages=dict(miss='Miss'), commands=['Untranslated'])))
        self.extract()
        for term in ('Lv', 'HP', 'MP', 'TP', 'EXP', 'Miss', 'G'):
            self.assert_builtin(term)
        self.assertEqual(self.rows['Untranslated']['dst'], '')
        self.assertEqual(self.project.stats()['existing_chinese'], 7)

    def test_shimmering_horizon_script_and_unreferenced_keys(self):
        self.data = self.game / 'resources/app/src/data'
        self.write('english.json', dict(characterName=['Noxel'], noxelTalk_6_3=['Wait!', 'Over here'],
                                        itemName=['Ore', 'Gem'], prologue=['Start here'], noxelSelect=['Enter']))
        self.write('chineseS.json', dict(characterName=['诺克赛尔'], noxelTalk_6_3=['等等！', '来这边'],
                                         itemName=['矿石', ''], prologue=['从此开始'], noxelSelect=['进入']))
        self.write('chineseT.json', dict(itemName=['礦石']))
        self.write('japanese.json', dict(itemName=['鉱石']))
        self.write('h_english.json', dict(prologue=['Another story']))
        self.write('h_chineseS.json', dict(prologue=['另一篇故事']))
        self.write('Map212.json', event([
            command(355, 'MessageText(languageText.noxelTalk_6_3[1],0)'),
            command(655, 'MessageText(languageText.noxelTalk_6_3[91],0)'),
            command(102, ['if(s[104])en(s[44])交易雜貨', 'Yes']),
        ]))
        self.extract()
        self.assert_builtin('Over here', '来这边')
        row = self.rows['Over here']
        self.assertEqual((row['speaker'], row['file'], row['node']), ('诺克赛尔', 'Map212.json', 0))
        self.assertEqual(row['table_key'], 'noxelTalk_6_3/1')
        self.assertEqual(sum(r['text'] == 'Over here' for r in self.entries), 1)
        self.assert_builtin('Wait!', '等等！')
        self.assert_builtin('Ore', '矿石')
        self.assert_builtin('Another story', '另一篇故事')
        self.assertEqual(self.rows['Start here']['kind'], 'dialogue')
        self.assertEqual(self.rows['Enter']['kind'], 'choice')
        self.assertIn('交易雜貨', self.rows)
        self.assertEqual(self.rows['Yes']['dst'], '')
        self.assertEqual(self.rows['Gem']['dst'], '')
        self.assertNotIn('鉱石', self.rows)
        self.assertNotIn('礦石', self.rows)

    def test_sister_locale_uses_event_and_number_including_missing_rows(self):
        self.write('System.json', dict(locale='en_US', terms=dict(commands=['Fight'])))
        self.write('Map001.json', event([
            command(355, 'this.showMapEventDialogue(1);'),
            command(102, [r'<<!$gameSwitches.value(500)>>\str[8]', '聊天']),
            command(357, 'Voice', 'play', '', {'name': 'washArea_brushTeethTogether1'}),
        ], number=10))
        self.write('JP/MapEventDialogueJP001.json', {'10': {'objectName': '剣士', '1': ['ここ', '行こう'],
                                                           'sentouryoku': ['秘密です', '???', '321'],
                                                           '2': ['次です'], '12.5': ['まだ']}})
        self.write('CN/MapEventDialogueCN001.json', {'10': {'objectName': '谜之剑士', '1': ['这里', '出发吧'],
                                                           'sentouryoku': ['这是秘密', '未知', '321'],
                                                           '2': [], '12.5': ['还没'], 'description': ['村落出身']}})
        self.write('TW/MapEventDialogueTW001.json', {'10': {'1': ['這裡']}})
        self.write('CN/MapCommonEventDialogueCN.json', {'ninja': {'0': ['已解锁']}})
        self.write('CN/ItemDescriptionCN.json', {'4': ['恢复体力']})
        self.write('EN/systemFeatureText_EN.json', {'battle': 'Fight'})
        self.write('CN/systemFeatureText_CN.json', {'battle': '战斗'})
        self.extract()
        self.assert_builtin('ここ', '这里')
        self.assert_builtin('秘密です', '这是秘密')
        self.assertNotIn('???', self.rows)
        self.assertNotIn('321', self.rows)
        self.assert_builtin('行こう', '出发吧')
        self.assert_builtin('まだ', '还没')
        self.assert_builtin('已解锁')
        self.assert_builtin('恢复体力')
        self.assert_builtin('村落出身')
        self.assertTrue(all(r['dst'] == '战斗' for r in self.ui if r['text'] == 'Fight'))
        self.assertEqual(self.rows['次です']['dst'], '')
        self.assertEqual(self.rows['ここ']['speaker'], '谜之剑士')
        self.assertEqual([r['text'] for r in self.scenes[0]['entries']], ['ここ', '行こう', '聊天'])
        self.assertNotIn('這裡', self.rows)
        self.assertNotIn('washArea_brushTeethTogether1', self.rows)

    def test_yarisutemesubuta_windows_parallel_commands_and_embedded_database(self):
        def sequence(first, second, third, option):
            return event([command(355, 'this.TalkWinCng("女")'), *message(first),
                          command(355, 'this.TalkWinCng("ナ")'), *message(second, 'Chara_002_1'),
                          command(355, 'this.TalkWinCng("男")'), *message(third, 'Player_01'),
                          command(102, [option, 'test'])], 'Chara_002_Txt1')
        self.write('Map001.json', sequence('おはよう', '夜です', '帰ろう', '戻る'))
        self.write('../data_cn/Map001.json', sequence('早上好', '入夜了', '回去吧', '返回'))
        self.write('../data_en/Map001.json', sequence('Hello', 'Night', 'Home', 'Back'))
        self.write('Items.json', [None, dict(id=2, name='薬'), dict(id=1, name='本')])
        self.write('../data_cn/Items.json', [None, dict(id=1, name='书'), dict(id=2, name='药品')])
        self.write('../data_cn/N_YariMan.json', [dict(id=2, name_Locs=dict(jp='ヒカリ', cn='小光'))])
        self.write('../data_cn/N_Localize.json', dict(win=dict(jp='勝利', cn='赢了', en='Win')))
        self.write('../data_cn/N_Yarimon_DB.json', [dict(desc_Locs=dict(jp='図鑑', cn='图鉴'))])
        self.extract()
        for src, dst in [('おはよう', '早上好'), ('夜です', '入夜了'), ('帰ろう', '回去吧'), ('戻る', '返回'),
                         ('薬', '药品'), ('本', '书'), ('勝利', '赢了'), ('図鑑', '图鉴'), ('ヒカリ', '小光')]:
            self.assert_builtin(src, dst)
        self.assertEqual(self.rows['おはよう']['speaker'], '小光')
        self.assertEqual(self.rows['夜です']['kind'], 'narration')
        self.assertEqual(self.rows['帰ろう']['speaker'], '主人公')
        self.assertEqual(self.rows['test']['dst'], '')
        self.assertNotIn('Hello', self.rows)
        self.assertNotIn('Win', self.rows)

    def test_no_shifted_parallel_page_or_project_cache_as_dst(self):
        self.write('Map001.json', event(message('朝です') + message('夜です')))
        self.write('../data_cn/Map001.json', event(message('晚上好')))
        self.write('nexttrans_dict.json', {'朝です': '加载器词典'})
        self.project.save_cache({'朝です': '旧翻译'})
        self.extract()
        self.assertEqual([r['dst'] for r in self.entries], ['', ''])
        self.assertNotIn('晚上好', self.rows)

    def test_pet_whisperer_name_box_typo_quest_and_active_message(self):
        self.write('System.json', dict(locale='ru_RU', terms={'messages': {'hurt': '%1 получил урон'}}))
        first = r'\n<{服装店老板}>{你好啊~}'
        second = r'\n<{店员}{欢迎光临}'
        self.write('Map026.json', event([*message(first), *message(second), *message(r'\n<老板>{请进}'),
                                         command(108, '<ActiveMessage: {最近总有人打架..}>'),
                                         command(408, '<ActiveMessage: {......}>'), command(356, 'Quest Add 11')]))
        self.write('Quests.json', dict(categories=['主线'], quests=[None, dict(id=1, name='{调查}', desc='{问问店员}',
                                                                             steps=['{去图书馆}', '{}'])]))
        self.extract()
        self.assertEqual([e['speaker'] for e in self.entries[:3]], ['服装店老板', '店员', '老板'])
        self.assertEqual(self.rows[first]['dialogue_text'], '{你好啊~}')
        self.assertEqual(self.rows[second]['dialogue_text'], '{欢迎光临}')
        for src in (first, second, '{最近总有人打架..}', '{去图书馆}', '{问问店员}', '主线'):
            self.assert_builtin(src)
        self.assertEqual(self.rows['%1 получил урон']['dst'], '')
        self.assertNotIn('{}', self.rows)
        self.assertNotIn('{......}', self.rows)

    def test_ghost_replaced_chinese_text_in_japanese_locale_and_item_notes(self):
        self.write('System.json', dict(locale='ja_JP', terms=dict(commands=['存档', '戦う'])))
        self.write('Actors.json', [None, dict(id=1, name='臭大叔')])
        first = r'\pop[950,600]\C[30]沙耶\C[0]：你来了！'
        second = r'\C[25]\N[1]\C[0]：我们走吧。' + '\n\n好。'
        self.write('Map001.json', event(message(first) + message(second) + message('夜色降临。')))
        self.write('Items.json', [None, dict(id=1, name='大米', note='<SG説明:第一行\n第二行><br:恢复体力>')])
        self.extract()
        self.assertEqual(self.rows[first]['speaker'], '沙耶')
        self.assertEqual(self.rows[second]['speaker_id'], 'actor_1')
        self.assertEqual(self.rows[second]['dialogue_text'], '我们走吧。\n\n好。')
        for src in (first, second, '夜色降临。', '第一行\n第二行', '恢复体力', '存档'):
            self.assert_builtin(src)
        self.assertEqual(self.rows['戦う']['dst'], '')

    def test_3dcube_empty_chinese_project(self):
        self.write('System.json', dict(locale='zh_CN', gameTitle='3D魔方rmmv', currencyUnit='G'))
        self.write('Items.json', [None, dict(id=1, name='药水')])
        self.write('MapInfos.json', [None, dict(id=1, name='MAP001')])
        self.write('Map001.json', dict(events=[None]))
        self.extract()
        self.assertFalse(self.entries)
        self.assert_builtin('3D魔方rmmv')
        self.assert_builtin('药水')
        self.assertNotIn('MAP001', self.rows)

    def test_forestia_custom_ui_and_mz_name(self):
        self.write('System.json', dict(locale='ja_JP'))
        self.write('Map051.json', event([*message(r'\TRN[4]欢迎你回来', speaker='主人公'),
                                         command(102, ['if(s[665])关于移动']),
                                         command(356, 'skit exp "petal_w"'),
                                         command(357, 'Gallery', 'show', '', dict(name='TUTORIAL_BISTY_1'))]))
        self.write('Text.json', {'a': '打开菜单'})
        self.write('QuestContent.json', [dict(title='新任务', description='给我一杯水', icon='icon.png')])
        self.write('Location.json', [dict(name='农场')])
        self.extract()
        self.assertEqual(self.entries[0]['speaker'], '主人公')
        for src in (r'\TRN[4]欢迎你回来', '打开菜单', '新任务', '给我一杯水', '农场', '关于移动'):
            self.assert_builtin(src)
        self.assertFalse({'TUTORIAL_BISTY_1', 'petal_w', 'icon.png'} & self.rows.keys())

    def test_time_hero_japanese_body_mtool_and_achievement(self):
        self.write('System.json', dict(locale='ja_JP', switches=['中文开关']))
        self.write('MapInfos.json', [None, dict(id=1, name='中文编辑器名', parentId=0)])
        first = r'\n<ティナ>おはよう'
        second = r'\n<缇娜>元気ですか'
        self.write('Map001.json', event([*message(first), *message(second), *message('時間停止'),
                                         command(356, '実績 主线-春天再临'), command(356, 'AddCommonEventMenu 3')]))
        self.write('CommonEvents.json', [dict(id=3, name='收集进度', list=[]), dict(id=7, name='内部调试', list=[])])
        (self.game / 'MTool').mkdir()
        save_json(self.game / '時姦勇者.json', {first: r'\n<ティナ>早上好', second: second, 'other': '额外词条'})
        self.extract()
        self.assertEqual(self.rows[first]['speaker'], 'ティナ')
        self.assertEqual(self.rows[first]['translation_source'], 'mtool')
        self.assertEqual(self.rows[first]['dst'], r'\n<ティナ>早上好')
        self.assertEqual(self.rows[second]['dst'], '')
        self.assertEqual(self.rows['時間停止']['dst'], '')
        self.assertIn('主线-春天再临', self.rows)
        self.assertNotIn('额外词条', self.rows)
        self.assertIn('收集进度', self.rows)
        self.assertFalse({'中文开关', '中文编辑器名', '内部调试'} & self.rows.keys())

    def test_choice_count_mismatch_and_traditional_only_map(self):
        self.write('Map001.json', event([command(102, ['North', 'South'])]))
        self.write('../data_tc/Map001.json', event([command(102, ['往南'])]))
        self.write('../data_tc/Map002.json', event(message('城門', speaker='守衛')))
        self.extract()
        self.assertEqual([r['dst'] for r in self.entries[:2]], ['', ''])
        self.assert_builtin('城門')
        self.assertEqual(self.rows['城門']['file'], 'data_tc/Map002.json')
        self.assertEqual(self.rows['城門']['speaker'], '守衛')

    def test_mtool_exact_and_multiline_fallback_without_replacing_builtin(self):
        self.write('Map001.json', event(message('Hello') + message('One\n\nTwo') + message('No\nMatch')))
        self.write('english.json', dict(itemName=['Potion']))
        self.write('chineseS.json', dict(itemName=['药水']))
        save_json(self.game / 'ManualTransFile.json', {'Potion': '另一种', 'Hello': '你好', 'One': '一',
                                                       'Two': '二', 'Match': '匹配', 'MTool_Meta_DO_NOT_REMOVE': '元数据'})
        self.extract()
        self.assert_builtin('Potion', '药水')
        self.assertEqual(self.rows['Hello']['translation_source'], 'mtool')
        self.assertEqual(self.rows['One\n\nTwo']['dst'], '一\n\n二')
        self.assertEqual(self.rows['No\nMatch']['dst'], '')
        self.assertNotIn('MTool_Meta_DO_NOT_REMOVE', self.rows)

    def test_invalid_translation_table_preserves_original_and_reports_failure(self):
        self.write('english.json', {'prologue': ['Hello there']})
        (self.data / 'chineseS.json').write_text('not json', encoding='utf-8')
        self.extract()
        self.assertEqual(self.rows['Hello there']['dst'], '')
        self.assertEqual(self.report['failed_count'], 1)
        self.assertIn('chineseS.json', load_json(self.project.audit_path)['failed_files'][0]['file'])

    def test_common_troop_and_system_pair_by_context_even_with_repeated_text(self):
        self.write('System.json', dict(terms=dict(commands=['Attack', 'Guard'])))
        self.write('CN/System.json', dict(terms=dict(commands=['攻击', '防御'])))
        self.write('CommonEvents.json', [None, dict(id=4, list=message('Go'))])
        self.write('CN/CommonEvents.json', [dict(id=4, list=message('出发'))])
        self.write('Troops.json', [None, dict(id=9, pages=[dict(list=message('Go'))])])
        self.write('CN/Troops.json', [dict(id=9, pages=[dict(list=message('前进'))])])
        self.write('JP/Text.json', {'menu': 'かばん'})
        self.write('CN/Text.json', {'menu': '背包'})
        self.extract()
        self.assertEqual([(r['file'], r['dst']) for r in self.entries],
                         [('CommonEvents.json', '出发'), ('Troops.json', '前进')])
        self.assert_builtin('Attack', '攻击')
        self.assert_builtin('Guard', '防御')
        self.assert_builtin('かばん', '背包')
        self.assertEqual(self.rows['かばん']['file'], 'JP/Text.json')
        self.assertNotIn('背包', self.rows)
