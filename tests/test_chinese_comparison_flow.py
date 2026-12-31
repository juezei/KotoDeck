"""Offline extraction, comparison, MTool conversion and saved update ranges."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from adapters import get_adapter
from core.common import load_json, save_json
from core.library.dict_import import apply_dict_import, preview_dict_import
from core.library.export_counts import export_mtool
from core.library.project import Project
from core.translation.budget import estimate_project_translation
from core.translation import translator
from server.workbench_queries import search_entries
from server.routes_translate import handle_project_translate_post


class ChineseComparisonTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.game = self.root / 'copy'
        (self.game / 'game').mkdir(parents=True)
        self.proj = Project('control', projects_dir=self.root / 'projects')
        self.proj.add_or_update_installation(str(self.game), engine='renpy')
        self.adapter = get_adapter('renpy')

    def script(self, *lines):
        path = self.game / 'game/script.rpy'
        path.write_text('label start:\n' + ''.join('    ' + json.dumps(line) + '\n' for line in lines), encoding='utf-8')

    def run_translation(self, scope, answers, **options):
        requests = []

        def reply(_cfg, messages, **_options):
            payload = json.loads(messages[-1]['content'])
            pending = [row for row in payload['lines'] if 'id' in row]
            requests.extend(row['src'] for row in pending)
            return json.dumps([{'id': row['id'], 'dst': answers[row['src']]} for row in pending]), {}

        with patch.object(translator, 'call_llm_with_usage', side_effect=reply):
            result = translator.translate_project(self.proj, dict(engine='llm', rounds=1, workers=1,
                                                  google_fallback=False, translation_scope=scope, **options))
        return result, requests

    def test_bundled_compare_mtool_merge_and_export_round_trip(self):
        self.script('Hello traveler.', 'Watch the door.', 'Keep the window open.', 'Remember your key [key].')
        tl = self.game / 'game/tl/schinese'
        tl.mkdir(parents=True)
        (tl / 'script.rpy').write_text('translate schinese strings:\n    old "Hello traveler."\n    new "你好，旅行者。"\n', encoding='utf-8')
        mtool = self.game / 'ManualTransFile.json'
        save_json(mtool, {'Hello traveler.': '低优先级', 'Watch the door.': '看着门。',
                          'Keep the window open.': '保持窗开着。', 'Remember your key [key].': '控制符丢失'})
        game_files = {p: hashlib.sha256(p.read_bytes()).digest() for p in self.game.rglob('*') if p.is_file()}
        self.proj.update_cache({'Watch the door.': '留意门口。'}, source='manual', status='locked')
        self.adapter.extract(self.proj, str(self.game))
        stats = self.proj.stats()
        self.assertEqual((stats['existing_chinese'], stats['missing']), (3, 1))
        self.assertTrue(stats['has_mtool'])
        self.assertIs(stats['chinese_localization']['has_chinese'], True)
        self.assertEqual(self.proj.get_cached('Hello traveler.'), '你好，旅行者。')
        missing = search_entries(self.proj, '', 'untranslated', 1, 10)
        self.assertEqual([row['src'] for row in missing['items']], ['Remember your key [key].'])
        for project_file, expected in game_files.items():
            self.assertEqual(hashlib.sha256(project_file.read_bytes()).digest(), expected)
        self.proj.update_cache({'Keep the window open.': '把窗留开。'}, source='manual', status='locked')
        exported = export_mtool(self.adapter, self.proj)
        self.assertEqual(load_json(exported['out'])['Keep the window open.'], '把窗留开。')
        new_proj = Project('roundtrip', projects_dir=self.root / 'projects')
        new_proj.save_meta(engine='renpy')
        save_json(new_proj.ui_path, {'items': [{'text': key} for key in load_json(exported['out'])]})
        preview = preview_dict_import(new_proj, exported['out'], reuse_mtool=True)
        outcome = apply_dict_import(new_proj, exported['out'], reuse_mtool=True, preview_token=preview['preview_token'])
        self.assertEqual(outcome['imported'], 3)
        self.assertEqual(new_proj.load_cache(), load_json(exported['out']))
        with self.assertRaisesRegex(ValueError, '游戏目录之外'):
            export_mtool(self.adapter, self.proj, out_path=str(mtool))

    def test_full_retranslation_hides_only_unreplaced_mtool_and_keeps_locks(self):
        self.script('Open the door.', 'Close the gate.', 'Lock the window.')
        save_json(self.game / 'ManualTransFile.json', {'Open the door.': '旧译开门。', 'Close the gate.': '旧译关门。'})
        self.proj.update_cache({'Lock the window.': '人工锁定'}, source='manual', status='locked')
        self.adapter.extract(self.proj, str(self.game))
        self.assertEqual(estimate_project_translation(self.proj, {'translation_scope': 'full'})['missing_lines'], 2)
        result, sent = self.run_translation('full', {'Open the door.': '打开门。', 'Close the gate.': '关上大门。'},
                                            scope_completed={'Close the gate.'})
        self.assertCountEqual(sent, ['Open the door.'])
        self.assertEqual(result['translated'], 1)
        self.assertTrue(self.proj.stats()['mtool_excluded'])
        self.assertNotIn('Close the gate.', self.proj.load_cache())
        self.assertEqual(self.proj.load_archival_cache()['Close the gate.'], '旧译关门。')
        self.assertEqual(self.proj.get_cached('Lock the window.'), '人工锁定')
        result, sent = self.run_translation('missing', {})
        self.assertEqual((result['translated'], sent), (0, []))
        self.assertEqual(estimate_project_translation(self.proj, {})['missing_lines'], 0)
        self.assertEqual(self.proj.get_cached('Close the gate.'), '旧译关门。')

    def test_update_marks_changed_archives_removed_and_only_sends_new(self):
        original = 'I will wait for you outside the castle.'
        changed = 'I will wait for you inside the castle.'
        removed = 'This obsolete notice was deleted.'
        added = 'Please buy three apples at the market.'
        existing_gap = 'Good luck on your journey.'
        self.script(original, removed, existing_gap)
        self.adapter.extract(self.proj, str(self.game))
        self.proj.update_cache({original: '我在城堡外等你。', removed: '已删除的旧提示。'})
        self.script(changed, added, existing_gap)
        self.adapter.extract(self.proj, str(self.game))
        self.adapter.extract(self.proj, str(self.game))
        stats = self.proj.stats()
        self.assertEqual((stats['update_added'], stats['update_changed'], stats['update_removed']), (1, 1, 1))
        audit = load_json(self.proj.audit_path)
        self.assertEqual(audit['archived_sources'][removed]['dst'], '已删除的旧提示。')
        self.assertEqual(self.proj.get_cached(removed), '已删除的旧提示。')
        row, = search_entries(self.proj, '', 'all', 1, 10, update_status='changed')['items']
        self.assertEqual((row['src'], row['previous_src'], row['previous_dst']), (changed, original, '我在城堡外等你。'))
        handler = Mock()
        with patch('server.routes_translate._start_queued_translation', return_value=('task', 'added-queue')) as start:
            self.assertTrue(handle_project_translate_post(handler, self.proj, self.adapter, str(self.game),
                'translate', {'translation_scope': 'added', 'engine': 'google'}, load_settings_fn=dict,
                live_lock=None, live_recent=None, live_overrides=None))
        self.assertEqual(handler._send_json.call_args.args, (200, {'task_id': 'task', 'queue_id': 'added-queue'}))
        self.assertTrue(start.call_args.kwargs['title'].startswith('仅翻译更新新增'))
        self.assertEqual(estimate_project_translation(self.proj, {'translation_scope': 'added'})['missing_lines'], 1)
        result, sent = self.run_translation('added', {added: '请在集市买三个苹果。'})
        self.assertEqual((result['translated'], sent), (1, [added]))
        self.assertIsNone(self.proj.get_cached(existing_gap))
        result, sent = self.run_translation('changed', {changed: '我在城堡里面等你。'})
        self.assertEqual((result['translated'], sent), (1, [changed]))
        self.assertEqual(self.proj.get_cached(original), '我在城堡外等你。')
