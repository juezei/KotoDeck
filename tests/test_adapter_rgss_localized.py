"""BLACKSOULS I/II 短摘录，事件和角色关系均由临时 Marshal 数据重建。"""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from adapters.rpgmaker_rgss.adapter import RPGMakerRGSSAdapter
from core.common import load_json
from core.library.project import Project
from tests.test_adapter_rpgmaker_rgss import _m_arr, _m_dump, _m_long, _m_obj, _m_str


def number(value):
    return b'i' + _m_long(value)


def command(code, *params):
    return _m_obj('RPG::EventCommand', {'@code': number(code), '@parameters': _m_arr(params)})


def message(text, face='', index=0, name=''):
    params = [_m_str(face), number(index), number(0), number(2)]
    if name:
        params.append(_m_str(name))
    return [command(101, *params), *(command(401, _m_str(line)) for line in text.split('\n'))]


def actor(i, name, face, index):
    return _m_obj('RPG::Actor', {'@id': number(i), '@name': _m_str(name), '@face_name': _m_str(face),
                                 '@face_index': number(index)})


class RGSSLocalizedTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.game = root / 'game'
        self.data = self.game / 'Data'
        self.data.mkdir(parents=True)
        self.project = Project('rgss', projects_dir=root / 'projects')
        self.project.save_meta(engine='rpgmaker_rgss', game_dir=str(self.game))
        self.write('System', _m_obj('RPG::System', {}))

    def write(self, name, payload):
        (self.data / (name + '.rvdata2')).write_bytes(_m_dump(payload))

    def extract(self):
        result = RPGMakerRGSSAdapter().extract(self.project, str(self.game))
        self.assertEqual(result['failed_count'], 0)
        scenes = load_json(self.project.contexts_path)['scenes']
        return [row for scene in scenes for row in scene['entries']]

    def common(self, commands):
        self.write('CommonEvents', _m_arr([_m_obj('RPG::CommonEvent', {'@id': number(9), '@list': _m_arr(commands)})]))

    def test_blacksouls_i_face_sheet_namebox_and_untranslated_fragment(self):
        self.write('Actors', _m_arr([actor(1, '小红帽', 'Actor1', 0), actor(2, '米兰达', 'Actor1', 1)]))
        mixed = r'要回想\c[2]米兰达（戏水）\c[0]么か？'
        commands = [*message('「欢迎你。」', 'Actor1', 1), *message('门上着锁…。'), *message('魂不足。'),
                    *message('「谁在这里？」'), *message('【小红帽】「是我。」'), *message(mixed),
                    *message('「请进」', 'Actor1', 3), command(102, _m_arr([_m_str('是'), _m_str('否')]))]
        page = _m_obj('RPG::Event::Page', {'@list': _m_arr(commands)})
        event = _m_obj('RPG::Event', {'@pages': _m_arr([page])})
        self.write('Map112', _m_obj('RPG::Map', {'@events': b'{' + _m_long(1) + number(3) + event,
                                               '@display_name': _m_str('地下牢')}))
        self.project.update_cache({mixed: '原有待修译文'})
        rows = self.extract()
        self.assertEqual([row['kind'] for row in rows], ['dialogue', 'narration', 'system', 'dialogue', 'dialogue',
                                                        'system', 'dialogue', 'choice', 'choice'])
        self.assertEqual((rows[0]['speaker'], rows[0]['speaker_id']), ('米兰达', 'actor_2'))
        self.assertEqual((rows[0]['source']['face_name'], rows[0]['source']['face_index']), ('Actor1', 1))
        self.assertEqual((rows[4]['speaker_id'], rows[4]['dialogue_text']), ('actor_1', '「是我。」'))
        self.assertTrue(all(rows[i]['speaker_id'] is None for i in [1, 2, 3, 5, 6, 7, 8]))
        self.assertEqual(rows[5]['text'], mixed)
        self.assertEqual(rows[5]['dst'], '')
        self.assertTrue(all(r['text'] == r['dst'] for r in rows if r['text'] != mixed))
        ui = load_json(self.project.ui_path)['items']
        self.assertEqual([r['dst'] for r in ui], ['地下牢', '小红帽', '米兰达'])

    def test_blacksouls_ii_japanese_face_chinese_actor_and_battle(self):
        self.write('Actors', _m_arr([actor(3, '梅贝尔', 'メイベル', 0)]))
        first = '「你好。\n\n再见。」'
        self.common([*message(first, 'メイベル'), *message(r'\N[3]「再会。」'),
                     *message('「再见了。」', 'ノーデ（0）'), *message('「你好。」', 'ノーデ（1）'),
                     *message('「何か俺にできることはあるかい？」'),
                     command(102, _m_arr([_m_str(r'\c[5]アリスと爱し合う\c[0]'), _m_str('离开')]))])
        battle = [*message('「縺ｩ縺?＠縺ｦ」', 'メイベル'), *message('「你赢了！」', 'メイベル'),
                  *message('脑中的齿轮声停不下来。\n○\n' + r'\n[1]睁开眼。'),
                  command(105), command(405, _m_str('制作名单'))]
        page = _m_obj('RPG::Troop::Page', {'@list': _m_arr(battle)})
        self.write('Troops', _m_arr([_m_obj('RPG::Troop', {'@id': number(191), '@pages': _m_arr([page])})]))
        rows = self.extract()
        self.assertEqual(len(rows), 10)
        self.assertEqual(rows[0]['dialogue_text'], first)
        self.assertEqual(rows[0]['dst'], first.replace('\n\n', '\n'))
        self.assertEqual([rows[i]['speaker_id'] for i in (0, 1, 7)], ['actor_3'] * 3)
        self.assertEqual(rows[0]['speaker_raw'], 'メイベル')
        self.assertEqual(rows[0]['speaker'], '梅贝尔')
        self.assertEqual([r['speaker_id'] for r in rows[2:4]], ['name:ノーデ'] * 2)
        self.assertEqual([r['dst'] for r in rows[4:7]], ['', '', '离开'])
        self.assertIn('\n○\n' + r'\n[1]', rows[8]['dst'])
        self.assertIsNone(rows[8]['speaker_id'])
        self.assertEqual(rows[9]['kind'], 'narration')
        self.assertEqual(load_json(self.project.audit_path)['ignored_mojibake'], 1)
        cards = load_json(self.project.glossary_path)
        self.assertEqual([card['var'] for card in cards], ['actor_3', 'name:ノーデ'])

    def test_no_guess_for_ambiguous_face_or_japanese_only_data(self):
        self.write('Actors', _m_arr([actor(1, 'アリス', 'Actor2', 0), actor(2, 'シロクマ', 'Actor2', 0)]))
        self.common([*message('「誰ですか？」', 'Actor2'), *message('こんにちは'),
                     *message('「話そう」', name='アリス'), command(102, _m_arr([_m_str('魔法')]))])
        rows = self.extract()
        self.assertIsNone(rows[0]['speaker_id'])
        self.assertIsNone(rows[1]['speaker_id'])
        self.assertEqual(rows[2]['speaker_id'], 'actor_1')
        self.assertTrue(all(not item['dst'] for item in rows))

    def test_mtool_exports_covered_only_or_original_key_template(self):
        self.common([*message('这是中文正文。'), *message('おはようございます。'), *message('こんばんは。')])
        self.extract()
        self.project.update_cache({'こんばんは。': '晚安。'}, source='manual')
        output = self.game.parent / 'ManualTransFile.json'
        adapter = RPGMakerRGSSAdapter()
        result = adapter.export_mtool(self.project, str(output))
        self.assertEqual((result['translated'], result['missing']), (2, 1))
        self.assertEqual(load_json(output), {'这是中文正文。': '这是中文正文。', 'こんばんは。': '晚安。'})
        result = adapter.export_mtool(self.project, str(output), include_empty=True)
        self.assertEqual(result['total'], 3)
        self.assertEqual(load_json(output)['おはようございます。'], 'おはようございます。')
