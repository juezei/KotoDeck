"""离线抓取增强单测：RPG Maker plugins.js/code 356、Tyrano langs.js、Ren'Py 失败审计、Unity TextAsset。"""
import json
import os
import tempfile
import unittest
from types import SimpleNamespace

from collections import defaultdict
from adapters.renpy.adapter import RenPyAdapter
from adapters.renpy.rpyc_reader import _DummyNode, _parse_rpa_header, _walk_ast, extract_from_rpyc_and_rpa
from adapters.rpgmaker.adapter import RPGMakerAdapter
from adapters.tyrano.adapter import TyranoAdapter
from adapters.unity.adapter import _extract_unity_text_assets


class _FakeProj:
    def __init__(self, root: str):
        self.dir = root
        self.glossary_path = os.path.join(root, "glossary.json")
        self.contexts_path = os.path.join(root, "contexts.json")
        self.ui_path = os.path.join(root, "ui.json")
        self.audit_path = os.path.join(root, "audit.json")
        self.cache = {}

    def load_cache(self, exclude_sources=()):
        return dict(self.cache)

    def save_cache(self, cache):
        self.cache = dict(cache)


class TestOfflineExtractUpgrades(unittest.TestCase):
    def test_rpgmaker_plugins_js_and_code_356(self):
        with tempfile.TemporaryDirectory() as td:
            gdir = os.path.join(td, "game")
            pdir = os.path.join(td, "proj")
            os.makedirs(os.path.join(gdir, "data"))
            os.makedirs(os.path.join(gdir, "js"))
            os.makedirs(pdir)

            with open(os.path.join(gdir, "data", "System.json"), "w", encoding="utf-8") as f:
                json.dump({"gameTitle": "Test RM"}, f)
            with open(os.path.join(gdir, "data", "Map001.json"), "w", encoding="utf-8") as f:
                json.dump({
                    "displayName": "Town",
                    "events": [None, {
                        "id": 1,
                        "pages": [{
                            "list": [
                                {"code": 356, "parameters": ["D_TEXT Quest Updated!"]},
                                {"code": 356, "parameters": ['CustomCmd "Secret Shop Open"']},
                                {"code": 0, "parameters": []},
                            ]
                        }],
                    }],
                }, f)
            plugins = [
                {"name": "QuestLog", "status": True, "parameters": {"title": "Active Quests", "nested": json.dumps({"desc": "Track your missions"})}},
                {"name": "DisabledPlugin", "status": False, "parameters": {"title": "Should Skip"}},
            ]
            with open(os.path.join(gdir, "js", "plugins.js"), "w", encoding="utf-8") as f:
                f.write("var $plugins =\n" + json.dumps(plugins, ensure_ascii=False) + ";\n")

            proj = _FakeProj(pdir)
            res = RPGMakerAdapter().extract(proj, gdir)
            self.assertEqual(res["plugin_params"], 2)

            with open(proj.ui_path, "r", encoding="utf-8") as f:
                ui = json.load(f)
            ui_texts = {it["text"] for it in ui["items"]}
            self.assertIn("Active Quests", ui_texts)
            self.assertIn("Track your missions", ui_texts)
            self.assertNotIn("Should Skip", ui_texts)

            with open(proj.contexts_path, "r", encoding="utf-8") as f:
                ctxs = json.load(f)
            ev_texts = {e["text"] for s in ctxs["scenes"] for e in s["entries"]}
            self.assertIn("Quest Updated!", ev_texts)
            self.assertIn("Secret Shop Open", ev_texts)

    def test_tyrano_langs_js_extracted(self):
        with tempfile.TemporaryDirectory() as td:
            gdir = os.path.join(td, "game")
            pdir = os.path.join(td, "proj")
            os.makedirs(os.path.join(gdir, "tyrano"))
            os.makedirs(os.path.join(gdir, "data", "scenario"))
            os.makedirs(pdir)

            with open(os.path.join(gdir, "index.html"), "w", encoding="utf-8") as f:
                f.write("<html></html>")
            with open(os.path.join(gdir, "data", "scenario", "first.ks"), "w", encoding="utf-8") as f:
                f.write("*start\nHello world[p]\n")
            with open(os.path.join(gdir, "tyrano", "lang.js"), "w", encoding="utf-8") as f:
                f.write('window.tyrano_lang = { word: { "go_title": "Return to Title", "save_msg": "Save Complete" } };')

            proj = _FakeProj(pdir)
            res = TyranoAdapter().extract(proj, gdir)
            self.assertEqual(res["lang_items"], 2)

            with open(proj.ui_path, "r", encoding="utf-8") as f:
                ui = json.load(f)
            ui_texts = {it["text"] for it in ui["items"]}
            self.assertIn("Return to Title", ui_texts)
            self.assertIn("Save Complete", ui_texts)

    def test_renpy_rpyc_failure_audit_reported(self):
        with tempfile.TemporaryDirectory() as td:
            gdir = os.path.join(td, "game")
            pdir = os.path.join(td, "proj")
            os.makedirs(os.path.join(gdir, "game"))
            os.makedirs(pdir)

            # 写入一个损坏的 .rpyc 和一个不受支持的 .rpa
            with open(os.path.join(gdir, "game", "broken.rpyc"), "wb") as f:
                f.write(b"NOT_A_VALID_RPYC")
            with open(os.path.join(gdir, "game", "bad.rpa"), "wb") as f:
                f.write(b"RPA-3.2 corrupt header\n")

            raw_res = extract_from_rpyc_and_rpa(os.path.join(gdir, "game"))
            self.assertEqual(len(raw_res["audit"]["failed_files"]), 2)

            proj = _FakeProj(pdir)
            RenPyAdapter().extract(proj, gdir)
            with open(proj.audit_path, "r", encoding="utf-8") as f:
                audit = json.load(f)
            self.assertEqual(audit.get("rpyc_failed_count"), 2)
            failed_names = {it["file"] for it in audit.get("rpyc_failed", [])}
            self.assertIn("broken.rpyc", failed_names)
            self.assertIn("bad.rpa", failed_names)

    def test_renpy_rpa32_header_and_new_ast_nodes(self):
        self.assertEqual(_parse_rpa_header("RPA-3.2 00001a2b deadbeef"), (0x1A2B, 0xDEADBEEF))
        self.assertEqual(_parse_rpa_header("RPA-3.0 00001000 000000ff"), (0x1000, 0xFF))
        self.assertEqual(_parse_rpa_header("RPA-2.0 00000200"), (0x200, 0))
        self.assertIsNone(_parse_rpa_header("RPA-3.2 badhex key"))

        ts_node = _DummyNode(linenumber=12, old="Save Slot Locked")
        ts_node._renpy_type = "renpy.ast.TranslateString"

        sl_node = _DummyNode(
            linenumber=25,
            positional=[],
            keyword=[("tooltip", '_("Open Inventory")'), ("caption", '"Settings"'), ("action", "NullAction()")],
            children=[],
            block=[],
        )
        sl_node._renpy_type = "renpy.sl2.slast.SLDisplayable"

        state = {
            "scene": "test",
            "branch": "",
            "chars": {},
            "scenes": defaultdict(list),
            "ui": [],
            "stats": defaultdict(int),
        }
        _walk_ast([ts_node, sl_node], "screens.rpyc", state)
        ui_texts = {it["text"] for it in state["ui"]}
        self.assertIn("Save Slot Locked", ui_texts)
        self.assertIn("Open Inventory", ui_texts)
        self.assertIn("Settings", ui_texts)
        self.assertNotIn("NullAction()", ui_texts)

    def test_unity_text_asset_extract_with_fake_unitypy(self):
        with tempfile.TemporaryDirectory() as td:
            data_dir = os.path.join(td, "Demo_Data")
            os.makedirs(data_dir)
            asset_file = os.path.join(data_dir, "resources.assets")
            with open(asset_file, "wb") as f:
                f.write(b"stub")

            class _FakeObj:
                def __init__(self, name, script):
                    self.type = SimpleNamespace(name="TextAsset")
                    self._data = SimpleNamespace(m_Name=name, m_Script=script)

                def read(self):
                    return self._data

            fake_env = SimpleNamespace(objects=[
                _FakeObj("story_json", json.dumps({
                    "id": "chapter_01",
                    "line": "Welcome to the academy!",
                    "nested": {"jp": "おはようございます"},
                }, ensure_ascii=False)),
                _FakeObj("notes_txt", "// comment\nAssets/Sprites/bg.png\nOpen the hidden door.\n"),
            ])
            fake_unitypy = SimpleNamespace(load=lambda _fp: fake_env)

            ui_items, seen = [], set()
            info = _extract_unity_text_assets(td, ui_items, seen, unitypy_module=fake_unitypy)
            self.assertTrue(info["unitypy_available"])
            self.assertEqual(info["text_assets_scanned"], 2)
            texts = {it["text"] for it in ui_items}
            self.assertIn("Welcome to the academy!", texts)
            self.assertIn("おはようございます", texts)
            self.assertIn("Open the hidden door.", texts)
            self.assertNotIn("chapter_01", texts)
            self.assertNotIn("Assets/Sprites/bg.png", texts)


if __name__ == "__main__":
    unittest.main()
