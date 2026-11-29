"""抓取与翻译 5 项核心升级回归测试。"""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

import core.common as common_mod
import core.project as project_mod
import core.qa as qa_mod
import core.translator as translator_mod
from adapters.renpy.extractor import extract_renpy_game
from adapters.rpgmaker.adapter import RPGMakerAdapter


class TestExtractTranslateUpgrades(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="nexttrans_up5_")
        self._orig = (common_mod.PROJECTS_DIR, project_mod.PROJECTS_DIR)
        common_mod.PROJECTS_DIR = self._tmp
        project_mod.PROJECTS_DIR = self._tmp

    def tearDown(self):
        common_mod.PROJECTS_DIR, project_mod.PROJECTS_DIR = self._orig
        shutil.rmtree(self._tmp, ignore_errors=True)

    def test_renpy_python_ast_extracts_quests_and_filters_noise(self):
        gdir = os.path.join(self._tmp, "rp_ast", "game")
        os.makedirs(gdir, exist_ok=True)
        rpy = """
init python:
    QUESTS = {
        "q_main_01": "Find the hidden key in the library.",
        "icon": "images/ui/quest_icon.png",
        "color": "#ff8800",
        "code_id": "quest_library_main",
    }
    SMS = ["Hey, are you free tonight?", "renpy.show_screen"]
"""
        with open(os.path.join(gdir, "quests.rpy"), "w", encoding="utf-8") as f:
            f.write(rpy)

        res = extract_renpy_game(gdir)
        ui_texts = {x["text"] for x in res["ui"]["items"]}
        self.assertIn("Find the hidden key in the library.", ui_texts)
        self.assertIn("Hey, are you free tonight?", ui_texts)
        self.assertNotIn("images/ui/quest_icon.png", ui_texts)
        self.assertNotIn("#ff8800", ui_texts)
        self.assertNotIn("quest_library_main", ui_texts)

    def test_rpgmaker_plugin_357_script_355_and_note_tags(self):
        gdir = os.path.join(self._tmp, "rm_p357")
        ddir = os.path.join(gdir, "data")
        os.makedirs(ddir, exist_ok=True)
        os.makedirs(os.path.join(gdir, "js"), exist_ok=True)
        with open(os.path.join(ddir, "System.json"), "w", encoding="utf-8") as f:
            json.dump({"gameTitle": "PluginGame", "terms": {"basic": [], "commands": [], "params": [], "messages": {}}}, f)
        with open(os.path.join(ddir, "Items.json"), "w", encoding="utf-8") as f:
            json.dump([None, {"id": 1, "name": "Elixir", "note": "<desc:Restores full health and mana.>"}], f)
        with open(os.path.join(ddir, "Map001.json"), "w", encoding="utf-8") as f:
            json.dump({
                "events": [None, {
                    "id": 1,
                    "pages": [{
                        "list": [
                            {"code": 357, "parameters": ["QuestPlugin", "AddQuest", "Add", {
                                "title": "Lost Artifact",
                                "nested": json.dumps({"description": "Search the northern ruins."}),
                            }]},
                            {"code": 355, "parameters": ['$gameMessage.add("Secret door opened!");']},
                        ]
                    }]
                }]
            }, f)

        proj = project_mod.Project("rm_p357_proj")
        RPGMakerAdapter().extract(proj, gdir)
        dc = common_mod.load_json(proj.contexts_path)
        ui = common_mod.load_json(proj.ui_path)
        ev_texts = {e["text"] for sc in dc["scenes"] for e in sc["entries"]}
        ui_texts = {x["text"] for x in ui["items"]}
        self.assertIn("Lost Artifact", ev_texts)
        self.assertIn("Search the northern ruins.", ev_texts)
        self.assertIn("Secret door opened!", ev_texts)
        self.assertIn("Restores full health and mana.", ui_texts)

    def test_fallback_llm_handles_refusal_before_google(self):
        proj = project_mod.Project("fb_llm_proj")
        common_mod.save_json(proj.contexts_path, {"scenes": [{"scene_id": "s1", "entries": [
            {"id": "1", "text": "Sensitive adult dialogue line here.", "type": "dialogue"},
        ]}]})
        common_mod.save_json(proj.ui_path, {"items": []})

        def fake_call(cfg, _msgs):
            if cfg.get("model") == "strict-primary":
                return ("I cannot translate explicit content.", {"prompt_tokens": 20, "completion_tokens": 8, "cached_tokens": 0})
            return ('[{"id":"1","dst":"已由防风控备用模型自然翻出。"}]', {"prompt_tokens": 25, "completion_tokens": 12, "cached_tokens": 0})

        cfg = {
            "engine": "llm",
            "api_key": "sk-main",
            "model": "strict-primary",
            "rounds": 1,
            "workers": 1,
            "fallback_cfg": {"protocol": "ollama", "api_base": "http://127.0.0.1:11434", "model": "sakura-14b"},
        }
        with mock.patch.object(translator_mod, "call_llm_with_usage", side_effect=fake_call), \
             mock.patch.object(translator_mod, "google_translate", side_effect=AssertionError("should not fall back to google")):
            res = translator_mod.translate_project(proj, cfg)

        self.assertEqual(res["translated"], 1)
        self.assertEqual(res["google_fallback"], 0)
        self.assertEqual(proj.load_cache()["Sensitive adult dialogue line here."], "已由防风控备用模型自然翻出。")

    def test_dynamic_char_batching_and_xml_tag_and_truncated_json_rescue(self):
        # 1. 动态字符预算装批：每句 400 字符，max_batch_chars=600 应拆成 2 批而非挤成 1 批
        dc = {"scenes": [{"scene_id": "s1", "entries": [
            {"id": "1", "text": "A" * 400},
            {"id": "2", "text": "B" * 400},
        ]}]}
        jobs = translator_mod.build_jobs(dc, {"items": []}, {}, {"batch_size": 30, "max_batch_chars": 600})
        self.assertEqual(len(jobs[0]["batches"]), 2)

        # 2. <t id="N"> 高容错标签解析（含双引号与换行）
        xml_out = '<t id="1">她说："你好"\n第二行</t>\n<t id="2">太棒了！</t>'
        got_xml = translator_mod.parse_json_array(xml_out)
        self.assertEqual(got_xml["1"], '她说："你好"\n第二行')
        self.assertEqual(got_xml["2"], "太棒了！")

        # 3. 截断 JSON 抢救
        broken_json = '[{"id": "1", "dst": "第一句完整"}, {"id": "2", "dst": "第二句被截断'
        got_rescued = translator_mod.parse_json_array(broken_json)
        self.assertEqual(got_rescued, {"1": "第一句完整"})

    def test_qa_detects_refusal_punctuation_and_adjacent_duplicate(self):
        proj = project_mod.Project("qa_up5")
        common_mod.save_json(proj.contexts_path, {"scenes": [{"scene_id": "s1", "entries": [
            {"id": "1", "text": "Where are you going right now?"},
            {"id": "2", "text": "I am heading to the market."},
            {"id": "3", "text": "Please wait for me outside."},
            {"id": "4", "text": "Another sensitive dialogue here."},
        ]}]})
        common_mod.save_json(proj.ui_path, {"items": []})
        proj.save_cache({
            "Where are you going right now?": "我现在要去市场。",
            "I am heading to the market.": "我现在要去市场。",
            "Please wait for me outside.": "请在外面等我。",
            "Another sensitive dialogue here.": "抱歉，我无法翻译这段内容。",
        })
        rep = qa_mod.run_qa(proj)
        self.assertGreaterEqual(rep["counts"].get("punctuation_mismatch", 0), 1)
        self.assertGreaterEqual(rep["counts"].get("adjacent_duplicate", 0), 1)
        self.assertGreaterEqual(rep["counts"].get("refusal_detected", 0), 1)


if __name__ == "__main__":
    unittest.main()
