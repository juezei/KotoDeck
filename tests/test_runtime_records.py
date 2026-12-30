"""Runtime review API regressions, including a read-only real Ren'Py sample."""
import http.server
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch
import urllib.error
import urllib.request

from PIL import Image

from adapters import get_adapter
from core.common import load_json, save_json
from core.library import project as project_module
from core.ocr import runtime_observer
from core.project import Project
from core.translation.name_locks import name_conflicts_path
from core.runtime.launch_service import launch_game_project
from core.runtime.mount_sync import compute_project_mount_digest, sync_mounted_hook
from core.translation.translation_jobs import build_jobs
from core.translator import translate_project
from server import app
from server.routes_queue import start_queued_translation


class RuntimeRecordsTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        project_root = self.root / 'projects'
        self.enterContext(patch.object(project_module, 'PROJECTS_DIR', str(project_root)))
        self.project = Project('runtime_test')
        self.game = self.root / 'game_a'
        self.game.mkdir()
        self.key = self.project.add_or_update_installation(str(self.game), engine='renpy')['id']
        self.srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), app.Handler)
        self.addCleanup(self.srv.server_close)
        thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.srv.shutdown)
        self.addCleanup(runtime_observer.reset_runtime_ocr, self.project.dir)
        self.enterContext(patch.object(app, 'RUNTIME_RATE_BUCKETS', {}))
        self.llm = self.enterContext(patch('core.translator.call_llm', side_effect=AssertionError('capture called model')))
        self.google = self.enterContext(patch('core.translator.google_translate', side_effect=AssertionError('capture called Google')))

    def post(self, body, action='runtime-observations', *, admin=True):
        path = action if action.startswith('/') else f'/api/projects/{self.project.id}/{action}'
        headers = {'Content-Type': 'application/json'}
        if admin:
            headers['X-NT-Token'] = app.API_TOKEN
        req = urllib.request.Request(f'http://127.0.0.1:{self.srv.server_port}{path}',
                                     data=json.dumps(body).encode(), method='POST', headers=headers)
        try:
            result = urllib.request.urlopen(req, timeout=10)
        except urllib.error.HTTPError as exc:
            result = exc
        with result:
            return result.code, json.load(result)

    def op(self, op, **kwargs):
        return self.post(dict(op=op, installation=self.key, **kwargs))

    def approve(self, row):
        return self.post(dict(installation=row['installation'], confirm=row['text'],
                              source=row['source'], region=row['region']))

    def test_real_renpy_script_review_scoped_estimate_and_reextract(self):
        samples = Path(os.environ.get('KOTODECK_REAL_SAMPLES') or 'D:/download/KotoDeck测试')
        source = samples / 'renpy8-charlies-trial/TheCharliesTrial-1.0-linux/game/script.rpy'
        if not source.is_file():
            self.skipTest('The Charlie’s Trial 的真实 Ren’Py 脚本不可用')
        original = source.read_bytes()
        (self.game / 'game').mkdir()
        shutil.copyfile(source, self.game / 'game/script.rpy')
        adapter = get_adapter('renpy')
        adapter.extract(self.project, str(self.game))
        static = self.project.extracted_sources()
        initial_coverage = self.project.stats()['coverage_summary']
        self.assertGreater(len(static), 100)
        existing, narrated = static[:2]
        novel = 'A line observed only during play.'
        self.project.update_cache({existing: '已译'}, source='manual', status='locked')
        missed = self.game / 'nexttrans_missed.json'
        save_json(missed, {existing: '', narrated: '', novel: ''})
        save_json(self.game / 'game/nexttrans_missed.json', {novel: ''})
        before = missed.read_bytes()
        code, res = self.op('refresh')
        self.assertEqual((code, res['result']['imported']), (200, 3))
        rows = {r['text']: r for r in res['items']}
        self.assertEqual([rows[s]['status'] for s in (existing, narrated, novel)],
                         ['check_mount', 'untranslated', 'missing_static'])
        self.assertEqual(self.op('refresh')[1]['items'], res['items'])
        self.assertNotIn(novel, self.project.extracted_sources())
        self.assertEqual(self.op('estimate', texts=[novel])[0], 409)
        self.assertEqual(self.approve(rows[novel])[0], 200)
        self.assertEqual(self.approve(rows[existing])[0], 200)
        self.assertEqual(self.project.stats()['total_unique'], len(static) + 1)
        self.assertEqual(self.project.extracted_sources().count(novel), 1)
        code, estimate = self.op('estimate', texts=[novel, novel, narrated, existing])
        self.assertEqual((code, estimate['missing_lines'], estimate['total_chars']),
                         (200, 2, len(novel) + len(narrated)))
        adapter.extract(self.project, str(self.game))
        self.assertEqual(self.project.extracted_sources().count(novel), 1)
        coverage = self.project.stats()['coverage_summary']
        self.assertEqual(coverage['total_positions'], initial_coverage['total_positions'] + 1)
        self.assertEqual(coverage['source_counts']['runtime_missed'], 1)
        self.assertEqual(self.project.get_cached(existing), '已译')
        self.assertEqual(missed.read_bytes(), before)
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(self.op('export')[1]['export']['items'][0]['installation'], self.key)
        self.assertEqual(self.op('clear', confirm=False)[0], 400)
        self.assertEqual(self.op('clear', confirm=True)[1]['total'], 0)
        self.assertEqual(self.op('refresh')[1]['total'], 0)
        self.assertEqual(self.project.extracted_sources().count(novel), 1)
        self.llm.assert_not_called()
        self.google.assert_not_called()

    def test_renpy_exit_reads_original_install_even_after_switch(self):
        exe = self.game / 'dummy.exe'
        exe.touch()
        manager = Mock()
        manager.launch.return_value = {'pid': 123}
        launch_game_project(self.project, settings={'auto_mount_on_launch': False}, process_manager=manager)
        manager.launch.assert_called_once()
        on_exit = manager.launch.call_args.kwargs['on_exit']
        second = self.root / 'game_b'
        second.mkdir()
        other = self.project.add_or_update_installation(str(second), engine='renpy')['id']
        save_json(self.game / 'nexttrans_missed.json', {'A only': ''})
        on_exit(self.project, 15)
        on_exit(self.project, 15)
        self.assertEqual(self.post({})[1]['total'], 0)
        self.assertEqual(self.op('refresh')[0], 409)
        self.project.activate_installation(self.key)
        self.assertEqual(self.post({})[1]['items'][0]['count'], 1)
        self.assertEqual(self.post({'installation': other})[0], 409)
        self.assertEqual(self.project.extracted_sources(), ())
        self.assertEqual(self.op('pause', paused=True)[1]['paused'], True)
        save_json(self.game / 'nexttrans_missed.json', {'A only': '', 'Paused': ''})
        self.assertEqual(self.op('refresh')[1]['result']['status'], 'paused')
        self.assertEqual(self.op('pause', paused=False)[1]['paused'], False)
        self.assertEqual(self.op('refresh')[1]['result']['imported'], 1)

    def test_loopback_existing_paths_and_ambiguous_install(self):
        loop = '/api/runtime/translate'
        self.enterContext(patch.dict(os.environ, {'NEXTTRANS_STRICT_RUNTIME_TOKEN': '0'}))
        self.enterContext(patch.object(app, '_load_settings', return_value={'capture_missed': True}))
        self.project = Project('legacy_loopback')
        self.key = self.project.add_or_update_installation(str(self.game), engine='rpgmaker')['id']
        self.project.update_cache({'Known cache key': '已知'}, source='manual', status='locked')
        req = dict(project_id=self.project.id, texts=['Known cache key', 'Missed dialogue', '\ud800'])
        versioned = dict(req, installation=self.key, source='rpgmaker')
        self.assertEqual(self.post(versioned, loop, admin=False)[0], 401)
        self.assertEqual(self.post(dict(versioned, runtime_token='无效'), loop, admin=False)[0], 403)
        self.assertEqual(self.post({})[1]['total'], 0)
        code, res = self.post(req, loop, admin=False)
        self.assertEqual((code, res['translations'], res['newly_translated']), (200, {'Known cache key': '已知'}, 0))
        rows = {row['text']: row for row in self.post({})[1]['items']}
        self.assertEqual(rows['Missed dialogue']['source'], 'rpgmaker')
        self.assertEqual(rows['Missed dialogue']['status'], 'missing_static')
        self.assertEqual(self.post(req, loop)[0], 200)
        self.assertEqual({row['count'] for row in self.post({})[1]['items']}, {1})
        self.assertNotIn('Missed dialogue', self.project.extracted_sources())
        self.project.set_engine('tyrano')
        self.assertEqual(self.post(req, loop)[0], 200)
        self.assertEqual({r['source'] for r in self.post({})[1]['items']}, {'rpgmaker'})
        self.op('pause', paused=True)
        self.post(dict(req, texts=['Pause check']), loop)
        self.assertEqual(self.post({})[1]['total'], 2)
        second = self.root / 'game_b'
        second.mkdir()
        other = self.project.add_or_update_installation(str(second), engine='tyrano')['id']
        self.post(req, loop)
        self.assertEqual(self.post({})[1]['total'], 0)
        self.project.remove_installation(self.key)
        self.assertTrue(self.post({})[1]['loopback_available'])
        self.post(req, loop)
        self.assertEqual(self.post({'installation': other})[1]['total'], 0)
        self.llm.assert_not_called()
        self.google.assert_not_called()

    def test_existing_loopback_mount_refreshes_once_when_loader_settings_change(self):
        for engine in ('rpgmaker', 'tyrano'):
            with self.subTest(engine=engine):
                root = self.root / engine
                (root / 'data').mkdir(parents=True)
                if engine == 'rpgmaker':
                    save_json(root / 'data/System.json', {})
                    (root / 'js').mkdir()
                    (root / 'js/plugins.js').write_text('var $plugins = [];')
                else:
                    (root / 'index.html').write_text('<html><body></body></html>')
                key = self.project.add_or_update_installation(str(root), engine=engine)['id']
                self.project.save_meta(hook_installed=True, mounted_cache_digest=compute_project_mount_digest(self.project))

                def sync(**kwargs):
                    return sync_mounted_hook(self.project, only_if_stale=True, **kwargs)['action']

                self.assertEqual(sync(), 'not_mounted')
                mounted = get_adapter(engine).install_hook(self.project, str(root))
                loader = Path(mounted.get('plugin') or mounted['loader'])
                loader.write_text('// legacy')
                self.assertEqual(sync(), 'remounted')
                self.assertIn(key, loader.read_text(encoding='utf-8'))
                self.assertEqual(sync(), 'up_to_date')
                self.assertEqual(sync(capture_missed=False), 'remounted')
                self.assertIn('var CAPTURE_MISSED = false;', loader.read_text(encoding='utf-8'))
                self.assertEqual(sync(capture_missed=False), 'up_to_date')

    def test_generated_mv_mz_and_tyrano_loaders_use_active_installation(self):
        if not shutil.which('node'):
            self.skipTest('Node.js is required to exercise the generated loaders')
        self.enterContext(patch.dict(os.environ, {'NEXTTRANS_STRICT_RUNTIME_TOKEN': '1'}))
        settings = {'capture_missed': True}
        self.enterContext(patch.object(app, '_load_settings', return_value=settings))
        loop = '/api/runtime/translate'
        known, missed = '翻訳済みです', '未翻訳の会話です'
        payloads = []
        for version, engine, layout in (('mv', 'rpgmaker', 'www'), ('mz', 'rpgmaker', '.'),
                                         ('tyrano', 'tyrano', '.')):
            with self.subTest(version=version):
                game = self.root / version
                root = game / layout
                (root / 'data').mkdir(parents=True)
                if engine == 'rpgmaker':
                    save_json(root / 'data/System.json', {})
                else:
                    (root / 'index.html').write_text('<html><body></body></html>', encoding='utf-8')
                install = self.project.add_or_update_installation(str(game), engine=engine)['id']
                adapter = get_adapter(engine)
                mounted = adapter.install_hook(self.project, str(game))
                loader = mounted.get('plugin') or mounted['loader']
                self.assertTrue(Path(loader).is_relative_to(root))
                self.project.update_cache({known: '已有译文'}, source='manual', status='locked')
                response = {'translations': {known: '已有译文'}}
                requests, displayed = self.run_loader(loader, engine, [known, missed], response)
                self.assertEqual(displayed, ['已有译文', missed])
                [body] = requests
                self.assertEqual((body['installation'], body['source'], body['texts']),
                                 (install, engine, [known, missed]))
                self.assertEqual(self.post(dict(body, runtime_token=''), loop, admin=False)[0], 401)
                self.assertEqual(self.post(dict(body, runtime_token='wrong'), loop, admin=False)[0], 403)
                self.assertEqual(self.post(body, loop, admin=False),
                                 (200, dict(ok=True, translations=response['translations'], newly_translated=0)))
                rows = {row['text']: row for row in self.post({})[1]['items']}
                self.assertEqual([rows[text]['status'] for text in (known, missed)], ['check_mount', 'missing_static'])
                self.assertEqual({row['count'] for row in rows.values()}, {1})
                for old in payloads:
                    self.assertEqual(self.post(old, loop, admin=False)[1]['translations'], response['translations'])
                self.assertEqual(self.post({})[1]['items'], list(rows.values()))
                self.assertEqual(self.post({'op': 'pause', 'installation': install, 'paused': True})[0], 200)
                self.post(dict(body, texts=['Paused sample']), loop, admin=False)
                self.assertEqual(self.post({})[1]['total'], 2)
                self.post({'op': 'pause', 'installation': install, 'paused': False})
                settings['capture_missed'] = False
                self.post(dict(body, texts=['Disabled sample']), loop, admin=False)
                settings['capture_missed'] = True
                self.post(dict(body, capture_missed=False, texts=['Loader disabled']), loop, admin=False)
                self.assertEqual(self.post({})[1]['total'], 2)
                payloads.append(body)
        self.project.activate_installation(payloads[0]['installation'])
        self.assertEqual(self.post({})[1]['total'], 2)
        self.assertEqual({row['source'] for row in self.post({})[1]['items']}, {'rpgmaker'})
        self.llm.assert_not_called()
        self.google.assert_not_called()

    @staticmethod
    def run_loader(loader, engine, texts, response):
        harness = """
const fs = require('fs');
const [loader, engine, texts, response] = process.argv.slice(1);
const pending = [], requests = [];
let displayed = [];
global.setTimeout = cb => pending.push(cb);
global.XMLHttpRequest = function () {
    this.open = method => { this.method = method; };
    this.overrideMimeType = this.setRequestHeader = () => {};
    this.send = body => {
        this.readyState = 4;
        this.status = 200;
        this.responseText = this.method === 'GET' ? '{}' : response;
        if (this.method === 'POST') {
            requests.push(JSON.parse(body));
            this.onreadystatechange();
        }
    };
};
global.Game_Message = function () {};
Game_Message.prototype.add = val => displayed.push(val);
global.Window_Base = function () {};
global.DataManager = {};
const textTag = {start: pm => displayed.push(pm.val)};
global.window = {TYRANO: {kag: {ftag: {master_tag: {text: textTag}}}}};
eval(fs.readFileSync(loader, 'utf8'));
const message = new Game_Message();
const show = val => engine === 'tyrano' ? textTag.start({val}) : message.add(val);
for (let i = 0; i < 2; i++) {
    displayed = [];
    JSON.parse(texts).forEach(show);
    while (pending.length && requests.length < 5) pending.shift()();
}
console.log(JSON.stringify([requests, displayed]));
"""
        args = ['node', '-e', harness, loader, engine, json.dumps(texts), json.dumps(response)]
        proc = subprocess.run(args, capture_output=True, encoding='utf-8', check=True, timeout=10)
        return json.loads(proc.stdout)

    def test_charlie_ocr_suggests_one_unambiguous_match_without_changing_the_key(self):
        from core.library.runtime_sources import record
        original = "Charlie's parents' house always smelled of reheated coffee and machine oil."
        observed = original.replace('oil.', 'oi1．')
        ambiguous = 'Charlie always said no, and always ended up saying yes.'
        sources = [original, ambiguous, ambiguous.replace('yes.', 'yes?')]
        save_json(self.project.ui_path, {'items': [{'text': src} for src in sources]})
        record(self.project, [observed, ambiguous.replace('yes.', 'yes!')], 'ocr')
        rows = {row['text']: row for row in self.op('list')[1]['items']}
        self.assertEqual(rows[observed]['similar'], original)
        self.assertEqual(rows[observed]['status'], 'ocr_review')
        self.assertFalse(rows[ambiguous.replace('yes.', 'yes!')]['similar'])
        self.assertNotIn(observed, self.project.extracted_sources())

    def test_local_ocr_session_stability_dedup_and_clear(self):
        img = Image.new('L', (32, 16), color=255)
        image = io.BytesIO()
        img.save(image, format='PNG')
        self.enterContext(patch.object(runtime_observer, '_focused', return_value=True))
        capture = self.enterContext(patch.object(runtime_observer, 'native_capture_screen_box', return_value=image.getvalue()))
        recognize = self.enterContext(patch.object(runtime_observer, 'native_ocr_bytes', return_value={'text': 'Observed text'}))
        self.assertEqual(self.op('ocr-tick', session='never-started')[0], 409)
        self.assertEqual(self.op('ocr-start', box=[1, 2])[0], 400)
        self.assertEqual(self.op('ocr-start', box={'x1': 0, 'y1': 0, 'x2': 10, 'y2': 12})[0], 200)
        session = self.op('ocr-start', box=[0, 0, 100, 100])[1]['session']
        self.assertEqual(self.op('ocr-tick', session=session)[1]['status'], 'stabilizing')
        self.assertEqual(self.op('ocr-tick', session=session)[1]['status'], 'recorded')
        self.assertEqual(self.op('ocr-tick', session=session)[1]['status'], 'unchanged')
        self.assertEqual(recognize.call_count, 1)
        self.assertEqual(self.op('ocr-stop', session=session)[1]['status'], 'stopped')
        self.assertEqual(self.op('ocr-tick', session=session)[0], 409)
        self.assertEqual(capture.call_count, 3)
        row = self.post({})[1]['items'][0]
        self.assertEqual((row['count'], row['status'], self.project.extracted_sources()), (1, 'ocr_review', ()))
        session = self.op('ocr-start', box=[10, 10, 110, 110])[1]['session']
        self.op('ocr-tick', session=session)
        self.op('ocr-tick', session=session)
        self.assertEqual(self.post({})[1]['total'], 2)
        self.assertEqual(self.approve(row)[1]['pending_count'], 1)
        self.assertEqual(self.op('clear', confirm=True)[1]['total'], 0)
        self.assertEqual(self.op('ocr-tick', session=session)[0], 409)
        self.assertEqual(self.project.extracted_sources(), ('Observed text',))
        self.llm.assert_not_called()
        self.google.assert_not_called()

    def test_ocr_drops_inflight_when_install_switches_back(self):
        img = io.BytesIO()
        Image.new('L', (32, 16)).save(img, format='PNG')
        self.enterContext(patch.object(runtime_observer, '_focused', return_value=True))
        self.enterContext(patch.object(runtime_observer, 'native_capture_screen_box', return_value=img.getvalue()))
        entered, resume = threading.Event(), threading.Event()

        def recognize(*_args, **_kwargs):
            entered.set()
            resume.wait(5)
            return {'text': 'From old session'}

        self.enterContext(patch.object(runtime_observer, 'native_ocr_bytes', side_effect=recognize))
        session = self.op('ocr-start', box=[0, 0, 100, 100])[1]['session']
        self.op('ocr-tick', session=session)
        result = []
        worker = threading.Thread(target=lambda: result.append(self.op('ocr-tick', session=session)))
        worker.start()
        try:
            self.assertTrue(entered.wait(2))
            self.assertEqual(self.op('ocr-tick', session=session)[1]['status'], 'busy')
            second = self.root / 'game_b'
            second.mkdir()
            self.project.add_or_update_installation(str(second), engine='renpy')
            self.project.activate_installation(self.key)
        finally:
            resume.set()
            worker.join(5)
        self.assertEqual(result[0][0], 409)
        self.assertEqual(self.post({})[1]['items'], [])

    def test_ocr_unfocused_or_native_unavailable_stays_local(self):
        focus = self.enterContext(patch.object(runtime_observer, '_focused', return_value=False))
        capture = self.enterContext(patch.object(runtime_observer, 'native_capture_screen_box', return_value=None))
        recognize = self.enterContext(patch.object(runtime_observer, 'native_ocr_bytes', return_value=None))
        session = self.op('ocr-start', box=[0, 0, 100, 100])[1]['session']
        self.assertEqual(self.op('ocr-tick', session=session)[1]['status'], 'paused_unfocused')
        capture.assert_not_called()
        focus.return_value = True
        self.assertEqual(self.op('ocr-tick', session=session)[1]['status'], 'native_unavailable')
        img = io.BytesIO()
        Image.new('L', (32, 16)).save(img, format='PNG')
        capture.return_value = img.getvalue()
        self.assertEqual(self.op('ocr-tick', session=session)[1]['status'], 'stabilizing')
        self.assertEqual(self.op('ocr-tick', session=session)[1]['status'], 'native_unavailable')
        self.assertEqual(self.post({})[1]['total'], 0)
        recognize.assert_called_once()
        self.llm.assert_not_called()
        self.google.assert_not_called()

    def test_active_project_guard_and_ocr_lifecycle_generation(self):
        session = self.op('ocr-start', box=[0, 0, 100, 100])[1]['session']
        self.assertEqual(self.post({}, 'delete')[0], 200)
        self.assertNotIn(self.project.dir, runtime_observer._sessions)
        self.assertEqual(self.op('refresh')[0], 409)
        self.assertEqual(self.op('ocr-tick', session=session)[0], 409)
        self.assertEqual(self.post({}, 'restore')[0], 200)
        self.assertEqual(self.op('ocr-tick', session=session)[0], 409)

    def test_confirmed_queue_uses_unique_scope_and_rechecks_before_work(self):
        save_json(self.game / 'nexttrans_missed.json', {'Selected': '', 'Other': ''})
        for row in self.op('refresh')[1]['items']:
            self.approve(row)
        qstore = Mock()
        qstore.enqueue.return_value = {'id': 'queue-1'}
        self.enterContext(patch('server.routes_queue.DEFAULT_TASK_QUEUE', qstore))
        launch = self.enterContext(patch('server.routes_queue.start_bg_task', return_value='task-1'))
        translate = self.enterContext(patch('server.routes_queue.translate_project', return_value={}))
        selection = dict(installation=self.key, texts=['Selected', 'Selected'])
        with self.assertRaisesRegex(ValueError, '明确确认'):
            start_queued_translation(self.project, 'translate', {'runtime_selection': selection}, {}, {},
                                     title='Runtime', queue_store=qstore)
        self.assertEqual(self.post({'engine': 'google', 'runtime_selection': None}, 'translate')[0], 400)
        launch.assert_not_called()
        selection['confirmed'] = True
        code, body = self.post({'engine': 'google', 'runtime_selection': selection}, 'translate')
        self.assertEqual((code, body['task_id']), (200, 'task-1'))
        run = launch.call_args.args[0]
        translate.assert_not_called()
        run(None, threading.Event())
        cfg = translate.call_args.args[1]
        jobs = build_jobs({}, load_json(self.project.ui_path), {}, cfg)
        self.assertEqual([item['text'] for job in jobs for item in job['items']], ['Selected'])
        second = self.root / 'game_b'
        second.mkdir()
        self.project.add_or_update_installation(str(second), engine='renpy')
        with self.assertRaisesRegex(ValueError, '已切换'):
            run(None, threading.Event())
        self.assertEqual(translate.call_count, 1)
        payload = qstore.enqueue.call_args.kwargs['payload']
        self.assertEqual(payload['runtime_selection']['texts'], ['Selected'])
        qstore.get.return_value = dict(project_id=self.project.id, action='translate', payload=payload)
        self.assertEqual(self.post(payload, 'translate')[0], 409)
        self.assertEqual(self.post({'queue_id': 'queue-1'}, '/api/queue/resume')[0], 409)
        launch.assert_called_once()

    def test_scoped_scene_and_frequent_lines_complete_without_touching_other_sources(self):
        lines = ['Hello'] * 5 + ['One longer selected line', 'Other', 'Cached']
        entries = [dict(id=str(index), text=text) for index, text in enumerate(lines)]
        save_json(self.project.contexts_path, {'scenes': [dict(id='sample', entries=entries)]})
        self.project.update_cache({'Cached': '已译'}, source='manual', status='locked')
        save_json(self.project.failed_path, {text: 'prior' for text in lines})
        self.google.side_effect = None
        self.google.return_value = '选中'
        cfg = dict(engine='google', scope_sources=lines[:6], runtime_installation=self.key)
        result = translate_project(self.project, cfg)
        self.assertEqual((result['translated'], result['reused'], result['skipped']), (2, 0, 0))
        self.assertEqual(self.google.call_count, 2)
        self.assertEqual(load_json(self.project.failed_path), {'Other': 'prior', 'Cached': 'prior'})
        with self.assertRaisesRegex(ValueError, '已变更'):
            translate_project(self.project, dict(cfg, scope_sources=[]))

    def test_scoped_translation_preserves_other_failures_and_checks_installation(self):
        save_json(self.game / 'nexttrans_missed.json', {'Selected': ''})
        self.approve(self.op('refresh')[1]['items'][0])
        failures = {'Selected': 'old failure', 'Other': 'still pending'}
        save_json(self.project.failed_path, failures)
        conflicts = [{'src': source} for source in failures]
        save_json(name_conflicts_path(self.project), {'conflicts': conflicts})
        self.google.side_effect = None
        self.google.return_value = '选中'
        cfg = dict(engine='google', scope_sources=['Selected'], runtime_installation=self.key)
        result = translate_project(self.project, cfg)
        self.assertEqual(result['translated'], 1)
        self.assertEqual(load_json(self.project.failed_path), {'Other': 'still pending'})
        self.assertEqual(load_json(name_conflicts_path(self.project)), {'conflicts': conflicts[1:]})
        second = self.root / 'game_b'
        second.mkdir()
        self.project.add_or_update_installation(str(second), engine='renpy')
        with self.assertRaisesRegex(ValueError, '已切换'):
            translate_project(self.project, cfg)
        self.google.assert_called_once()
        self.llm.assert_not_called()
