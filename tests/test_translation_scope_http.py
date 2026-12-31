"""Replay through the HTTP registry and real task threads with isolated storage and mock models."""
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import threading
import time
from unittest.mock import patch

from core import translator
from core.common import load_json, save_json
from core.library.runtime_sources import record
from core.translation.budget import load_usage_ledger
from core.translation.task_queue import TaskQueueStore
from server import app, routes_queue, tasks
from tests.test_translation_scope import ScopeFixture


class TranslationScopeHttpTests(ScopeFixture):
    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(tasks, 'TASKS', {}))
        self.enterContext(patch.object(app, '_load_settings', return_value=self.settings))
        server = self.enterContext(ThreadingHTTPServer(('127.0.0.1', 0), app.Handler))
        self.port = server.server_port
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(server.shutdown)

    def request(self, action, body=None, status=200):
        path = action if action.startswith('/') else f'/api/projects/{self.proj.id}/{action}'
        conn = HTTPConnection('127.0.0.1', self.port, timeout=5)
        try:
            payload = json.dumps(body) if body is not None else None
            conn.request('POST' if payload else 'GET', path, payload,
                         {'X-NT-Token': app.API_TOKEN, 'Content-Type': 'application/json'})
            response = conn.getresponse()
            data = json.loads(response.read())
            self.assertEqual(response.status, status, data)
            return data
        finally:
            conn.close()

    def finish(self, launch, status='done'):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            view = self.request('/api/tasks/' + launch['task_id'])
            if view['status'] != 'running':
                self.assertEqual(view['status'], status, view)
                self.assertEqual(view['queue_id'], launch['queue_id'])
                return view['result']
            time.sleep(0.01)
        self.fail('Local translation did not terminate')

    def quote(self, *lines):
        if self.proj.meta['engine'] == 'renpy':
            record(self.proj, lines, 'runtime_missed', installation=self.key)
        selection = dict(installation=self.key, texts=list(lines))
        quote = self.request('runtime-observations', dict(selection, op='estimate'))
        selection.update(confirmed=True, selection_token=quote['selection_token'])
        return {'runtime_selection': selection}, quote['estimated']

    def test_retry_original_attempt_with_context_and_history(self):
        self.seed(['Go', 'Older failure', 'Next'])
        save_json(self.proj.failed_path, {'Older failure': 'old', 'Obsolete': 'old'})
        body, estimate = self.quote('Go', 'Go', 'Next')
        self.request('translate', {'runtime_selection': dict(body['runtime_selection'], confirmed=False)}, 400)
        self.request('translate', body['runtime_selection'], 400)
        self.request('retranslate', {'source': 'failed'}, 400)
        self.request('translate', {'source': 'failed'}, 400)
        self.request('retranslate', {'retry_task_id': 'missing', 'preview': True}, 400)
        self.assertEqual(self.request('/api/tasks')['tasks'], [])
        self.model.assert_not_called()
        self.google.assert_not_called()
        self.model.side_effect = [self.model.return_value, translator.NonRetryableHTTP('401')]
        launch = self.request('translate', body)
        report = self.finish(launch, 'error')
        self.assertEqual(report['estimated'], estimate)
        self.assertEqual((report['translated'], report['failed'], report['actual_cost_cny']), (1, 1, 1))
        self.assertEqual(self.targets(), ['Go', 'Next'])
        args = dict(source='failed', retry_queue_id=launch['queue_id'], retry_task_id=launch['task_id'])
        self.request('retranslate', dict(args, retry_task_id='other', preview=True), 409)
        self.request('retranslate', dict(args, preview=True, retry_queue_id=''), 409)
        preview = self.request('retranslate', dict(args, preview=True))
        self.assertEqual(preview['texts'], ['Next'])
        self.assertIn('401', preview['reasons']['Next'])
        self.assertEqual(preview['estimated']['context_lines'], 2)
        self.assertEqual(self.request('retranslate', dict(source='failed', preview=True))['texts'], ['Older failure', 'Next'])
        self.model.side_effect = None
        self.model.reset_mock()
        retry = dict(args, confirmed=True, preview_token=preview['preview_token'])
        result = self.finish(self.request('retranslate', retry))
        self.assertEqual(result['estimated'], preview['estimated'])
        self.request('retranslate', retry, 409)
        self.assertEqual(self.targets(), ['Next'])
        payload = json.loads(self.model.call_args.args[1][-1]['content'])
        context = payload.get('previous_lines', []) + [row for row in payload['lines'] if 'id' not in row]
        self.assertEqual([row['src'] for row in context], ['Go', 'Older failure'])
        estimated = result['estimated']
        self.assertEqual(estimated['context_chars'], sum(len(row['src']) + len(row.get('dst', '')) for row in context))
        self.assertEqual((estimated['context_tokens'], estimated['context_cost_cny'], estimated['cost_cny']),
                         (36, 0.036, 0.051))
        self.assertEqual(load_usage_ledger(self.proj)['total_cost_cny'], 2)
        self.assertEqual(load_json(self.proj.failed_path), {'Older failure': 'old', 'Obsolete': 'old'})

    def test_three_worker_shapes_keep_only_approved_failures_through_retry_pause_and_restart(self):
        line = 'Charlie always said no, and always ended up saying yes.'
        self.seed(['Go'] * 5 + [line, 'Older failure'])
        save_json(self.proj.ui_path, {'items': [{'id': 'ui', 'text': 'Save'}]})
        save_json(self.proj.failed_path, {'Older failure': 'old'})
        body, estimate = self.quote('Go', line, 'Save')
        self.assertEqual(estimate['batches'], 3)
        with (
            patch.object(translator.Translator, 'run', side_effect=RuntimeError('worker stopped')),
            self.assertLogs('kotodeck.translator'),
        ):
            launch = self.request('translate', body)
            report = self.finish(launch)
        self.assertEqual((report['failed'], len(report['worker_errors'])), (3, 3))
        self.model.assert_not_called()
        tasks.TASKS.clear()
        routes_queue.DEFAULT_TASK_QUEUE = TaskQueueStore(self.store.path)
        args = dict(source='failed', retry_queue_id=launch['queue_id'], retry_task_id=launch['task_id'])
        preview = self.request('retranslate', dict(args, preview=True))
        self.assertCountEqual(preview['texts'], ['Go', line, 'Save'])
        self.assertEqual(preview['estimated'], estimate)
        self.assertEqual(set(preview['reasons']), set(preview['texts']))
        for reason in preview['reasons'].values():
            self.assertIn('worker stopped', reason)
        retry = dict(args, confirmed=True, preview_token=preview['preview_token'], budget_limit_cny=1)
        queued = self.request('retranslate', retry)
        paused = self.finish(queued)
        self.assertEqual((paused['translated'], paused['failed'], paused['paused_by_budget']), (1, 0, True))
        self.assertEqual(self.targets(), ['Go'])
        self.proj.update_cache({'Save': '已保存'}, source='manual', status='locked')
        routes_queue.DEFAULT_TASK_QUEUE = TaskQueueStore(self.store.path)
        resumed = self.request('/api/queue/resume', dict(queue_id=queued['queue_id'], budget_limit_cny=2))
        result = self.finish(resumed)
        self.assertEqual(self.targets(), ['Go', line])
        self.assertEqual(result['estimated']['missing_lines'], 1)
        self.assertEqual(result['estimated']['context_lines'], 6)
        self.assertEqual((result['failed'], result['queue_cost_cny']), (0, 2))
        self.assertEqual(self.proj.get_cached('Save'), '已保存')
        self.assertEqual(load_json(self.proj.failed_path)['Older failure'], 'old')
        self.assertEqual(self.request('retranslate', dict(args, preview=True))['texts'], [])

    def test_changed_tariff_or_previously_reused_target_requires_another_quote(self):
        self.seed(['Go', 'No'])
        self.proj.update_cache({'No': '否'})
        body, _ = self.quote('Go', 'No')
        for invalid in [-1, True, float('nan'), float('inf'), 10 ** 400]:
            self.request('translate', dict(body, budget_limit_cny=invalid), 400)
        self.settings['price_input_per_m'] = 2000
        self.request('translate', body, 409)
        self.settings['price_input_per_m'] = 1000
        self.proj.save_cache({'Go': '走'})
        self.request('translate', body, 409)
        self.assertEqual(self.request('/api/queue')['items'], [])
        self.model.assert_not_called()

    def test_directed_retranslation_resumes_only_unfinished_cached_targets(self):
        self.seed(['Go', 'Next'])
        old = {'Go': '旧译一', 'Next': '旧译二'}
        self.proj.update_cache(old, source='google')
        save_json(self.proj.google_path, old)
        launch = self.request('retranslate', dict(source='google', budget_limit_cny=1))
        self.assertTrue(self.finish(launch)['paused_by_budget'])
        self.assertEqual(self.targets(), ['Go'])
        next_run = self.request('/api/queue/resume', dict(queue_id=launch['queue_id'], budget_limit_cny=0))
        self.assertEqual(self.finish(next_run)['queue_cost_cny'], 2)
        self.assertEqual(self.targets(), ['Go', 'Next'])

    def test_resume_uses_each_new_limit_and_only_remaining_targets(self):
        self.seed(['Go', 'Next', 'Later', 'Cached', 'Older failure'])
        self.proj.update_cache({'Cached': '旧译'})
        body, _ = self.quote('Go', 'Next', 'Later', 'Cached')
        launch = self.request('translate', dict(body, budget_limit_cny=0.5))
        first = self.finish(launch)
        self.assertTrue(first['paused_by_budget'])
        self.proj.save_cache({})
        for row in self.proj.list_context_entries():
            self.proj.delete_context_entry(row['context_hash'])
        routes_queue.DEFAULT_TASK_QUEUE = TaskQueueStore(self.store.path)
        tasks.TASKS.clear()
        queue = self.request('/api/queue?summary=1')['items'][0]
        self.assertNotIn('payload', queue)
        resume = dict(queue_id=queue['id'], budget_limit_cny=1)
        second = self.finish(self.request('/api/queue/resume', resume))
        self.assertTrue(second['paused_by_budget'])
        self.assertEqual(second['estimated']['missing_lines'], 2)
        self.assertEqual(second['queue_cost_cny'], 2)
        last = self.finish(self.request('/api/queue/resume', {'queue_id': queue['id']}))
        self.assertEqual((last['estimated']['missing_lines'], last['budget_limit_cny']), (1, 1))
        self.assertFalse(last['paused_by_budget'])
        self.assertEqual(last['queue_cost_cny'], 3)
        self.assertEqual(last['queue_usage']['prompt_tokens'], 3000)
        self.assertEqual(self.targets(), ['Go', 'Next', 'Later'])
        self.request('/api/queue/resume', resume, 409)

    def test_generic_ocr_ui_prices_match_quote_guard_and_ledger(self):
        self.proj.save_meta(engine='generic')
        self.seed([])
        self.settings.update(role_profile_ids={'ui': 'u'}, llm_profiles=[dict(id='u', model='ui', price_input_per_m=2000)])
        record(self.proj, ['Go', 'Next'], 'ocr', installation=self.key)
        for text in ['Go', 'Next']:
            self.request('runtime-observations', dict(installation=self.key, source='ocr', confirm=text))
        body, estimate = self.quote('Go')
        self.assertEqual(estimate['cost_cny'], 0.028)
        result = self.finish(self.request('translate', body))
        self.assertEqual(result['estimated'], estimate)
        self.assertEqual(self.model.call_args.args[0]['model'], 'ui')
        self.assertEqual(self.targets(), ['Go'])
        self.assertEqual(result['actual_cost_cny'], 2)
        self.assertEqual(load_usage_ledger(self.proj)['total_cost_cny'], 2)

    def test_same_stamp_changed_snapshot_and_install_switch_block_resume(self):
        self.seed(['Go', 'Next', 'Older failure'])
        body, _ = self.quote('Go', 'Next')
        launch = self.request('translate', dict(body, budget_limit_cny=1))
        self.assertTrue(self.finish(launch)['paused_by_budget'])
        resume = {'queue_id': launch['queue_id']}
        path = Path(self.proj.contexts_path)
        original, stamp = path.read_bytes(), path.stat()
        path.write_bytes(original.replace(b'Older', b'Other'))
        os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        self.request('/api/queue/resume', resume, 409)
        path.write_bytes(original)
        os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        self.proj.save_meta(game_dir=str(self.root / 'b'))
        self.request('/api/queue/resume', resume, 409)
        self.request('translate', body, 409)
        self.assertEqual(self.targets(), ['Go'])
        self.assertFalse(self.proj.get_cached('Next'))
