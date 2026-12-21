"""Unit & cross-language contract tests for F6 (API & task contracts)."""
from __future__ import annotations

import copy
import json
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
CONTRACTS_DIR = ROOT / "contracts"
if str(CONTRACTS_DIR) not in sys.path:
    sys.path.insert(0, str(CONTRACTS_DIR))

from validator import (  # noqa: E402
    detect_breaking_contract_changes,
    load_task_contract,
    validate_contract_instance,
)
from core.translation import pipeline as _pipeline  # noqa: E402
from server import tasks as _tasks  # noqa: E402


class _DummyProj:
    def __init__(self, game_dir: str):
        self.id = "contract_proj"
        self.dir = game_dir
        self.meta = {"engine": "renpy", "game_dir": game_dir}
        self.contexts_path = str(Path(game_dir) / "missing_contexts.json")
        self.glossary_path = str(Path(game_dir) / "missing_glossary.json")
        self.terms_path = str(Path(game_dir) / "missing_terms.json")


class _DummyAdapter:
    name = "renpy"

    def __init__(self, mount_err: Exception | None = None):
        self.mount_err = mount_err
        self.mount_calls = 0

    def extract(self, proj, gdir):
        return {"unique": 5}

    def install_hook(self, proj, gdir, **kw):
        self.mount_calls += 1
        if self.mount_err:
            raise self.mount_err
        return {"installed": True}


def _wait_task_done(tid: str, timeout: float = 3.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        t = _tasks.get_task(tid)
        if t and t.get("status") != "running":
            return t
        time.sleep(0.02)
    raise TimeoutError(f"Task {tid} did not finish within {timeout}s")


class TestApiAndTaskContracts(unittest.TestCase):
    def test_shared_fixtures_match_contract_schema(self):
        schema = load_task_contract()
        fixtures = json.loads((CONTRACTS_DIR / "fixtures" / "task_cases.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(fixtures["cases"]), 6)

        for case in fixtures["cases"]:
            name = case["name"]
            task = case["task"]
            errs = validate_contract_instance(task, "TaskItem", schema=schema)
            self.assertEqual(errs, [], f"Fixture {name} violated TaskItem contract: {errs}")
            if isinstance(task.get("result"), dict) and "stages" in task["result"]:
                r_errs = validate_contract_instance(task["result"], "AutoPipelineResult", schema=schema)
                self.assertEqual(r_errs, [], f"Fixture {name} violated AutoPipelineResult: {r_errs}")

            if task['type'] == 'upgrade':
                self.assertEqual(validate_contract_instance(task['result'], 'UpgradeResult', schema=schema), [])

    def test_upgrade_mount_failure_propagates_with_and_without_translation(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(_pipeline, 'relocate_project'), \
             mock.patch.object(_pipeline, 'detect_adapter', return_value=_DummyAdapter(OSError('read only'))), \
             mock.patch.object(_pipeline, 'translate_project', return_value={'translated': 5, 'failed': 0}):
            for auto in (True, False):
                result = _pipeline.upgrade_project_version(_DummyProj(tmp), tmp, {}, vault_dir=tmp,
                                                           migrate_saves=False, auto_translate=auto)
                self.assertTrue(result['partial_failure'])
                self.assertEqual(result['pipeline']['stages']['mount_error'], 'read only')
                self.assertEqual(validate_contract_instance(result, 'UpgradeResult'), [])

    def test_contract_matches_versioned_baseline(self):
        baseline = load_task_contract(CONTRACTS_DIR / 'baselines/tasks-v1.json')
        self.assertEqual(detect_breaking_contract_changes(baseline, load_task_contract()), [])
        candidate = copy.deepcopy(baseline)
        candidate['definitions']['TaskItem']['fields']['new_key'] = {'type': 'string', 'required': True}
        self.assertIn('new_key', ' '.join(detect_breaking_contract_changes(baseline, candidate)))

    def test_auto_pipeline_partial_total_fail_mount_fail_and_cancel(self):
        schema = load_task_contract()
        with tempfile.TemporaryDirectory() as tmp:
            proj = _DummyProj(tmp)
            cfg = {"engine": "google"}

            # 1. Partial translation failure -> partial_failure=True at top level, status=done
            ad_ok = _DummyAdapter()
            with mock.patch.object(
                _pipeline,
                "translate_project",
                return_value={
                    "translated": 4,
                    "failed": 1,
                    "worker_errors": [{"job": "b1", "error": "TimeoutError: boom"}],
                    "partial_failure": True,
                },
            ):
                tid_part = _tasks.start_bg_task(
                    lambda cb, ev: _pipeline.run_auto_pipeline(proj, cfg, adapter=ad_ok, game_dir=tmp, progress_cb=cb, stop_event=ev),
                    task_type="translate",
                    project_id=proj.id,
                    title="Auto Partial",
                )
                task_part = _wait_task_done(tid_part)
            self.assertEqual(validate_contract_instance(task_part, "TaskItem", schema=schema), [])
            self.assertEqual(task_part["status"], "done")
            self.assertTrue(task_part["result"]["partial_failure"])
            self.assertTrue(task_part["result"]["stages"]["translate"]["partial_failure"])
            self.assertEqual(ad_ok.mount_calls, 1)

            # 2. Total translation failure -> raises error, skips mount, task status=error
            ad_skip = _DummyAdapter()
            with mock.patch.object(
                _pipeline,
                "translate_project",
                return_value={
                    "translated": 0,
                    "failed": 5,
                    "worker_errors": [{"job": "b1", "error": "AuthError: 401"}],
                    "partial_failure": True,
                },
            ):
                tid_fail = _tasks.start_bg_task(
                    lambda cb, ev: _pipeline.run_auto_pipeline(proj, cfg, adapter=ad_skip, game_dir=tmp, progress_cb=cb, stop_event=ev),
                    task_type="translate",
                    project_id=proj.id,
                    title="Auto Total Fail",
                )
                task_fail = _wait_task_done(tid_fail)
            self.assertEqual(validate_contract_instance(task_fail, "TaskItem", schema=schema), [])
            self.assertEqual(task_fail["status"], "error")
            self.assertIn("翻译全部失败", task_fail["error"])
            self.assertEqual(ad_skip.mount_calls, 0)

            # 3. Mount failure after successful translation -> partial_failure=True with stages.mount_error
            ad_mount_fail = _DummyAdapter(mount_err=PermissionError("read-only game dir"))
            with mock.patch.object(
                _pipeline,
                "translate_project",
                return_value={"translated": 5, "failed": 0, "partial_failure": False},
            ):
                tid_mfail = _tasks.start_bg_task(
                    lambda cb, ev: _pipeline.run_auto_pipeline(proj, cfg, adapter=ad_mount_fail, game_dir=tmp, progress_cb=cb, stop_event=ev),
                    task_type="translate",
                    project_id=proj.id,
                    title="Auto Mount Fail",
                )
                task_mfail = _wait_task_done(tid_mfail)
            self.assertEqual(validate_contract_instance(task_mfail, "TaskItem", schema=schema), [])
            self.assertEqual(task_mfail["status"], "done")
            self.assertTrue(task_mfail["result"]["partial_failure"])
            self.assertIn("read-only game dir", task_mfail["result"]["stages"]["mount_error"])

            # 4. Cancellation -> canonical terminal status 'cancelled'
            started = threading.Event()

            def _slow_tr(_proj, _cfg, progress_cb=None, stop_event=None):
                started.set()
                while stop_event and not stop_event.is_set():
                    time.sleep(0.01)
                return {"translated": 1, "failed": 0, "partial_failure": False}

            with mock.patch.object(_pipeline, "translate_project", side_effect=_slow_tr):
                tid_cancel = _tasks.start_bg_task(
                    lambda cb, ev: _pipeline.run_auto_pipeline(proj, cfg, adapter=_DummyAdapter(), game_dir=tmp, progress_cb=cb, stop_event=ev),
                    task_type="translate",
                    project_id=proj.id,
                    title="Auto Cancel",
                )
                self.assertTrue(started.wait(timeout=2.0))
                self.assertTrue(_tasks.cancel_task(tid_cancel))
                task_cancel = _wait_task_done(tid_cancel)
            self.assertEqual(validate_contract_instance(task_cancel, "TaskItem", schema=schema), [])
            self.assertEqual(task_cancel["status"], "cancelled")

    def test_breaking_contract_changes_detected(self):
        base = load_task_contract()

        # Non-breaking: adding an optional field is allowed
        non_breaking = copy.deepcopy(base)
        non_breaking["definitions"]["TaskItem"]["fields"]["worker_node"] = {"type": "string", "required": False}
        self.assertEqual(detect_breaking_contract_changes(base, non_breaking), [])

        # Breaking 1: removing a field
        b1 = copy.deepcopy(base)
        del b1["definitions"]["AutoPipelineResult"]["fields"]["stages"]
        self.assertTrue(any("stages: removed" in x for x in detect_breaking_contract_changes(base, b1)))

        # Breaking 2: changing field type
        b2 = copy.deepcopy(base)
        b2["definitions"]["TaskProgress"]["fields"]["percent"]["type"] = "string"
        self.assertTrue(any("percent: type changed" in x for x in detect_breaking_contract_changes(base, b2)))

        # Breaking 3: removing an allowed terminal status
        b3 = copy.deepcopy(base)
        b3["sse"]["terminal_statuses"] = ["done", "error"]
        self.assertTrue(any("cancelled" in x for x in detect_breaking_contract_changes(base, b3)))

        # Breaking 4: removing documented 409 conflict code
        b4 = copy.deepcopy(base)
        del b4["http_errors"]["409"]
        self.assertTrue(any("409" in x for x in detect_breaking_contract_changes(base, b4)))

    def test_frontend_typescript_helpers_agree_on_shared_fixtures(self):
        node_bin = shutil.which("node")
        tsc_js = ROOT / "desktop" / "node_modules" / "typescript" / "bin" / "tsc"
        if not node_bin or not tsc_js.is_file():
            self.skipTest("Node.js or desktop TypeScript compiler not installed")

        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "esm_out"
            # Compile actual desktop/src/api/projects.ts (and client.ts) with TypeScript compiler (ES2020)
            comp = subprocess.run(
                [
                    node_bin,
                    str(tsc_js),
                    "--target",
                    "ES2020",
                    "--module",
                    "ES2020",
                    "--moduleResolution",
                    "node",
                    "--esModuleInterop",
                    "--skipLibCheck",
                    "--outDir",
                    str(out_dir),
                    str(ROOT / "desktop" / "src" / "vite-env.d.ts"),
                    str(ROOT / "desktop" / "src" / "api" / "client.ts"),
                    str(ROOT / "desktop" / "src" / "api" / "projectMetadata.ts"),
                    str(ROOT / "desktop" / "src" / "api" / "projects.ts"),
                ],
                cwd=str(ROOT / "desktop"),
                capture_output=True,
                text=True,
            )
            self.assertEqual(comp.returncode, 0, f"tsc failed:\n{comp.stdout}\n{comp.stderr}")

            # Rename compiled JS files to .mjs and rewrite relative './client' imports to './client.mjs'
            for js_file in out_dir.rglob("*.js"):
                txt = js_file.read_text(encoding="utf-8")
                txt = re.sub(r"(from\s+['\"]\.\/[^'\"]+?)(?<!\.mjs)(['\"])", r"\1.mjs\2", txt)
                mjs_file = js_file.with_suffix(".mjs")
                mjs_file.write_text(txt, encoding="utf-8")
                js_file.unlink()

            projects_mjs = (out_dir / "projects.mjs").resolve().as_uri()
            fixtures_json = (CONTRACTS_DIR / "fixtures" / "task_cases.json").as_posix()
            runner_mjs = out_dir / "run_contract_cases.mjs"
            runner_mjs.write_text(
                "import assert from 'node:assert/strict';\n"
                "import fs from 'node:fs';\n"
                f"const api = await import({json.dumps(projects_mjs)});\n"
                f"const data = JSON.parse(fs.readFileSync({json.dumps(fixtures_json)}, 'utf8'));\n"
                "for (const c of data.cases) {\n"
                "  const exp = c.expected;\n"
                "  assert.equal(api.isTerminalTaskStatus(c.task.status), exp.is_terminal, c.name + ': is_terminal');\n"
                "  assert.equal(api.getTaskPercent(c.task), exp.percent, c.name + ': percent');\n"
                "  assert.equal(api.isTaskPartialFailure(c.task), exp.partial_failure, c.name + ': partial_failure');\n"
                "  assert.equal(api.getTaskStatusLabel(c.task), exp.status_label, c.name + ': status_label');\n"
                "  assert.equal(api.getTaskFailureSummary(c.task), exp.failure_summary, c.name + ': failure_summary');\n"
                "}\n"
                "console.log('TS_CONTRACT_CASES_OK=' + data.cases.length);\n",
                encoding="utf-8",
            )
            res = subprocess.run([node_bin, str(runner_mjs)], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(res.returncode, 0, res.stderr)
            count = len(json.loads(Path(fixtures_json).read_text(encoding="utf-8"))["cases"])
            self.assertIn(f"TS_CONTRACT_CASES_OK={count}", res.stdout)


if __name__ == "__main__":
    unittest.main()
