"""Small CSV excerpts and isolated Unity localization fixtures, no external game paths."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from adapters.unity.adapter import UnityAdapter
from core.common import load_json
from core.library.project import Project


def component(tree):
    return SimpleNamespace(type=SimpleNamespace(name='MonoBehaviour'), read_typetree=lambda: tree)


def string_table(name, lang, entries):
    data = [dict(m_Id=key, m_Localized=value) for key, value in entries]
    return component(dict(m_Name=f'{name}_{lang}', m_LocaleId=dict(m_Code=lang), m_TableData=data))


def text_asset(name, script):
    return SimpleNamespace(type=SimpleNamespace(name='TextAsset'),
                           read=lambda: SimpleNamespace(m_Name=name, m_Script=script))


class UnityLocalizationTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.game = folder / 'demo'
        self.stream = self.game / 'Demo_Data' / 'StreamingAssets'
        self.stream.mkdir(parents=True)
        self.project = Project('demo', projects_dir=folder / 'projects')
        self.project.save_meta(engine='unity', game_dir=str(self.game))
        self.adapter = UnityAdapter()

    def write(self, path, content):
        path.parent.mkdir(parents=True, exist_ok=True)
        if not isinstance(content, str):
            content = json.dumps(content)
        path.write_text(content, encoding='utf-8-sig', newline='')

    def extract(self, objects=None):
        def load(stream):
            result = objects.get(Path(stream.name).name, [])
            if isinstance(result, Exception):
                raise result
            return SimpleNamespace(objects=result)

        module = SimpleNamespace(load=load) if objects is not None else None
        with patch.dict('sys.modules', {'UnityPy': module}):
            self.result = self.adapter.extract(self.project, str(self.game))
        self.audit = load_json(self.project.audit_path)
        return load_json(self.project.ui_path)['items']

    def test_graph_after_eighty_bundles_and_active_catalog(self):
        folder = self.stream / 'aa' / 'Windows'
        for i in range(82):
            self.write(folder / f'{i:03}.bundle', '')
        graph = 'last_graph.asset.bundle'
        old, new = ('json_assets_labels_' + x * 32 + '.bundle' for x in 'ab')
        for name in (graph, old, new):
            self.write(folder / name, '')
        self.write(folder.parent / 'catalog.json', {'m_InternalIds': ['Windows/' + new]})
        node = dict(TextEng='Good morning!', TextChina='早上好！', Name='Ann',
                    Choices=[dict(TextEng='Come in', TextChinaTrad='請進')])
        rows = self.extract({graph: [component(dict(Nodes=[node]))],
                             old: [text_asset('labels', '{"english_text":"Stale","chinese_text":"过期"}')],
                             new: [text_asset('labels', '{"english_text":"Exit","chinese_text":"退出"}')]})
        self.assertEqual({r['text']: r['dst'] for r in rows},
                         {'Good morning!': '早上好！', 'Come in': '請進', 'Exit': '退出'})
        speakers = {r['kind']: r.get('speaker') for r in rows}
        self.assertEqual((speakers['dialogue'], speakers['choice']), ('Ann', None))

    def test_language_ids_and_naninovel_use_keys_instead_of_row_order(self):
        self.write(self.stream / 'locale.bundle', '')
        fields = dict(m_languageKeys=['en', 'zh-CN'], m_languageValues=[87, 4], m_fieldKeys=['exit'],
                      m_fieldValues=[dict(m_keys=[4, 87], m_values=['退出', 'Quit'])])
        en = "; <en> localization document for 'Day1'\n# line_2\nMorning\n# line_1\nEvening\n"
        zh = "; <zh-CN> localization document for 'Day1'\n# line_1\n晚上\n# line_2\n; comment\n早晨\n"
        rows = self.extract({'locale.bundle': [component(fields), text_asset('day', zh), text_asset('day', en)]})
        self.assertEqual({r['text']: r['dst'] for r in rows},
                         {'Quit': '退出', 'Morning': '早晨', 'Evening': '晚上'})

    def test_fallen_collection_and_large_id_not_order_or_row_count(self):
        # Fallen-中英对照标准答案.csv, first pair. Same ID in an unrelated synthetic table.
        table = 'GameEvent_ChapterMissionData'
        key = 37830025216
        files = {
            'localization-string-tables-chinese(simplified)(zh-hans)_assets_all.bundle': [
                string_table(table, 'zh-Hans', [(4, '仅中文版'), (str(key), '酒馆阶级{0}以上')]),
                string_table('UI', 'zh-Hans', [(key, '开始')]),
            ],
            'localization-string-tables-english(en)_assets_all.bundle': [
                string_table(table, 'en', [(key, 'Tavern Rank {0} or higher'), (5, 'Missing')]),
                string_table('UI', 'en', [(key, 'Start')]),
            ],
            'localization-string-tables-japanese(ja)_assets_all.bundle': [
                string_table('UI', 'ja', [(key, 'スタート')]),
            ],
        }
        for filename in files:
            self.write(self.stream / 'aa' / filename, '')
        for i in range(85):
            self.write(self.stream / 'aa' / f'{i}.bundle', '')
        rows = self.extract(files)
        pairs = {row['text']: row['dst'] for row in rows}
        self.assertEqual(pairs, {'Tavern Rank {0} or higher': '酒馆阶级{0}以上', 'Start': '开始', 'Missing': ''})
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]['node'], [table, str(key)])
        self.assertEqual(self.audit['scan']['scan']['limited'], 5)

    def test_ria_five_languages_nested_chat_and_empty_placeholders(self):
        # Ria-game/标准答案清单.csv, broadcast.json chat.1.0
        text = dict(id='chat.1.0', ja='こん', en='hey', ko='안녕', zhCN='嗨', zhTW='嗨')
        self.write(self.stream / 'Content/broadcast.json', dict(chat=[
            dict(sender='Mia', text=text), dict(text=dict(en='', ja='', zhCN='', zhTW='')),
            dict(text=dict(en='Wait', zhCN='', zhTW='等等')), dict(text=dict(en='Later', zhCN='Later')),
        ]))
        self.write(self.stream / 'Content/credits.json', dict(name='制作人员', image='scene.png'))
        self.project.update_cache({'Later': '历史译文'}, source='manual')
        rows = self.extract()
        self.assertFalse(self.result['unitypy_available'])
        self.assertEqual([(r['text'], r['dst']) for r in rows], [('hey', '嗨'), ('Wait', '等等'), ('Later', '')])
        self.assertEqual((rows[0]['kind'], rows[0]['speaker']), ('dialogue', 'Mia'))
        self.assertEqual(rows[0]['translation_source'], 'builtin')
        self.assertEqual(self.project.load_cache()['Later'], '历史译文')

    def test_fox_csv_quotes_column_aliases_and_token_mismatch(self):
        self.write(self.stream / 'Loc/menu.csv', 'Key,Japanese,English,简体中文,繁體中文\n'
                   'a,設定,"Save, exit","保存，退出",儲存離開\n'
                   'b,装備,Equip {0},装备,\n'
                   'c,,"Line one\nLine two","第一行\n第二行",\n')
        self.write(self.stream / 'Loc/other.tsv', 'id\tja\tzh-TW\n1\t帰る\t回家\n')
        self.write(self.stream / 'Loc/config.csv', 'id,name,path\n1,系统资源,Assets/bg.png')
        rows = self.extract()
        self.assertEqual({r['text']: r['dst'] for r in rows}, {
            'Save, exit': '保存，退出', 'Equip {0}': '', 'Line one\nLine two': '第一行\n第二行', '帰る': '回家',
        })

    def test_rebirth_localizedata_by_id_and_path_with_cn_only(self):
        folder = self.stream / 'LocalizeData'
        self.write(folder / 'en/menu.json', [dict(id=2, text='Quit'), dict(id=1, text='Play'), dict(id=3, text='Help')])
        self.write(folder / 'cn/menu.json', [dict(id=1, text='开始'), dict(id=2, text='结束')])
        self.write(folder / 'tw/menu.json', [dict(id=1, text='開始')])
        self.write(folder / '繁體中文/other.json', {'a': '說明'})
        self.write(folder / 'cn/broken.json', '{')
        self.assertEqual({r['text']: r['dst'] for r in self.extract()},
                         {'Play': '开始', 'Quit': '结束', 'Help': '', '說明': '說明'})
        self.assertTrue(self.audit['failed_files'][0]['file'].endswith('broken.json'))

    def test_orgy_dice_textasset_variants_and_embedded_csv(self):
        self.write(self.stream.parent / 'resources.assets', '')
        rows = self.extract({'resources.assets': [
            text_asset('SceneTexts', '[{"id":1,"text":"おはよう"}]'),
            text_asset('SceneTexts_zh', '[{"id":1,"text":"早安"}]'),
            text_asset('SceneTexts_sc', '[{"id":1,"text":"早上好"}]'),
            text_asset('list_jp', 'menu=開く'), text_asset('list_sc', 'menu=打开'),
            text_asset('Loc', 'id,en,zhCN\n1,Menu,菜单'),
        ]})
        self.assertEqual([(r['text'], r['dst']) for r in rows],
                         [('Menu', '菜单'), ('おはよう', '早上好'), ('開く', '打开')])

    def test_soccer_locale_metadata_ignored_field_list_and_failed_bundle_audited(self):
        self.write(self.stream / 'aa/localization-locales_assets_all.bundle', '')
        self.write(self.stream / 'aa/s.event_assets_all.bundle', '')
        self.write(self.stream / 'aa/broken.bundle', '')
        rows = self.extract({
            'localization-locales_assets_all.bundle': [component({'m_Name': 'Chinese (Simplified) (zh)',
                                                                  'm_Identifier': {'m_Code': 'zh'}})],
            's.event_assets_all.bundle': [component({'dialogue': [{'fields': [
                dict(title='ja', value='おはよう'), dict(title='zh', value='早上好')]}]})],
            'broken.bundle': ValueError('invalid header'),
        })
        self.assertEqual([(r['text'], r['dst']) for r in rows], [('おはよう', '早上好')])
        self.assertEqual(self.audit['failed_files'][0]['reason'], 'invalid header')

    def test_ntraholic_selects_chinese_and_shinsai_deduplicates_first_valid(self):
        base = self.game / 'AutoTranslator/Translation'
        for lang in ('en', 'ja', 'ko', 'zh-TW'):
            self.write(base / lang / 'Text/test.txt', 'Only here=其他语言\nSetting=設定')
        self.write(base / 'zh-CN/Text/NextTrans.txt', 'Generated=已有缓存')
        self.write(base / 'zh-CN/Text/_AutoGeneratedTranslations.txt',
                   '//comment=注释\nSetting = \nSetting=设置\nSetting=配置\nA\\=B\\nC=甲\\=乙\\n丙\nWait=Wait')
        rows = self.extract()
        self.assertEqual([(r['text'], r['dst']) for r in rows],
                         [('Setting', '设置'), ('A=B\nC', '甲=乙\n丙'), ('Wait', '')])
        self.assertEqual(rows[0]['translation_source'], 'dictionary')
        self.assertEqual(self.audit['scan']['xunity'], dict(language='hans', duplicates=2, conflicts=1))
        page = self.adapter.localization_preview(str(self.game), limit=1)
        self.assertEqual(page['rows'][0]['dst'], '设置')
        self.assertTrue(page['has_more'])
        page = self.adapter.localization_preview(str(self.game), offset=1)
        self.assertEqual([r['src'] for r in page['rows']], ['A=B\nC'])

    def test_capture_only_and_mtool_share_source_without_discarding_translations(self):
        self.write(self.game / 'BepInEx/Translation/ja/Text/capture.txt', 'Open=開店\nClose=閉店')
        self.write(self.game / 'ManualTransFile.json', {
            'MTool_Meta_DO_NOT_REMOVE': {}, 'Open': '开店', 'Exit': 'Exit', 'Use {0}': '使用',
        })
        rows = self.extract()
        self.assertEqual([(r['text'], r['dst']) for r in rows],
                         [('Open', '开店'), ('Close', ''), ('Open', '开店'), ('Exit', ''), ('Use {0}', '')])
        self.assertEqual(rows[2]['translation_source'], 'mtool')
        self.assertFalse(self.adapter.localization_preview(str(self.game))['rows'])

    def test_unitypy_reads_synthetic_unityfs_string_tables(self):
        # Build a minimal uncompressed UnityFS v6 container and serialized v17 asset in memory.
        import struct
        try:
            from UnityPy.helpers.TypeTreeHelper import TypeTreeNode, write_typetree
            from UnityPy.streams import EndianBinaryWriter
        except ModuleNotFoundError as exc:
            if exc.name == 'UnityPy':
                self.skipTest('UnityPy unavailable in this source checkout')
            raise
        fields = [(0, 'MonoBehaviour', 'Base'), (1, 'string', 'm_Name'),
                  (1, 'LocaleIdentifier', 'm_LocaleId'), (2, 'string', 'm_Code'),
                  (1, 'vector', 'm_TableData'), (2, 'Array', 'Array'), (3, 'int', 'size'),
                  (3, 'StringTableEntry', 'data'), (4, 'SInt64', 'm_Id'), (4, 'string', 'm_Localized')]
        node = TypeTreeNode.from_list([
            dict(m_Level=level, m_Type=kind, m_Name=name, m_TypeFlags=0, m_Index=i, m_MetaFlag=0)
            for i, (level, kind, name) in enumerate(fields)
        ])
        for language, message in [('en', 'Start'), ('zh-Hans', '开始')]:
            payload = EndianBinaryWriter(endian='<')
            tree = dict(m_Name='Menu_' + language, m_LocaleId=dict(m_Code=language),
                        m_TableData=[dict(m_Id=1, m_Localized=message)])
            write_typetree(tree, node, payload)
            metadata = EndianBinaryWriter(endian='<')
            metadata.write_string_to_null('2018.4.0f1')
            metadata.write(struct.pack('<i?ii?h', 19, True, 1, 114, False, 0) + bytes(32))
            node.dump_blob(metadata, 17)
            metadata.write_int(1)
            metadata.align_stream(4)
            metadata.write(struct.pack('<qIIiii', 1, 0, payload.Position, 0, 0, 0) + b'\0')
            offset = 20 + metadata.Position
            asset = struct.pack('>IIII', metadata.Position, offset + payload.Position, 17, offset)
            asset += bytes(4) + metadata.bytes + payload.bytes
            info = bytes(16) + struct.pack('>IIIHIQQI', 1, len(asset), len(asset), 0, 1, 0, len(asset), 4)
            info += b'CAB-test\0'
            header = b'UnityFS\0' + struct.pack('>I', 6) + b'5.x.x\x002018.4.0f1\0'
            size = len(header) + 20 + len(info) + len(asset)
            header += struct.pack('>QIII', size, len(info), len(info), 64)
            (self.stream / f'localization-{language}.bundle').write_bytes(header + info + asset)
        result = self.adapter.extract(self.project, str(self.game))
        self.assertTrue(result['unitypy_available'])
        rows = load_json(self.project.ui_path)['items']
        self.assertEqual([(r['text'], r['dst']) for r in rows], [('Start', '开始')], load_json(self.project.audit_path))

    def test_mtool_exports_translated_and_full_template_from_same_sources(self):
        self.write(self.stream / 'Loc.csv', 'id,src_en,dst_zh\n1,Start,开始\n2,Help,\n3,Start,开始')
        self.extract()
        self.project.update_cache({'Start': '开始游戏'}, source='manual')
        for include_empty in (False, True):
            with self.subTest(include_empty=include_empty):
                report = self.adapter.export_mtool(self.project, include_empty=include_empty)
                expected = {'Start': '开始游戏'}
                if include_empty:
                    expected['Help'] = 'Help'
                self.assertEqual(load_json(report['out']), expected)
                self.assertEqual((report['translated'], report['missing']), (1, 1))

    def test_nani_named_bundles_pair_named_text_assets_by_key(self):
        files = {
            'nani-en_assets_all_fedc.bundle': [text_asset('Episode', 'a=Next\nb=Back')],
            'nani-zh-cn_assets_all_abcd.bundle': [text_asset('Episode', 'b=返回\na=继续')],
        }
        for filename in files:
            self.write(self.stream / 'aa' / filename, '')
        rows = self.extract(files)
        self.assertEqual([(r['text'], r['dst']) for r in rows], [('Next', '继续'), ('Back', '返回')])

    def test_no_binary_reader_reports_failure_and_keeps_plain_entries(self):
        self.write(self.stream / 'aa/menu.bundle', '')
        self.write(self.stream / 'ui.json', {'ui': [{'text': 'Continue', 'zhCN': '继续'}]})
        rows = self.extract()
        self.assertEqual([(r['text'], r['dst']) for r in rows], [('Continue', '继续')])
        self.assertEqual(self.audit['failed_files'][0]['stage'], 'dependency')
        self.assertEqual(self.audit['scan']['scan']['limited'], 1)

    def test_separate_csv_languages_use_ids_even_when_rows_are_reordered(self):
        self.write(self.stream / 'en/settings.csv', 'key,text\na,Play\nb,Load\nc,Back')
        self.write(self.stream / '简体中文/settings.csv', 'key,text\nb,读档\na,开始')
        self.write(self.stream / 'buttons.csv', 'id,en\n1,Help')
        self.write(self.stream / 'dialogs.json', [{'en': 'Good morning'}, {'ja': 'こんにちは'}])
        rows = self.extract()
        self.assertEqual({r['text']: r['dst'] for r in rows}, {
            'Play': '开始', 'Load': '读档', 'Back': '', 'Help': '', 'Good morning': '', 'こんにちは': '',
        })
