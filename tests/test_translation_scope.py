"""Offline replay of direction 4 and the recorded My Bully installation."""
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from core import project, translator
from core.common import load_json, save_json
from core.library.runtime_sources import installation_key, record, RuntimeConflict
from core.translation.budget import estimate_project_translation
from core.translation.task_queue import TaskQueueStore
from server import routes_queue, routes_translate


class ScopeFixture(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(project, 'PROJECTS_DIR', str(self.root / 'projects')))
        # Project identity from test_metadata_recorded_samples, cases from direction 4.
        self.proj = project.Project('PC_My_Bully_is_My_Lover_18d2e8')
        self.proj.save_meta(name='My Bully is My Lover', engine='renpy', game_dir=str(self.root / 'a'))
        self.key = installation_key(self.proj.meta)
        self.settings = dict(api_base='', api_key='mock', model='mock', workers=1, batch_size=1,
                             price_input_per_m=1000, price_output_per_m=0)
        self.model = self.enterContext(patch.object(translator, 'call_llm_with_usage'))
        self.enterContext(patch.object(translator, 'call_llm', side_effect=AssertionError))
        self.google = self.enterContext(patch.object(translator, 'google_translate', return_value=''))
        self.store = TaskQueueStore(str(self.root / 'queue.json'))
        self.enterContext(patch.object(routes_queue, 'DEFAULT_TASK_QUEUE', self.store))
        self.seed(['Go'])
        self.success()

    def seed(self, lines):
        entries = [dict(id=str(i), text=line) for i, line in enumerate(lines)]
        save_json(self.proj.contexts_path, {'scenes': [dict(id='sample', entries=entries)]})
        save_json(self.proj.ui_path, {'items': []})

    def success(self):
        self.model.return_value = ('[{"id":"1","dst":"出发"}]', {'prompt_tokens': 1000})

    def post(self, action, **body):
        h = Mock()
        if action == 'resume':
            routes_queue.handle_queue_post(h, '/api/queue/resume', body, load_settings_fn=lambda: self.settings)
        else:
            routes_translate.handle_project_translate_post(
                h, self.proj, Mock(name='adapter'), '', action, body, load_settings_fn=lambda: self.settings,
                live_lock=None, live_recent={}, live_overrides={})
        return h._send_json.call_args.args

    def select(self, texts, **opts):
        record(self.proj, texts, 'ocr', installation=self.key)
        selection = dict(texts=texts, installation=self.key, confirmed=True)
        code, data = self.post('translate', runtime_selection=selection, **opts)
        self.assertEqual(code, 200, data)
        return data['queue_id']

    def execute(self):
        return self.launch.call_args.args[0](None, threading.Event())

    def targets(self):
        return [row['src'] for call in self.model.call_args_list
                for row in json.loads(call.args[1][-1]['content'])['lines'] if 'id' in row]


class TranslationScopeTests(ScopeFixture):
    def setUp(self):
        super().setUp()
        self.launch = self.enterContext(patch.object(routes_queue, 'start_bg_task', return_value='t1'))

    def test_report_repro_and_legacy_file_filter(self):
        save_json(self.proj.failed_path, {'Go': 'error', 'Older failure': 'old'})
        translator.translate_project(self.proj, dict(self.settings, retranslate=self.proj.failed_path))
        self.assertEqual(self.targets(), ['Go'])
        self.assertEqual(load_json(self.proj.failed_path), {'Older failure': 'old'})

    def test_worker_errors_cover_scene_short_ui_and_retranslate(self):
        self.seed(['Go'] * 5 + ['A line of dialogue', 'Context only'])
        save_json(self.proj.ui_path, {'items': [dict(id='ui', text='Save')]})
        selected = ['Go', 'A line of dialogue', 'Save']
        cfg = dict(self.settings, runtime_installation=self.key, scope_sources=selected)
        with patch.object(translator.Translator, 'run', side_effect=RuntimeError('worker')), self.assertLogs('kotodeck.translator'):
            result = translator.translate_project(self.proj, cfg)
            self.assertEqual((len(result['worker_errors']), result['failed']), (3, 3))
            self.assertCountEqual(load_json(self.proj.failed_path), selected)
            self.proj.update_cache({'Save': '旧译'})
            save_json(self.proj.google_path, {'Save': '旧译'})
            result = translator.translate_project(self.proj, dict(self.settings, retranslate=self.proj.google_path))
            self.assertEqual(result['failed'], 1)
            self.assertIn('Save', load_json(self.proj.failed_path))

    def test_context_estimate_uses_recorded_scene_positions_and_legacy_snapshot(self):
        fixtures = Path(__file__).parent / 'fixtures'
        legacy = load_json(fixtures / 'legacy/v095_project/dialogue_contexts.json')
        scene = legacy['scenes'][0]
        # Real position inventory from the repository's Butterfly Soup audit.
        positions = load_json(fixtures / 'text_audit.json')['butterfly']['1_diya.rpy']['dialogue']
        scene['entries'] = [dict(scene['entries'][i % 3], id=str(pos), text=f'{pos} {scene["entries"][i % 3]["text"]}')
                            for i, pos in enumerate(positions[:60])]
        save_json(self.proj.contexts_path, legacy)
        selected = [scene['entries'][35]['text']]
        est = estimate_project_translation(self.proj, self.settings, sources=selected)['estimated']
        self.assertEqual(est['missing_lines'], 1)
        self.assertEqual(est['context_lines'], 38)
        self.assertGreater(est['context_tokens'], 0)
        self.assertGreater(est['input_tokens'], est['context_tokens'])
        self.model.assert_not_called()

    def test_task_retry_requires_preview_and_keeps_old_failures_and_context_out(self):
        self.seed(['Go', 'Older failure', 'Already translated'])
        save_json(self.proj.failed_path, {'Older failure': 'old', 'Obsolete': 'stale'})
        self.proj.update_cache({'Already translated': '已有'}, source='manual', status='locked')
        self.model.return_value = ('[]', {})
        qid = self.select(['Go', 'Go', 'Already translated'])
        result = self.execute()
        self.assertEqual((result['failed'], result['reused']), (1, 1))
        self.assertEqual(set(self.targets()), {'Go'})
        self.model.reset_mock()
        self.success()
        args = dict(source='failed', retry_queue_id=qid, retry_task_id='t1')
        self.assertEqual(self.post('retranslate', **args)[0], 400)
        self.assertEqual(self.post('retranslate', preview=True, **(args | dict(retry_task_id='t2')))[0], 409)
        status, preview = self.post('retranslate', preview=True, **args)
        self.assertEqual(status, 200, preview)
        self.assertEqual(preview['texts'], ['Go'])
        self.assertEqual(self.launch.call_count, 1)
        self.model.assert_not_called()
        self.launch.return_value = 't2'
        status, data = self.post('retranslate', **args, confirmed=True, preview_token=preview['preview_token'])
        self.assertEqual(status, 200, data)
        self.assertEqual(self.execute()['failed'], 0)
        self.assertEqual(self.targets(), ['Go'])
        self.assertEqual(load_json(self.proj.failed_path), {'Older failure': 'old', 'Obsolete': 'stale'})
        self.assertEqual(self.post('retranslate', **args, confirmed=True, preview_token=preview['preview_token'])[0], 409)
        self.assertEqual(self.launch.call_count, 2)

    def test_project_preview_excludes_stale_and_cached_and_rechecks_on_confirm(self):
        self.seed(['Go', 'New', 'Cached'])
        self.proj.update_cache({'Cached': '保留'}, source='manual', status='locked')
        save_json(self.proj.failed_path, dict(Go='failed', Cached='old', Other='obsolete'))
        args = dict(source='failed')
        status, preview = self.post('retranslate', **args, preview=True)
        self.assertEqual(status, 200, preview)
        self.assertEqual(preview['texts'], ['Go'])
        save_json(self.proj.failed_path, dict(Go='failed', New='new'))
        self.assertEqual(self.post('retranslate', **args, confirmed=True, preview_token=preview['preview_token'])[0], 409)
        self.launch.assert_not_called()
        self.model.assert_not_called()
        _, preview = self.post('retranslate', **args, preview=True)
        status, data = self.post('retranslate', **args, confirmed=True, preview_token=preview['preview_token'])
        self.assertEqual(status, 200, data)
        self.execute()
        self.assertEqual(self.targets(), ['Go', 'New'])

    def test_generic_ocr_budget_pause_restart_and_new_limit(self):
        self.proj.save_meta(engine='generic')
        self.seed([])
        save_json(self.proj.ui_path, {'items': [dict(id=str(i), text=s, file=f'ocr-{i}')
                                                 for i, s in enumerate(['Go', 'Next', 'Outside'])]})
        qid = self.select(['Go', 'Next'], budget_limit_cny=0.5)
        self.assertEqual(self.store.list_items()[0]['status'], 'running')
        self.assertEqual(self.post('resume', queue_id=qid)[0], 409)
        paused = self.execute()
        self.assertTrue(paused['paused_by_budget'])
        self.assertEqual((paused['estimated']['batches'], paused['actual_cost_cny']), (2, 1))
        self.assertEqual(self.targets(), ['Go'])
        restarted = TaskQueueStore(self.store.path)
        self.assertEqual(restarted.list_items()[0]['status'], 'paused_budget')
        with patch.object(routes_queue, 'DEFAULT_TASK_QUEUE', restarted):
            for limit in (-1, float('nan'), float('inf'), True, 'bad'):
                self.assertEqual(self.post('resume', queue_id=qid, budget_limit_cny=limit)[0], 400)
            status, data = self.post('resume', queue_id=qid, budget_limit_cny=2)
            self.assertEqual(status, 200, data)
            result = self.execute()
            self.assertEqual(self.post('resume', queue_id=qid)[0], 409)
        self.assertEqual(self.targets(), ['Go', 'Next'])
        self.assertEqual((result['translated'], result['budget_limit_cny'], result['queue_cost_cny']), (1, 2, 2))
        self.assertEqual(restarted.get(qid)['actual_usage']['prompt_tokens'], 2000)
        self.assertEqual(restarted.get(qid)['status'], 'done')

    def test_restart_rejects_changed_context_same_text_and_stale_report(self):
        qid = self.select(['Go'])
        self.store.recover_interrupted(force=True)
        self.seed(['Go', 'Different context'])
        self.assertEqual(self.post('resume', queue_id=qid)[0], 409)
        self.proj.save_meta(text_primary_installation=self.key,
                            text_extractions={self.key: {'engine': 'renpy', 'stale': True}})
        self.assertEqual(self.post('resume', queue_id=qid)[0], 409)
        self.assertEqual(self.store.get(qid)['status'], 'interrupted')
        self.assertEqual(self.launch.call_count, 1)
        self.model.assert_not_called()

    def test_switch_away_and_back_during_request_discards_late_cache_and_report(self):
        self.select(['Go'])
        save_json(self.proj.failed_path, {'Old': 'prior'})

        def switch(*_):
            self.proj.save_meta(game_dir=str(self.root / 'b'))
            self.proj.save_meta(game_dir=str(self.root / 'a'))
            return self.model.return_value

        self.model.side_effect = switch
        with self.assertRaises(RuntimeConflict):
            self.execute()
        self.assertFalse(self.proj.get_cached('Go'))
        self.assertFalse(self.proj.list_context_entries())
        self.assertEqual(load_json(self.proj.failed_path), {'Old': 'prior'})
        self.assertEqual(self.model.call_count, 1)

    def test_reused_extraction_id_does_not_promote_context_to_target(self):
        save_json(self.proj.contexts_path, {'scenes': [dict(id='sample', entries=[
            dict(id='same', text='Go'), dict(id='same', text='Other')])]})
        self.select(['Go'], batch_size=5)
        result = self.execute()
        self.assertEqual(self.targets(), ['Go'])
        self.assertEqual(result['estimated']['context_lines'], 1)
        self.assertFalse(self.proj.get_cached('Other'))

    def test_recorded_charlie_lines_check_quote_and_partial_worker_failure(self):
        # Verbatim Ren'Py sample from desktop/tests/unit/runtimeObservations.test.ts.
        lines = ["Charlie's parents' house always smelled of reheated coffee and machine oil.",
                 'Charlie always said no, and always ended up saying yes.']
        self.seed(lines)
        record(self.proj, lines, 'runtime_missed', installation=self.key)
        from server.routes_runtime_records import handle_project_runtime_records
        handler = Mock()
        request = dict(op='estimate', texts=lines, installation=self.key)
        handle_project_runtime_records(handler, self.proj, 'runtime-observations', request,
                                       load_settings_fn=lambda: self.settings)
        status, quote = handler._send_json.call_args.args
        self.assertEqual(status, 200)
        selection = dict(installation=self.key, texts=lines, selection_token=quote['selection_token'])
        self.assertEqual(self.post('translate', runtime_selection=selection)[0], 400)
        selection['confirmed'] = True
        changed = dict(selection, texts=lines[:1])
        self.assertEqual(self.post('translate', runtime_selection=changed)[0], 409)
        self.launch.assert_not_called()
        self.model.assert_not_called()
        self.assertEqual(self.post('translate', runtime_selection=selection)[0], 200)
        real_prepare = translator.prepare_line

        def prepare(item, *args):
            if item['src'] == lines[1]:
                raise RuntimeError('second batch crashed')
            return real_prepare(item, *args)

        with patch.object(translator, 'prepare_line', side_effect=prepare), self.assertLogs('kotodeck.translator'):
            result = self.execute()
        self.assertEqual(self.targets(), lines[:1])
        self.assertEqual((result['translated'], result['failed']), (1, 1))
        self.assertEqual(result['estimated'], quote['estimated'])
        self.assertEqual(result['estimated']['context_lines'], 2)
        self.assertEqual(result['actual_cost_cny'], 1)
        self.assertEqual(list(load_json(self.proj.failed_path)), lines[1:])
        self.assertEqual(self.store.get(result['queue_id'])['failed_sources'], lines[1:])
        handler.reset_mock()
        routes_queue.handle_queue_get(handler, '/api/queue', 'include_finished=1&summary=1')
        public = handler._send_json.call_args.args[1]['items'][0]
        self.assertEqual(public['failed_count'], 1)
        self.assertNotIn('payload', public)
        self.assertNotIn('failed_sources', public)
        self.assertEqual(public['report']['estimated'], quote['estimated'])

    def test_interrupted_retry_cannot_change_selection_or_repeat_success(self):
        self.seed(['Go', 'Next', 'Other'])
        save_json(self.proj.failed_path, {'Go': 'failed', 'Next': 'failed'})
        _, preview = self.post('retranslate', source='failed', preview=True)
        _, task = self.post('retranslate', source='failed', preview_token=preview['preview_token'],
                            confirmed=True, budget_limit_cny=1)
        self.assertTrue(self.execute()['paused_by_budget'])
        qid = task['queue_id']
        original = self.store.get(qid)['payload']
        # A cache reset after a paused attempt must not expand its remaining work.
        self.proj.save_cache({})
        for context in self.proj.list_context_entries():
            self.proj.delete_context_entry(context['context_hash'])
        save_json(self.proj.failed_path, {'Next': 'failed', 'Other': 'old'})
        selection = dict(original['retry_selection'], texts=['Other'])
        self.store.update(qid, payload=dict(original, retry_selection=selection))
        self.assertEqual(self.post('resume', queue_id=qid, budget_limit_cny=0)[0], 409)
        self.store.update(qid, payload=original)
        self.assertEqual(self.post('resume', queue_id=qid, budget_limit_cny=0)[0], 200)
        self.execute()
        self.assertEqual(self.targets(), ['Go', 'Next'])
        self.assertEqual(load_json(self.proj.failed_path), {'Other': 'old'})

    def test_resume_conflict_restores_paused_state_and_original_budget(self):
        self.seed(['Go', 'Next'])
        qid = self.select(['Go', 'Next'], budget_limit_cny=1)
        self.execute()
        self.launch.side_effect = routes_queue.TaskConflictError('busy')
        self.assertEqual(self.post('resume', queue_id=qid, budget_limit_cny=3)[0], 409)
        current = self.store.get(qid)
        self.assertEqual((current['status'], current['budget_limit_cny'], current['task_id']), ('paused_budget', 1, 't1'))
        self.assertEqual(self.targets(), ['Go'])
        self.assertEqual(self.post('translate')[0], 409)
        self.assertEqual(len(self.store.list_items()), 1)

    def test_legacy_scoped_queue_cannot_widen_to_project(self):
        selection = dict(installation=self.key, texts=['Go'], confirmed=True)
        item = self.store.enqueue(project_id=self.proj.id, title='Old', action='translate',
                                  payload={'runtime_selection': selection}, status='interrupted')
        self.assertEqual(self.post('resume', queue_id=item['id'])[0], 409)
        self.launch.assert_not_called()
        self.model.assert_not_called()

    def test_legacy_queue_missing_scope_never_rebinds_to_active_installation(self):
        for action, payload in [('translate', {}), ('auto-pipeline', {}), ('retranslate', {'source': 'failed'})]:
            with self.subTest(action=action):
                row = dict(id='legacy', project_id=self.proj.id, action=action, task_id='old',
                           payload=payload, status='interrupted')
                save_json(self.store.path, {'schema_version': 1, 'items': [row]})
                self.assertEqual(self.post('resume', queue_id=row['id'])[0], 409)
                self.assertEqual(self.store.get('legacy'), row)
        self.launch.assert_not_called()

    def test_damaged_selection_never_becomes_project_retry_or_resume(self):
        self.seed(['Go', 'Older failure'])
        qid = self.select(['Go'])
        self.model.return_value = ('[]', {})
        self.execute()
        item = self.store.get(qid)
        payload = item['payload']
        payload.pop('runtime_selection')
        self.store.update(qid, payload=payload)
        args = dict(source='failed', retry_task_id='t1', retry_queue_id=qid, preview=True)
        self.assertEqual(self.post('retranslate', **args)[0], 409)
        payload.pop('selection_kind')
        self.store.update(qid, status='interrupted', payload=payload)
        self.assertEqual(self.post('resume', queue_id=qid)[0], 409)
        self.assertEqual(self.launch.call_count, 1)

    def test_resolved_failure_removed_while_retry_queued_is_not_resent(self):
        self.seed(['Go', 'Older failure'])
        self.model.return_value = ('[]', {})
        qid = self.select(['Go'])
        self.execute()
        self.model.reset_mock()
        args = dict(source='failed', retry_task_id='t1', retry_queue_id=qid)
        _, preview = self.post('retranslate', preview=True, **args)
        _, retry = self.post('retranslate', confirmed=True, preview_token=preview['preview_token'], **args)
        save_json(self.proj.failed_path, {'Older failure': 'prior'})
        self.execute()
        self.model.assert_not_called()
        self.assertEqual(self.store.get(retry['queue_id'])['report']['translated'], 0)
        self.assertEqual(load_json(self.proj.failed_path), {'Older failure': 'prior'})

    def test_fatal_request_preserves_previous_success_and_records_only_failed_batch(self):
        self.seed(['Go', 'Next', 'Later'])
        save_json(self.proj.failed_path, {'Older failure': 'keep', 'Go': 'prior'})
        self.model.side_effect = [self.model.return_value, translator.NonRetryableHTTP('401')]
        qid = self.select(['Go', 'Next', 'Later'])
        with self.assertRaises(translator.NonRetryableHTTP):
            self.execute()
        self.assertEqual(self.targets(), ['Go', 'Next'])
        self.assertEqual(set(load_json(self.proj.failed_path)), {'Older failure', 'Next'})
        self.assertEqual(self.store.get(qid)['failed_sources'], ['Next'])
        self.assertEqual(self.proj.get_cached('Go'), '出发')

    def test_damaged_failed_map_is_not_overwritten_or_deleted(self):
        path = Path(self.proj.failed_path)
        path.write_bytes(b'{"Older failure": "partial')
        self.select(['Go'])
        with self.assertRaises(ValueError):
            self.execute()
        self.assertEqual(path.read_bytes(), b'{"Older failure": "partial')
        self.model.assert_not_called()
        self.google.assert_not_called()

    def test_manual_translation_arriving_during_request_wins_in_both_caches(self):
        def manual(*_):
            self.proj.update_cache({'Go': '人工确认'}, source='manual', status='locked')
            return self.model.return_value

        self.model.side_effect = manual
        self.select(['Go'])
        self.execute()
        self.assertEqual(self.proj.get_cached('Go'), '人工确认')
        self.assertEqual(self.proj.list_context_entries(), [])

    def test_installation_round_trip_blocks_task_preview_and_resume(self):
        self.seed(['Go', 'Next'])
        self.model.return_value = ('[]', {'prompt_tokens': 1000})
        qid = self.select(['Go', 'Next'], budget_limit_cny=1)
        self.assertTrue(self.execute()['paused_by_budget'])
        a = self.proj.add_or_update_installation(str(self.root / 'a'), engine='renpy')
        b = self.proj.add_or_update_installation(str(self.root / 'b'), engine='renpy', activate=False)
        self.proj.activate_installation(b['id'])
        self.proj.activate_installation(a['id'])
        self.assertEqual(self.proj.extracted_sources(), ('Go', 'Next'))
        self.assertEqual(self.post('resume', queue_id=qid)[0], 409)
        self.assertEqual(self.post('retranslate', source='failed', preview=True, retry_task_id='t1', retry_queue_id=qid)[0], 409)
        self.assertEqual(self.launch.call_count, 1)
        self.assertEqual(self.targets(), ['Go'])

    def test_restart_before_terminal_checkpoint_skips_success_after_cache_clear(self):
        self.seed(['Go', 'Next'])
        qid = self.select(['Go', 'Next'])

        def crash_after_commit(*_):
            raise RuntimeError('crash before terminal queue update')

        with patch.object(translator.Translator, 'save_outcome', side_effect=crash_after_commit):
            self.model.side_effect = [self.model.return_value, translator.NonRetryableHTTP('401')]
            with self.assertRaisesRegex(RuntimeError, 'crash before terminal'):
                self.execute()
        self.assertEqual(self.store.get(qid)['completed_sources'], ['Go'])
        self.store.update(qid, status='running')
        self.proj.save_cache({})
        for context in self.proj.list_context_entries():
            self.proj.delete_context_entry(context['context_hash'])
        restarted = TaskQueueStore(self.store.path)
        self.model.side_effect = None
        self.model.reset_mock()
        with patch.object(routes_queue, 'DEFAULT_TASK_QUEUE', restarted):
            self.assertEqual(self.post('resume', queue_id=qid)[0], 200)
            self.execute()
        self.assertEqual(self.targets(), ['Next'])

    def test_pipeline_resume_cannot_reextract_changed_installation_inputs(self):
        a = self.root / 'a'
        a.mkdir()
        self.seed(['Go', 'Next'])
        save_json(self.proj.failed_path, {'Older failure': 'prior'})
        self.proj.save_meta(text_extractions={self.key: {'fingerprint': 'original'}})
        with patch('server.translation_retry.get_adapter') as adapter, patch('core.library.extraction.fingerprint') as fingerprint:
            fingerprint.return_value = 'original'
            cfg = routes_queue.build_translate_cfg(self.proj, {'budget_limit_cny': 1}, self.settings)
            _, qid = routes_queue.start_queued_translation(
                self.proj, 'auto-pipeline', dict(auto_mount=False, auto_profiles=False, auto_terms=False),
                cfg, self.settings, title='Isolated pipeline', queue_store=self.store)
            self.assertTrue(self.execute()['paused_by_budget'])
            self.assertEqual(self.post('resume', queue_id=qid, budget_limit_cny=2)[0], 200)
            fingerprint.return_value = 'changed'
            with self.assertRaisesRegex(RuntimeConflict, '需要重新提取'):
                self.execute()
            adapter.return_value.extract_with_progress.assert_not_called()
            adapter.return_value.install_hook.assert_not_called()
        self.assertEqual(self.targets(), ['Go'])
        self.assertEqual(load_json(self.proj.failed_path), {'Older failure': 'prior'})

    def test_cache_write_failure_still_records_target_and_preserves_unrelated_failures(self):
        save_json(self.proj.failed_path, {'Older failure': 'prior'})
        qid = self.select(['Go'])
        with patch.object(project.Project, 'update_cache', side_effect=OSError('write failed')), self.assertLogs('kotodeck.translator'):
            with self.assertRaisesRegex(OSError, 'write failed'):
                self.execute()
        self.assertFalse(self.proj.get_cached('Go'))
        failed = load_json(self.proj.failed_path)
        self.assertEqual(failed['Older failure'], 'prior')
        self.assertIn('write failed', failed['Go'])
        self.assertEqual(self.store.get(qid)['failed_sources'], ['Go'])
        self.assertEqual(self.store.get(qid).get('completed_sources', []), [])

    def test_empty_upgrade_target_scope_dispatches_nothing(self):
        self.assertEqual(translator.translate_project(self.proj, dict(self.settings, scope_sources=[]))['total_items'], 0)
        self.model.assert_not_called()
