"""Fixed offline translation cases. Exercise real task scheduling, prompt payloads and QA."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from core import project, translator
from core.common import save_json
from core.translation.qa import run_qa
from core.translation.translation_protocol import Hints
from server.project_helpers import import_any_dict

WAIT = '美咲が待ってるよ。'
NEW = '美咲はどこ？'
NICK = 'みーちゃん、来て！'
LINES = 'おかえり、[mc]！\n元気？'


class TranslationMatrix(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(project, 'PROJECTS_DIR', root))
        self.proj = project.Project('sample')
        self.proj.save_meta(engine='renpy')
        self.pack = str(Path(root) / 'ManualTransFile.json')
        self.cfg = {'engine': 'llm', 'workers': 1, 'rounds': 1, 'google_fallback': False}
        self.model = self.enterContext(patch.object(translator, 'call_llm_with_usage'))

    def scene(self, label, *lines):
        rows = [{'id': f'{label}-{i}', 'text': text} for i, text in enumerate(lines)]
        save_json(self.proj.contexts_path, {'scenes': [{'scene_id': label, 'entries': rows}]})

    def translate(self, answer, **options):
        self.model.reset_mock()
        self.model.return_value = (answer, {})
        return translator.translate_project(self.proj, {**self.cfg, **options})

    def payload(self):
        self.model.assert_called_once()
        return json.loads(self.model.call_args.args[1][-1]['content'])

    def test_confirmed_name_in_polish_new_chapter_and_qa(self):
        self.scene('first', WAIT)
        save_json(self.proj.glossary_path, [{'name': '美咲'}])
        save_json(self.pack, {'美咲': '美崎', WAIT: '美崎正在进行等待。'})
        import_any_dict(self.proj, str(self.pack), 'polish_base')
        result = self.translate('[{"id":"1","dst":"美崎在等你呢。"}]', polish_all=True)
        self.assertEqual(result['translated'], 1)
        prompt = self.payload()
        self.assertEqual(prompt['lines'][0]['old_dst'], '美崎正在进行等待。')
        self.assertIn('美咲 → 美崎', prompt['characters'])
        self.assertEqual(prompt['terms']['美咲'], '美崎')
        self.assertEqual(self.proj.get_cached(WAIT), '美崎在等你呢。')
        self.assertFalse(run_qa(self.proj)['counts'].get('term_mismatch'))
        self.scene('next', NEW)
        self.translate('[{"id":"1","dst":"美咲在哪儿？"}]', model='second')
        self.assertEqual(self.payload()['terms']['美咲'], '美崎')
        self.assertIn(NEW, [i['src'] for i in run_qa(self.proj)['issues'] if i['category'] == 'term_mismatch'])

    def test_dialogue_only_import_and_incremental_requests(self):
        self.scene('scene', WAIT, LINES)
        save_json(self.pack, {WAIT: '美崎在等你呢。'})
        self.assertEqual(import_any_dict(self.proj, str(self.pack))['imported'], 1)
        answer = '欢迎回来，[mc]！\n还好吗？'
        self.translate(json.dumps([{'id': '1', 'dst': answer}]))
        self.assertEqual([r['src'] for r in self.payload()['lines'] if 'id' in r], [LINES])
        self.assertEqual(self.proj.get_cached(LINES), answer)
        self.translate('[]')
        self.model.assert_not_called()

    def test_missing_token_and_invalid_model_json_never_enter_cache(self):
        self.scene('bad', LINES)
        for raw in ('not-json', '[{"id":"1","dst":"欢迎回来！"}]'):
            with self.subTest(raw=raw):
                res = self.translate(raw)
                self.assertEqual(res['failed'], 1)
                self.assertTrue(res['partial_failure'])
                self.assertNotIn(LINES, self.proj.load_cache())

    def test_nickname_and_latin_word_boundary(self):
        hints = Hints([], {'みーちゃん': '小美', 'Ann': '安'})
        self.assertEqual(hints.build([{'text': NICK + ' Annie'}])[1], {'みーちゃん': '小美'})

    def test_same_text_different_locked_scenes(self):
        rows = [{'src': 'はい。', 'dst': dst, 'scene_id': label, 'speaker': '美咲'}
                for label, dst in [('answer', '是的。'), ('give', '给你。')]]
        self.proj.update_context_cache(rows, source='manual', status='locked')
        for row in rows:
            hit = self.proj.resolve_cached(row['src'], scene_id=row['scene_id'], speaker=row['speaker'])
            self.assertEqual(hit['dst'], row['dst'])
