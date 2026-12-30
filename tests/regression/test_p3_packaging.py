"""P3（独立补丁 / Ren'Py tl / .ntpack 译文包）回归测试。"""
import shutil
import tempfile
import unittest
import zipfile

import core.common as common_mod
import core.packaging as pkg_mod
import core.project as project_mod
import core.rules as rules_mod


class TestP3Packaging(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="nexttrans_p3_")
        self._orig = (common_mod.PROJECTS_DIR, project_mod.PROJECTS_DIR)
        common_mod.PROJECTS_DIR = self._tmp
        project_mod.PROJECTS_DIR = self._tmp

    def tearDown(self):
        common_mod.PROJECTS_DIR, project_mod.PROJECTS_DIR = self._orig
        shutil.rmtree(self._tmp, ignore_errors=True)

    def test_export_standalone_patch_all_three_engines(self):
        # 1. Ren'Py
        p_rp = project_mod.Project("rp_patch")
        p_rp.save_meta(engine="renpy", name="RPGame")
        p_rp.update_cache({"Hello [mc]": "你好 [mc]"}, source="llm")
        p_rp.update_cache({"OCR_ONLY": "仅OCR"}, source="ocr")
        res_rp = pkg_mod.export_standalone_patch(p_rp)
        with zipfile.ZipFile(res_rp["out"], "r") as zf:
            names = set(zf.namelist())
            self.assertIn("game/00_nexttrans_loader.rpy", names)
            self.assertIn("game/nexttrans_dict.zlib", names)
            loader = zf.read("game/00_nexttrans_loader.rpy").decode("utf-8")
            self.assertIn('_NT_LIVE_URL = ""', loader)

        # 2. RPG Maker
        p_rm = project_mod.Project("rm_patch")
        p_rm.save_meta(engine="rpgmaker", name="RMGame")
        p_rm.update_cache({r"\C[2]Fight\C[0]": r"\C[2]战斗\C[0]"}, source="llm")
        token = p_rm.ensure_runtime_token()
        res_rm = pkg_mod.export_standalone_patch(p_rm)
        with zipfile.ZipFile(res_rm["out"], "r") as zf:
            names = set(zf.namelist())
            self.assertIn("js/plugins/NextTransLoader.js", names)
            self.assertIn("data/nexttrans_dict.json", names)
            js_code = zf.read("js/plugins/NextTransLoader.js").decode("utf-8")
            self.assertIn('var LIVE_URL = "";', js_code)
            self.assertIn('var INSTALLATION = "";', js_code)
            self.assertIn('var RUNTIME_TOKEN = "";', js_code)
            self.assertIn('var CAPTURE_MISSED = false;', js_code)
            self.assertNotIn(token, js_code)

        # 3. Unity
        p_un = project_mod.Project("un_patch")
        p_un.save_meta(engine="unity", name="UNGame")
        p_un.update_cache({"Start": "开始", r'r:"^Lv (\d+)$"': "等级 $1"}, source="llm")
        res_un = pkg_mod.export_standalone_patch(p_un)
        with zipfile.ZipFile(res_un["out"], "r") as zf:
            txt = zf.read("BepInEx/Translation/zh-CN/Text/NextTrans.txt").decode("utf-8")
            self.assertIn("Start=开始", txt)
            self.assertIn(r'r:"^Lv (\d+)$"=等级 $1', txt)

    def test_export_renpy_tl_strings(self):
        proj = project_mod.Project("rp_tl")
        proj.save_meta(engine="renpy", name="TLGame")
        proj.update_cache({'He said "Hi"\nNext line': '他说"你好"\n下一行'}, source="llm")
        res = pkg_mod.export_renpy_tl(proj, lang="schinese")
        self.assertGreaterEqual(res["entries"], 1)
        with open(res["out"], "r", encoding="utf-8") as f:
            txt = f.read()
        self.assertIn("translate schinese strings:", txt)
        self.assertIn(r'old "He said \"Hi\"\nNext line"', txt)
        self.assertIn(r'new "他说\"你好\"\n下一行"', txt)

    def test_ntpack_roundtrip_preserves_locks_glossary_terms_rules(self):
        src_p = project_mod.Project("pack_src")
        src_p.save_meta(engine="renpy", name="SrcGame", fingerprint="renpy:srcgame")
        src_p.update_cache({"Locked Line": "人工精校"}, source="manual", status="locked")
        src_p.update_cache({"Auto Line": "自动翻译"}, source="llm", status="auto")
        common_mod.save_json(src_p.glossary_path, [{"var": "a", "name": "Alice", "zh": "爱丽丝", "style": "温柔", "relations": ""}])
        common_mod.save_json(src_p.terms_path, {"Guild": "公会"})
        rules_mod.save_rules(src_p, {"pre_replace": [{"src": "foo", "dst": "bar", "regex": False}], "post_replace": [], "dnt": ["HP"]})

        exp = pkg_mod.export_ntpack(src_p)
        self.assertEqual(exp["entries"], 2)

        dst_p = project_mod.Project("pack_dst")
        dst_p.save_meta(engine="renpy", name="DstGame")
        imp = pkg_mod.import_ntpack(dst_p, exp["out"])
        self.assertEqual(imp["imported_entries"], 2)
        self.assertEqual(imp["imported_terms"], 1)
        self.assertEqual(imp["imported_glossary"], 1)
        self.assertEqual(dst_p.load_cache()["Locked Line"], "人工精校")
        self.assertIn("Locked Line", dst_p.get_locked_keys())
        self.assertEqual(common_mod.load_json(dst_p.terms_path)["Guild"], "公会")
        self.assertEqual(rules_mod.load_rules(dst_p)["dnt"], ["HP"])


if __name__ == "__main__":
    unittest.main()
