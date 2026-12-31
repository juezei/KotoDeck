"""Living With Sister 的明文片段与同构临时安装。"""
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from adapters.wolf.adapter import WolfAdapter
from core.common import iter_source_texts, load_json
from core.library.project import Project
from core.library.wolf_extraction import translation_ui
from core.translation.translation_jobs import build_jobs, job_sources


class WolfLocalizedTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(TemporaryDirectory()))
        self.game = root / 'game'
        self.game.mkdir()
        self.project = Project('wolf', projects_dir=root / 'projects')
        self.project.save_meta(engine='wolf', game_dir=str(self.game))
        self.adapter = WolfAdapter()

    def write(self, name, text, encoding='utf-8'):
        path = self.game / 'Data' / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding=encoding)
        return path

    def extract(self, language='auto'):
        return self.adapter.extract(self.project, str(self.game), source_language=language)

    def rows(self):
        contexts = load_json(self.project.contexts_path)
        ui = load_json(self.project.ui_path)
        return [item for _, item in iter_source_texts(contexts, ui)]

    def test_living_with_sister_blocks_dlc_and_language_choice(self):
        # 标准答案-抽样核对.csv 中的三条短句。多行和 DLC 为同构替代内容。
        pairs = {
            'Akatsuki.txt': ('アカツキ', '拂晓'),
            'Answer11.txt': ('戦場が広がっている', '广阔的战场'),
            'Bath15.txt': (r'\Eお風呂に入った。', r'\E洗完澡了。'),
            'MainScenario02-12.txt': ('妹\n「おはよう」', '妹妹\n「早上好」'),
            'DLC/Answer11.txt': ('帰る', '回家'),
        }
        for name, (ja, zh) in pairs.items():
            self.write('Japanese/' + name, ja)
            self.write('Chinese/' + name, zh)
        self.write('English/Akatsuki.txt', 'Dawn')
        self.write('Chinese/DLC/extra.txt', '独立的中文')
        self.write('Chinese_backup/Bath15.txt', '错误目录')
        result = self.extract()
        self.assertEqual(result['effective_language'], 'ja')
        self.assertEqual(result['coverage']['text']['scanned'], 11)
        self.assertEqual(result['coverage']['text']['skipped_language'], 1)
        self.assertEqual(result['languages']['zh']['scanned'], 6)
        self.assertEqual((result['choice_count'], result['dialogue_count']), (2, 1))
        self.assertEqual((result['unique_sources'], result['existing_translations'], result['untranslated']), (6, 6, 0))
        self.assertEqual(result['coverage_summary']['gaps'], [])
        rows = {row['text']: row for row in self.rows()}
        for key, (ja, zh) in pairs.items():
            self.assertEqual(rows[ja]['dst'], zh)
            self.assertEqual(rows[ja]['translation_file'], 'Data/Chinese/' + key)
            self.assertEqual(rows[ja]['translation_source'], 'builtin')
        self.assertEqual(rows['独立的中文']['dst'], '独立的中文')
        bath = rows[pairs['Bath15.txt'][0]]
        self.assertEqual((bath['kind'], bath['dialogue_text']), ('narration', 'お風呂に入った。'))
        self.assertIsNone(bath['speaker_id'])
        self.assertEqual(rows['妹\n「おはよう」']['speaker_id'], 'name:妹')
        self.assertEqual(self.extract('en')['existing_translations'], 1)
        self.assertEqual([(row['text'], row['dst']) for row in self.rows()], [('Dawn', '拂晓')])
        self.assertEqual(self.extract('zh')['existing_translations'], 6)
        self.assertTrue(all(row['text'] == row['dst'] for row in self.rows()))
        self.assertFalse(self.extract('unlocalized')['retained'])
        self.assertEqual(self.rows(), [])

    def test_path_line_and_token_alignment_no_cached_dst(self):
        self.write('Japanese/words.json', json.dumps({'a': 'はい', 'b': ['いいえ', '戻る']}))
        self.write('Chinese/words.json', json.dumps({'b': ['否'], 'a': '是'}))
        self.write('Japanese/lines.txt', '一つ\n\n二つ\n三つ')
        self.write('Chinese/lines.txt', '一个\n多余\n\n三个', encoding='gb18030')
        self.write('Japanese/Scene1.txt', r'\E宝物は\v[1]')
        self.write('Chinese/Scene1.txt', r'\E宝物是\v[2]')
        self.project.update_cache({'戻る': '原有缓存'})
        result = self.extract()
        self.assertEqual(result['untranslated'], 2)
        self.assertEqual({r['text']: r['dst'] for r in self.rows()}, {
            'はい': '是', 'いいえ': '否', '戻る': '', '一つ': '一个', '二つ': '', '三つ': '三个', r'\E宝物は\v[1]': '',
        })

    def test_plain_chinese_and_missing_translation_in_chinese_directory(self):
        self.write('Chinese/lines.txt', '已经翻译。\n未翻訳の行')
        self.write('Chinese/SceneA.txt', '这是正文。')
        result = self.extract('zh')
        self.assertEqual((result['translation_total'], result['existing_translations'], result['untranslated']), (3, 2, 1))
        self.assertEqual(result['skipped_localized'], 0)
        self.assertEqual(self.project.stats()['missing'], 1)
        self.assertEqual({r['text']: r['dst'] for r in self.rows()},
                         {'已经翻译。': '已经翻译。', '未翻訳の行': '', '这是正文。': '这是正文。'})

    def test_mtool_builtin_priority_locked_repeat_and_retranslation(self):
        self.write('Japanese/lines.txt', 'おはよう\n夕暮れ\n行こう\n開ける\n知ってる')
        self.project.update_cache({'おはよう': '旧机翻'}, source='mtool')
        self.project.update_cache({'夕暮れ': '手工'}, source='manual')
        self.project.update_cache({'行こう': '锁定'}, source='mtool', status='locked')
        self.project.update_cache({'開ける': '保留精翻'}, source='builtin')
        mtool = {'おはよう': '机翻', '知ってる': '知道', 'Other': '其他', 'Empty': 'Empty'}
        (self.game / 'ManualTransFile.json').write_text(json.dumps(mtool), encoding='utf-8')
        # 空行必须占据原来的行号。
        self.write('Chinese/lines.txt', '早上好\n傍晚\n出发\n打开\n\n')
        result = self.extract()
        self.assertEqual((result['imported_builtin'], result['imported_existing']), (1, 2))
        self.assertEqual((result['existing_translations'], result['untranslated']), (6, 1))
        self.assertEqual(self.project.load_cache(), {'おはよう': '早上好', '夕暮れ': '手工', '行こう': '锁定',
                                                     '開ける': '保留精翻', '知ってる': '知道', 'Other': '其他'})
        meta = self.project.get_cache_meta()
        self.assertEqual(meta['おはよう']['source'], 'builtin')
        self.assertEqual(meta['知ってる']['source'], 'mtool')
        self.assertEqual(meta['行こう']['status'], 'locked')
        rows = {r['text']: r for r in self.rows()}
        self.assertEqual(rows['夕暮れ']['dst'], '傍晚')
        self.assertEqual(rows['知ってる']['translation_source'], 'mtool')
        self.assertEqual(rows['Empty']['dst'], '')
        repeated = self.extract()
        self.assertEqual((repeated['imported_builtin'], repeated['imported_existing']), (0, 0))
        ui = translation_ui(load_json(self.project.ui_path))
        jobs = build_jobs(load_json(self.project.contexts_path), ui, self.project.load_cache(), {},
                          done_set=self.project.get_locked_keys())
        self.assertEqual({s for job in jobs for s in job_sources(job)}, {'おはよう', '開ける', '知ってる', 'Other', 'Empty'})

    def test_incremental_after_runtime_and_rollback(self):
        self.write('message.txt', '这是中文正文。')
        runtime = dict(installation='tmp', texts={'Running': 'ocr'})
        compare = Mock()
        self.enterContext(patch.dict(sys.modules, {'core.library.text_updates': SimpleNamespace(compare_snapshot=compare)}))
        with patch('core.library.wolf_extraction.read_runtime', return_value=runtime):
            result = self.extract()
        compare.assert_called_once()
        proj, contexts, ui, audit, coverage = compare.call_args.args
        self.assertIs(proj, self.project)
        self.assertIs(coverage, result['coverage_summary'])
        self.assertEqual([item['text'] for item in ui['items']], ['这是中文正文。', 'Running'])
        self.assertEqual(coverage['total_positions'], 2)
        self.assertEqual(contexts['scenes'], [])
        self.assertEqual(audit['coverage_summary'], coverage)
        prior = self.rows()
        self.write('message.txt', '这是中文正文。\n新的正文。')
        (self.game / 'ManualTransFile.json').write_text(json.dumps({'Test': '测试'}), encoding='utf-8')
        original = self.project.update_cache

        def fail_second(mapping, **kwargs):
            if kwargs['source'] == 'mtool':
                raise OSError('interrupted')
            return original(mapping, **kwargs)

        with patch.object(self.project, 'update_cache', side_effect=fail_second), self.assertRaises(OSError):
            self.extract()
        self.assertEqual(self.project.load_cache(), {'这是中文正文。': '这是中文正文。'})
        self.assertEqual(self.rows(), prior)
        compare.reset_mock()
        self.write('message.txt', '')
        (self.game / 'ManualTransFile.json').unlink()
        self.assertTrue(self.extract()['retained'])
        compare.assert_not_called()
