"""B1 自主翻译完成报告与失败重试 验收测试。"""
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from core import project, translator
from core.common import load_json, save_json
from core.translation import pipeline


class _DummyAdapter:
    name = "renpy"

    def __init__(self, mount_err=None):
        self.mount_err = mount_err
        self.extract_calls = 0
        self.mount_calls = 0

    def extract(self, proj, gdir):
        self.extract_calls += 1
        return {"unique": 3}

    def install_hook(self, proj, gdir, **kw):
        self.mount_calls += 1
        if self.mount_err:
            raise self.mount_err
        return {"installed": True}


class B1TranslationReportAndRetryTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory())
        self.tmp = Path(self.root)
        self.enterContext(patch.object(project, "PROJECTS_DIR", str(self.tmp / "projects")))
        self.proj = project.Project("b1_sample")
        self.proj.save_meta(name="B1Game", engine="renpy", game_dir=str(self.tmp), source_lang="ja")
        self.cfg = {"engine": "llm", "workers": 1, "rounds": 1, "google_fallback": False}
        self.model = self.enterContext(patch.object(translator, "call_llm_with_usage"))

    def _seed(self, lines: list[str], ui_lines: list[str] | None = None):
        save_json(self.proj.contexts_path, {
            "scenes": [{"scene_id": "s1", "entries": [{"id": f"e{i}", "text": t} for i, t in enumerate(lines)]}]
        })
        save_json(self.proj.ui_path, {
            "items": [{"id": f"u{i}", "text": t} for i, t in enumerate(ui_lines or [])]
        })

    def test_standalone_translate_success_partial_retry_all_fail_and_cancel(self):
        """独立翻译覆盖：全部成功（含复用与跳过）、部分失败、仅重试失败项、全部失败与取消。"""
        self._seed(["既訳の文", "新規A", "新規B"], ui_lines=["UIの文"])
        self.proj.update_cache({"既訳の文": "已译文"}, source="llm", status="auto")

        # 1) 部分失败（skip_ui=True 产生跳过 1 条，复用 1 条，新增 1 条，失败 1 条）
        self.model.return_value = (json.dumps([{"id": "1", "dst": "新增译文A"}], ensure_ascii=False), {})
        res_part = translator.translate_project(self.proj, {**self.cfg, "skip_ui": True})
        self.assertEqual(res_part["reused"], 1)
        self.assertEqual(res_part["translated"], 1)
        self.assertEqual(res_part["failed"], 1)
        self.assertEqual(res_part["skipped"], 1)
        self.assertTrue(res_part["partial_failure"])
        self.assertFalse(res_part["all_failed"])
        self.assertIn("新規B", load_json(self.proj.failed_path, {}))

        # 2) 仅重试失败项：只请求 新規B，成功后清空 failed_items.json
        self.model.reset_mock()
        self.model.return_value = (json.dumps([{"id": "1", "dst": "新增译文B"}], ensure_ascii=False), {})
        res_retry = translator.translate_project(self.proj, {**self.cfg, "retranslate": self.proj.failed_path})
        sent = json.loads(self.model.call_args.args[1][-1]["content"])
        self.assertEqual([x["src"] for x in sent["lines"]], ["新規B"])
        self.assertEqual(res_retry["translated"], 1)
        self.assertEqual(res_retry["failed"], 0)
        self.assertFalse(res_retry["partial_failure"])
        self.assertFalse(Path(self.proj.failed_path).exists())

        # 3) 全部成功（全部命中缓存复用）
        self.model.reset_mock()
        res_ok = translator.translate_project(self.proj, {**self.cfg, "skip_ui": True})
        self.assertEqual(res_ok["reused"], 3)
        self.assertEqual(res_ok["translated"], 0)
        self.assertEqual(res_ok["failed"], 0)
        self.assertEqual(res_ok["skipped"], 1)
        self.model.assert_not_called()

        # 4) 独立翻译全部失败 -> all_failed=True 且保留 failed_items.json 供重试
        self.proj.save_cache({})
        for row in self.proj.list_context_entries():
            self.proj.delete_context_entry(row["context_hash"])
        self.model.return_value = ("not-json", {})
        res_all_fail = translator.translate_project(self.proj, {**self.cfg, "skip_ui": True})
        self.assertTrue(res_all_fail["all_failed"])
        self.assertTrue(res_all_fail["partial_failure"])
        self.assertEqual(res_all_fail["translated"], 0)
        self.assertEqual(res_all_fail["failed"], 3)

        # 5) 取消 -> cancelled=True，未翻译项计入 skipped，不再继续调用模型
        self.proj.save_cache({})
        self.model.reset_mock()
        stop_ev = threading.Event()
        stop_ev.set()
        res_cancel = translator.translate_project(self.proj, {**self.cfg, "skip_ui": True}, stop_event=stop_ev)
        self.assertTrue(res_cancel["cancelled"])
        self.assertEqual(res_cancel["translated"], 0)
        self.assertGreaterEqual(res_cancel["skipped"], 3)
        self.model.assert_not_called()

    def test_auto_pipeline_mount_policy_mount_fail_and_cancel_stops_next_stages(self):
        """全自动流水线：部分失败后是否继续挂载由 mount_on_partial_failure 明确控制；取消绝不启动后续阶段。"""
        self._seed(["文A", "文B"])

        # 1) 部分失败 + mount_on_partial_failure=False -> 暂停挂载，不调用 install_hook
        ad_pause = _DummyAdapter()
        with patch.object(pipeline, "translate_project", return_value={
            "reused": 1, "translated": 1, "failed": 1, "skipped": 0, "partial_failure": True,
        }):
            r_pause = pipeline.run_auto_pipeline(
                self.proj, self.cfg, adapter=ad_pause, game_dir=str(self.tmp),
                auto_profiles=False, auto_terms=False, auto_mount=True, mount_on_partial_failure=False,
            )
        self.assertTrue(r_pause["partial_failure"])
        self.assertEqual(r_pause["mount_status"], "skipped_on_failure")
        self.assertEqual(r_pause["stages"]["mount_skipped"], "partial_failure_policy")
        self.assertEqual(ad_pause.mount_calls, 0)

        # 2) 部分失败 + mount_on_partial_failure=True -> 明确允许继续挂载
        ad_cont = _DummyAdapter()
        with patch.object(pipeline, "translate_project", return_value={
            "reused": 1, "translated": 1, "failed": 1, "skipped": 0, "partial_failure": True,
        }):
            r_cont = pipeline.run_auto_pipeline(
                self.proj, self.cfg, adapter=ad_cont, game_dir=str(self.tmp),
                auto_profiles=False, auto_terms=False, auto_mount=True, mount_on_partial_failure=True,
            )
        self.assertTrue(r_cont["partial_failure"])
        self.assertEqual(r_cont["mount_status"], "mounted")
        self.assertEqual(ad_cont.mount_calls, 1)

        # 3) 挂载失败 -> mount_status="failed" 且保留 stages.mount_error
        ad_merr = _DummyAdapter(mount_err=PermissionError("game dir locked"))
        with patch.object(pipeline, "translate_project", return_value={
            "reused": 0, "translated": 2, "failed": 0, "skipped": 0, "partial_failure": False,
        }):
            r_merr = pipeline.run_auto_pipeline(
                self.proj, self.cfg, adapter=ad_merr, game_dir=str(self.tmp),
                auto_profiles=False, auto_terms=False, auto_mount=True,
            )
        self.assertTrue(r_merr["partial_failure"])
        self.assertEqual(r_merr["mount_status"], "failed")
        self.assertIn("game dir locked", r_merr["stages"]["mount_error"])

        # 4) 在提取阶段取消 -> 绝不进入 translate 与 mount
        ad_cancel = _DummyAdapter()
        stop_ev = threading.Event()
        stop_ev.set()
        with patch.object(pipeline, "translate_project") as mock_tr:
            r_cancel = pipeline.run_auto_pipeline(
                self.proj, self.cfg, adapter=ad_cancel, game_dir=str(self.tmp),
                force_extract=True, auto_mount=True, stop_event=stop_ev,
            )
        self.assertTrue(r_cancel["cancelled"])
        self.assertEqual(r_cancel["mount_status"], "cancelled")
        self.assertEqual(ad_cancel.extract_calls, 0)
        self.assertEqual(ad_cancel.mount_calls, 0)
        mock_tr.assert_not_called()
