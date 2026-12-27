"""D3 离线翻译主入口、重试、校对、运行期的模型边界测试。"""
import json
import tempfile
import unittest
from unittest.mock import patch

from core import project, translator
from core.common import load_json, save_json
from core.translation.proofreader import proofread_project


class EngineTokenPipelineTest(unittest.TestCase):
    def setUp(self):
        root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(project, "PROJECTS_DIR", root))
        self.proj = project.Project("tokens")
        self.cfg = {"engine": "llm", "protocol": "ollama", "workers": 1, "rounds": 1, "google_fallback": False}
        self.model = self.enterContext(patch.object(translator, "call_llm_with_usage"))

    def scene(self, engine, *lines):
        self.proj.save_meta(engine=engine)
        entries = [{"id": str(i), "text": s} for i, s in enumerate(lines)]
        save_json(self.proj.contexts_path, {"scenes": [{"scene_id": "scene", "entries": entries}]})

    def test_batch_mask_before_rules_and_isolate_damaged_rows(self):
        good = '[link target="*yes"]Yes[endlink]'
        moved = "[nowait]Wait[endnowait]"
        duplicated = "Go[r]On[p]"
        self.scene("kirikiri", good, moved, duplicated)
        save_json(self.proj.rules_path, {
            "pre_replace": [{"src": "target", "dst": "目标"}],
            "post_replace": [{"src": "yes", "dst": "是"}],
        })

        def model(cfg, messages):
            rows = json.loads(messages[-1]["content"])["lines"]
            dst = rows[0]["src"].replace("Yes", "同意")
            outside = rows[1]["src"].replace("Wait", "") + "等待"
            repeated = rows[2]["src"] * 2
            return json.dumps([{"id": str(i), "dst": text} for i, text in enumerate([dst, outside, repeated], 1)]), {}

        self.model.side_effect = model
        result = translator.translate_project(self.proj, self.cfg)
        content = self.model.call_args.args[1][-1]["content"]
        for raw in ("*yes", "endlink", "nowait", "[r]", "[p]"):
            self.assertNotIn(raw, content)
        self.assertEqual((result["translated"], result["failed"]), (1, 2))
        self.assertEqual(self.proj.load_cache(), {good: good.replace("Yes", "同意")})
        errors = load_json(self.proj.failed_path)
        self.assertIn("作用域", errors[moved])
        self.assertIn("占位符", errors[duplicated])

    def test_wolf_ui_fallback_masks_retries_and_rejects_foreign_markers(self):
        self.scene("wolf")
        first, second = r"\cself[1]Hello\!", r"\v[1]Hello\!"
        save_json(self.proj.ui_path, {"items": [{"text": first, "id": "a"}, {"text": second, "id": "b"}]})

        def model(cfg, messages):
            rows = json.loads(messages[-1]["content"])["lines"]
            if not cfg.get("model"):
                return '[{"id":"1","dst":"无占位符"}]', {}
            answer = rows[0]["src"].replace("Hello", "你好")
            return json.dumps([{"id": r["id"], "dst": answer} for r in rows]), {}

        self.model.side_effect = model
        cfg = dict(self.cfg, fallback_cfg={"model": "fallback", "protocol": "ollama"})
        res = translator.translate_project(self.proj, cfg)
        self.assertEqual(self.model.call_count, 2)
        for call in self.model.call_args_list:
            content = call.args[1][-1]["content"]
            self.assertNotIn("cself", content)
            self.assertNotIn("[1]", content)
        self.assertEqual(res["failed"], 1)
        self.assertEqual(self.proj.load_cache(), {first: r"\cself[1]你好\!"})

    def test_mask_context_history_old_translation_and_literal_marker(self):
        src = r"\v[8]Hello __KD1_0__"
        other = r"\cself[5]Wait"
        self.scene("wolf", other, src)
        self.proj.update_cache({src: src.replace("Hello", "原译"), other: other.replace("Wait", "等")})

        def model(cfg, messages):
            rows = json.loads(messages[-1]["content"])["lines"]
            return json.dumps([{"id": r["id"], "dst": r["old_dst"].replace("原译", "新译")} for r in rows]), {}

        self.model.side_effect = model
        result = translator.translate_project(self.proj, dict(self.cfg, polish_all=True, batch_size=1, context_mode="multi_turn"))
        self.assertEqual(result["translated"], 2)
        self.assertEqual(self.proj.get_cached(src), src.replace("Hello", "新译"))
        for call in self.model.call_args_list:
            for msg in call.args[1][1:]:
                self.assertNotIn("cself", msg["content"])
                self.assertNotIn("[8]", msg["content"])

    def test_proofreading_preserves_valid_draft_on_bad_output(self):
        src = '[link target="*go"]Go[endlink]'
        self.scene("kirikiri", src)
        draft = src.replace("Go", "前往")
        self.proj.update_cache({src: draft})

        def model(cfg, messages):
            line = json.loads(messages[-1]["content"])["lines"][0]
            return json.dumps([{"id": "1", "dst": line["draft_dst"].replace("前往", "出发")}]), {}

        with patch("core.translation.proofreader.call_llm_with_usage") as llm:
            llm.return_value = ('[{"id":"1","dst":"坏译文"}]', {})
            self.assertEqual(proofread_project(self.proj, self.cfg)["failed"], 1)
            self.assertEqual(self.proj.get_cached(src), draft)
            llm.side_effect = model
            self.assertEqual(proofread_project(self.proj, self.cfg)["revised"], 1)
            self.assertNotIn("*go", llm.call_args.args[1][-1]["content"])
        self.assertEqual(self.proj.get_cached(src), src.replace("Go", "出发"))

    def test_runtime_and_retranslate_restore_after_xml_and_json(self):
        src = r"\cdb[0,\v[2],3]Hello\E"
        self.scene("wolf", src)

        def model(cfg, messages):
            row = json.loads(messages[-1]["content"].splitlines()[-1])[0]
            if "text" in row:
                return '<t id="0">' + row["text"].replace("Hello", "你好") + '</t>'
            return json.dumps([{"id": "0", "dst": row["src"].replace("Hello", "您好")}])

        with patch.object(translator, "call_llm", side_effect=model) as llm:
            res = translator.translate_runtime_texts(self.proj, [src], self.cfg)
            self.assertEqual(res["translations"][src], src.replace("Hello", "你好"))
            result = translator.retranslate_single_line(self.proj, src, self.cfg, old_dst=res["translations"][src])
            self.assertEqual(result["dst"], src.replace("Hello", "您好"))
            for call in llm.call_args_list:
                self.assertNotIn("cdb", call.args[1][-1]["content"])
        with (
            patch.object(translator, "call_llm", return_value='[{"id":"0","dst":"缺失"}]'),
            self.assertRaises(ValueError),
        ):
            translator.retranslate_single_line(self.proj, src, self.cfg)
        self.assertEqual(self.proj.get_cached(src), src.replace("Hello", "您好"))

    def test_google_fallback_preserves_wolf_tokens(self):
        src = r"\cself[1]Hello\!"
        self.scene("wolf", src)
        with patch.object(translator, "google_translate", side_effect=lambda text, **kw: text.replace("Hello", "你好")) as gt:
            result = translator.translate_project(self.proj, dict(self.cfg, engine="google", google_fallback=True))
            self.assertEqual(result["google_fallback"], 1)
            self.assertNotIn("cself", gt.call_args.args[0])
            self.assertEqual(self.proj.get_cached(src), src.replace("Hello", "你好"))

    def test_kag_retry_rejects_injected_command_then_restores_xml(self):
        src = '[emb exp="f.a[3]"]Hello[r]'
        self.scene("kirikiri", src)
        attempts = []

        def model(cfg, messages):
            row = json.loads(messages[-1]["content"])["lines"][0]
            attempts.append(row)
            text = row["src"].replace("Hello", "你好")
            if len(attempts) == 1:
                text += '[jump target="*bad"]'
            return f'<t id="1">{text}</t>', {}

        self.model.side_effect = model
        res = translator.translate_project(self.proj, dict(self.cfg, rounds=2))
        self.assertEqual(res["translated"], 1)
        self.assertEqual(len(attempts), 2)
        self.assertIn("占位符", attempts[1]["last_error"])
        self.assertNotIn("exp", str(attempts))
        self.assertNotIn("jump", str(attempts))
        self.assertEqual(self.proj.get_cached(src), src.replace("Hello", "你好"))
