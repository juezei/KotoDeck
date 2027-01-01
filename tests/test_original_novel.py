"""离线正文提取。真实样本只读取 KD_ORIGINAL_SAMPLES 下的最小快照。"""
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from adapters import detect_adapter, get_adapter
from core.common import iter_source_texts, load_json, save_json
from core.library.project import Project
from tests.original_samples import original_sample
from 测试.官中对照试验.official_comparison.gold_original_novel import read


class OriginalNovelTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.game = Path(temp.name, 'game')
        self.game.mkdir()
        self.project = Project('novel', projects_dir=str(Path(temp.name, 'projects')))

    def extract(self, engine, game=None):
        directory = str(game or self.game)
        self.project.save_meta(game_dir=directory, engine=engine)
        result = get_adapter(engine).extract(self.project, directory)
        self.assertFalse(result.get('skipped'))
        contexts = load_json(self.project.contexts_path)
        ui = load_json(self.project.ui_path)
        return [entry for _, entry in iter_source_texts(contexts, ui)]

    def test_kag_literal_spacing_and_legacy_locked_keys(self):
        script = ('*go\n[wrap text="Fly"]Fly  [wrap text="now."]now.[p]\n'
                  '[button graphic="x.png" hint="Go  back."]')
        path = self.game / 'data' / 'story.ks'
        path.parent.mkdir()
        path.write_text(script.replace('  ', ' '), encoding='utf-8-sig')
        old = self.extract('kirikiri')
        self.assertEqual([row['text'] for row in old], ['Fly now.', 'Go back.'])
        self.project.update_cache({'Fly now.': '出发'}, source='manual', status='locked')
        path.write_text(script + '\n[wrap text="New"]New  [wrap text="day."]day.[p]', encoding='utf-8-sig')
        rows = self.extract('kirikiri')
        self.assertEqual([row['text'] for row in rows], ['Fly now.', 'New  day.', 'Go back.'])
        self.assertEqual([tag['offset'] for tag in rows[0]['tags']], [0, 4, 8])
        self.assertEqual([tag['offset'] for tag in rows[1]['tags']], [0, 5, 9])
        self.assertEqual(self.project.load_cache()['Fly now.'], '出发')
        self.assertIn('Fly now.', self.project.get_locked_keys())
        self.assertEqual(rows, self.extract('kirikiri'))

    def test_nscripter_static_text_choices_and_preview(self):
        path = self.game / '0.txt'
        path.write_bytes(
            b'*define\nrmenu "`Save",save,"`Read",load\ngame\n*start\n'
            b';`ignored\n`[ Fox ]!w50\n;\x81\n`One!w50  day; yes.@/\n`again.\\\n'
            b'`[ Fox ]  [ Owl ]\n`Look!\nbr\n!w100 Over there.\\\n'
            b'select "`Go, now",*go,"`Stay",*stay\n*go\n`again.\\\n'
        )
        self.assertEqual(detect_adapter(str(self.game)).name, 'nscripter')
        rows = self.extract('nscripter')
        self.assertEqual([row['text'] for row in rows], [
            'One  day; yes.', 'again.', 'Look!', 'Over there.', 'Go, now', 'Stay', 'again.', 'Save', 'Read',
        ])
        self.assertEqual([row['speaker'] for row in rows[:4]], ['Fox', 'Fox', 'Fox & Owl', 'Fox & Owl'])
        self.assertEqual([row['branch'] for row in rows if row['kind'] == 'choice'], ['*go', '*stay'])
        self.assertEqual(len({row['position_id'] for row in rows}), len(rows))
        self.assertEqual(rows[0]['raw_text'], 'One!w50  day; yes.@/')
        preview = get_adapter('nscripter').preview(self.game)
        self.assertIn(rows[0]['raw_text'], [row['text'] for row in preview['rows']])
        self.assertEqual(preview['failed_lines'], [7])

    def test_kag_restored_source_uses_locked_key_outside_current_snapshot(self):
        path = self.game / 'data/story.ks'
        path.parent.mkdir()
        path.write_text('Unrelated page.[p]', encoding='utf-8')
        self.extract('kirikiri')
        self.project.update_cache({'Fly now.': '保留人工译文'}, source='manual', status='locked')
        path.write_text('Fly  now.[p]', encoding='utf-8')
        rows = self.extract('kirikiri')
        self.assertEqual([row['text'] for row in rows], ['Fly now.'])
        self.assertEqual(self.project.get_cached('Fly now.'), '保留人工译文')
        self.assertIn('Fly now.', self.project.get_locked_keys())

    def test_nscripter_commands_variables_and_mtool(self):
        path = self.game / '0.txt'
        path.write_text('video notes\n`Unrelated\\\n', encoding='utf-8')
        self.assertFalse(get_adapter('nscripter').detect(str(self.game)))
        script = ('*define\n`Before start\\\ngame\n*start\n'
                  'bg "cloud.png",1\nmov $1,"`variable"\n;select "`Ignore",*no\n'
                  '`Hello $1\\\n`Score %20\\\n`image.png\\\n`#ff0000Tint\\\n'
                  'select $1,*maybe\nselect "`No",*no:goto *other\n'
                  '`A/C is 50% faster.\\\n`...\\\n')
        path.write_text(script, encoding='utf-8-sig')
        save_json(str(self.game / 'ManualTransFile.json'), {'A/C is 50% faster.': '空调提速了。', 'Menu': '菜单'})
        rows = self.extract('nscripter')
        self.assertEqual([row['text'] for row in rows],
                         ['A/C is 50% faster.', '...', 'A/C is 50% faster.', 'Menu'])
        self.assertEqual(self.project.load_cache()['A/C is 50% faster.'], '空调提速了。')
        self.assertTrue(load_json(self.project.audit_path)['gaps'])
        self.project.update_cache({'Menu': '主菜单'}, source='manual', status='locked')
        self.extract('nscripter')
        self.assertEqual(self.project.load_cache()['Menu'], '主菜单')

    def test_native_recovery_preserves_imported_positions_and_context_locks(self):
        (self.game / 'arc.nsa').touch()
        save_json(str(self.game / 'ManualTransFile.json'), {'Shared text': '保留译文', 'Menu': '菜单'})
        before = self.extract('nscripter')
        ids = {row['text']: row['position_id'] for row in before}
        self.project.update_cache({'Shared text': '人工译文'}, source='manual', status='locked')
        (self.game / '0.txt').write_text(
            '*define\nrmenu "`Menu",save\ngame\n*start\n`Shared text\\\n', encoding='utf-8')
        after = self.extract('nscripter')
        imported = [row for row in after if row['raw_type'] == 'nscripter_mtool']
        self.assertEqual({row['text']: row['position_id'] for row in imported}, ids)
        self.assertEqual(sum(row['text'] == 'Shared text' for row in after), 2)
        self.assertEqual(len({row['position_id'] for row in after}), len(after))
        self.assertEqual(self.project.load_cache()['Shared text'], '人工译文')
        self.assertIn('Shared text', self.project.get_locked_keys())

    def test_nscripter_unreadable_retry_keeps_previous_snapshot(self):
        script = self.game / '0.txt'
        script.write_text('*define\ngame\n*start\n`Keep this page.\\\n', encoding='utf-8')
        self.extract('nscripter')
        before = Path(self.project.contexts_path).read_bytes()
        with script.open('wb') as stream:
            stream.truncate((16 << 20) + 1)
        with self.assertRaisesRegex(ValueError, '保留上次成功快照'):
            get_adapter('nscripter').extract(self.project, str(self.game))
        self.assertEqual(Path(self.project.contexts_path).read_bytes(), before)

    def check_sample(self, case, engine, filename, positions, unique):
        root = original_sample(case)
        if not (root / filename).is_file():
            self.skipTest(f'缺少 {case} 快照')
        rows, paths = read({'id': case}, root)
        self.assertEqual(paths, [root / filename])
        self.assertEqual(len(rows), positions)
        self.assertEqual(len({row['position'] for row in rows}), positions)
        self.assertEqual(len({row['src'] for row in rows}), unique)
        self.assertTrue(all(row['src'].strip() and row['dst'] == '' for row in rows))
        self.assertEqual(detect_adapter(str(root)).name, engine)
        entries = self.extract(engine, root)
        expected = Counter((r['file'], int(r['position'].split(':')[1]), r['src'], r['kind'], r.get('speaker') or '')
                           for r in rows)
        found = Counter((e['file'], e['line'], e['text'], e['kind'], e.get('speaker') or '') for e in entries)
        self.assertEqual((sum((expected - found).values()), sum((found - expected).values())), (0, 0))
        self.assertEqual(len({row['position_id'] for row in entries}), positions)
        self.assertEqual(len(self.project.extracted_sources()), unique)
        repeated = self.extract(engine, root)
        self.assertEqual([(e['position_id'], e['text']) for e in repeated],
                         [(e['position_id'], e['text']) for e in entries])
        return root

    def test_remembrance_snapshot(self):
        self.check_sample('remembrance', 'kirikiri', 'true.exe', 5418, 5157)

    def test_maysky_snapshot(self):
        root = self.check_sample('maysky', 'nscripter', '0.txt', 3568, 3328)
        view = get_adapter('nscripter').preview(root)
        self.assertEqual((len(view['rows']), view['unique'], len(view['segments'])), (3559, 3320, 3465))
        self.assertEqual(len(view['failed_lines']), 18)
