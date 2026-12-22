"""P1（质量与稳定性）回归测试。"""
import hashlib
import http.server
import io
import json
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
import zipfile

import core.common as common_mod
import core.project as project_mod
import core.updater as updater_mod
from adapters.renpy.adapter import RenPyAdapter
from adapters.rpgmaker.adapter import RPGMakerAdapter


class TestP1Features(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="nexttrans_p1_")
        self._orig = (common_mod.PROJECTS_DIR, project_mod.PROJECTS_DIR)
        common_mod.PROJECTS_DIR = self._tmp
        project_mod.PROJECTS_DIR = self._tmp

    def tearDown(self):
        common_mod.PROJECTS_DIR, project_mod.PROJECTS_DIR = self._orig
        shutil.rmtree(self._tmp, ignore_errors=True)

    def test_engine_specific_token_validation(self):
        # RPG Maker 控制符：丢掉反斜杠必须被拦截
        src = r"\C[2]Hello \N[1]!\C[0]\|"
        self.assertIsNotNone(common_mod.validate(src, "C[2]你好 N[1]！C[0]", engine="rpgmaker"))
        self.assertIsNone(common_mod.validate(src, r"\C[2]你好 \N[1]！\C[0]\|", engine="rpgmaker"))

        # Unity 富文本标签：缺失闭合标签必须被拦截
        u_src = "<color=#ff0000>Attack</color> %1"
        self.assertIsNotNone(common_mod.validate(u_src, "<color=#ff0000>攻击 %1", engine="unity"))
        self.assertIsNone(common_mod.validate(u_src, "<color=#ff0000>攻击</color> %1", engine="unity"))

    def test_rpgmaker_extract_completeness_and_mv_speaker(self):
        gdir = os.path.join(self._tmp, "rm_extract")
        ddir = os.path.join(gdir, "data")
        os.makedirs(ddir, exist_ok=True)
        os.makedirs(os.path.join(gdir, "js"), exist_ok=True)

        with open(os.path.join(ddir, "System.json"), "w", encoding="utf-8") as f:
            json.dump({
                "gameTitle": "Sample RPG",
                "currencyUnit": "Gold",
                "elements": ["", "Fire", "Ice"],
                "skillTypes": ["", "Magic"],
                "weaponTypes": ["", "Sword"],
                "armorTypes": ["", "Shield"],
                "equipTypes": ["", "Weapon"],
                "terms": {"basic": [], "commands": ["Fight"], "params": [], "messages": {}},
            }, f)
        with open(os.path.join(ddir, "MapInfos.json"), "w", encoding="utf-8") as f:
            json.dump([None, {"id": 1, "name": "Starter Village"}], f)
        with open(os.path.join(ddir, "Map001.json"), "w", encoding="utf-8") as f:
            json.dump({
                "displayName": "Green Town",
                "events": [None, {
                    "id": 1,
                    "pages": [{
                        "list": [
                            {"code": 101, "parameters": ["Actor1_Face", 0, 0, 2]},  # MV 无名字框
                            {"code": 401, "parameters": ["Welcome to town!"]},
                            {"code": 320, "parameters": [1, "Hero Renamed"]},
                            {"code": 101, "parameters": ["Actor1_Face", 0, 0, 2, "Alice"]},  # MZ 有名字框
                            {"code": 401, "parameters": ["Nice to meet you."]},
                        ]
                    }]
                }],
            }, f)
        with open(os.path.join(ddir, "Troops.json"), "w", encoding="utf-8") as f:
            json.dump([None, {
                "id": 1,
                "name": "Slime*2",
                "pages": [{"list": [{"code": 401, "parameters": ["A wild slime appears!"]}]}],
            }], f)

        proj = project_mod.Project("rm_ext_proj")
        ad = RPGMakerAdapter()
        ad.extract(proj, gdir)

        dc = common_mod.load_json(proj.contexts_path)
        ui = common_mod.load_json(proj.ui_path)
        ui_texts = {x["text"] for x in ui["items"]}
        self.assertIn("Green Town", ui_texts)
        self.assertIn("Starter Village", ui_texts)
        self.assertIn("Gold", ui_texts)
        self.assertIn("Fire", ui_texts)
        self.assertIn("Magic", ui_texts)

        all_ents = [e for sc in dc["scenes"] for e in sc["entries"]]
        mv_ent = next(e for e in all_ents if e["text"] == "Welcome to town!")
        mz_ent = next(e for e in all_ents if e["text"] == "Nice to meet you.")
        self.assertIsNone(mv_ent["speaker"])  # MV 立绘文件名不再被误当说话人
        self.assertEqual(mz_ent["speaker"], "Alice")
        self.assertTrue(any(e["text"] == "Hero Renamed" for e in all_ents))
        self.assertTrue(any(e["text"] == "A wild slime appears!" for e in all_ents))

    def test_rpgmaker_loader_word_wrap_and_cjk_font(self):
        gdir = os.path.join(self._tmp, "rm_wrap")
        os.makedirs(os.path.join(gdir, "data"), exist_ok=True)
        os.makedirs(os.path.join(gdir, "js", "plugins"), exist_ok=True)
        with open(os.path.join(gdir, "data", "System.json"), "w", encoding="utf-8") as f:
            json.dump({"gameTitle": "WrapTest"}, f)
        with open(os.path.join(gdir, "js", "plugins.js"), "w", encoding="utf-8") as f:
            f.write("var $plugins = [];\n")

        proj = project_mod.Project("rm_wrap_proj")
        long_src = r"\C[2]Long English sentence.\C[0]"
        long_zh = r"\C[2]这是一段超过二十二个全角字符的长中文对话用来测试有立绘时的自动折行效果。\C[0]"
        proj.save_cache({long_src: long_zh})
        RPGMakerAdapter().install_hook(proj, gdir)

        dict_path = os.path.join(gdir, "data", "nexttrans_dict.json")
        plugin_path = os.path.join(gdir, "js", "plugins", "NextTransLoader.js")
        harness = f"""
const fs = require("fs");
global.XMLHttpRequest = function() {{
  this.open = function(m, u) {{ this._u = u; }};
  this.overrideMimeType = function() {{}};
  this.setRequestHeader = function() {{}};
  this.send = function() {{
    if (this._u === "data/nexttrans_dict.json") {{
      this.status = 200;
      this.responseText = fs.readFileSync({json.dumps(dict_path)}, "utf8");
    }}
  }};
}};
global.Game_Message = function() {{ this.lines = []; }};
Game_Message.prototype.isBusy = function() {{ return false; }};
Game_Message.prototype.add = function(t) {{ this.lines.push(t); }};
Game_Message.prototype.setChoices = function(c) {{ return c; }};
global.Window_Base = function() {{ this.contents = {{ fontFace: "rmmz-mainfont" }}; }};
Window_Base.prototype.standardFontFace = function() {{ return "GameFont"; }};
Window_Base.prototype.resetFontSettings = function() {{ this.contents.fontFace = "rmmz-mainfont"; }};
Window_Base.prototype.drawText = function(t) {{ return t; }};
global.DataManager = {{ onLoad: function() {{}} }};
global.$dataSystem = {{}};
global.$gameMessage = new Game_Message();
global.Game_Interpreter = function(list) {{ this._list = list; this._index = 0; this._params = list[0].parameters; }};
Game_Interpreter.prototype.command101 = function() {{
  while (this._list[this._index + 1] && this._list[this._index + 1].code === 401) {{
    this._index++;
    $gameMessage.add(this._list[this._index].parameters[0]);
  }}
  return true;
}};
require({json.dumps(plugin_path)});
const interp = new Game_Interpreter([
  {{ code: 101, parameters: ["Actor1", 0, 0, 2] }},
  {{ code: 401, parameters: [{json.dumps(long_src)}] }},
]);
interp.command101();
const wb = new Window_Base();
wb.resetFontSettings();
console.log(JSON.stringify({{ lines: $gameMessage.lines, mvFont: wb.standardFontFace(), mzFont: wb.contents.fontFace }}));
"""
        proc = subprocess.run(["node", "-e", harness], capture_output=True, text=True, encoding="utf-8", check=True)
        out = json.loads(proc.stdout.strip())
        self.assertGreaterEqual(len(out["lines"]), 2)
        self.assertEqual("".join(out["lines"]), long_zh)
        self.assertIn("Microsoft YaHei", out["mvFont"])
        self.assertIn("Microsoft YaHei", out["mzFont"])

    def test_sqlite_cache_migration_lock_and_ocr_isolation(self):
        proj_dir = os.path.join(self._tmp, "mig_proj")
        os.makedirs(proj_dir, exist_ok=True)
        # 模拟旧版 JSON 词库
        with open(os.path.join(proj_dir, "translation_cache.json"), "w", encoding="utf-8") as f:
            json.dump({"Old Line": "旧译文"}, f, ensure_ascii=False)

        proj = project_mod.Project("mig_proj")
        self.assertEqual(proj.load_cache().get("Old Line"), "旧译文")
        self.assertTrue(os.path.isfile(proj.cache_db_path))

        # 写入人工锁定条目 + OCR 条目
        proj.update_cache({"Hero": "勇者大人"}, source="manual", status="locked")
        proj.update_cache({"OCR_NOISE_123": "噪声"}, source="ocr", status="auto")

        # respect_locked=True 时自动翻译不能覆盖人工锁定条目
        proj.update_cache({"Hero": "英雄", "New": "新条目"}, source="llm", status="auto", respect_locked=True)
        full = proj.load_cache()
        self.assertEqual(full["Hero"], "勇者大人")
        self.assertEqual(full["New"], "新条目")
        self.assertIn("Hero", proj.get_locked_keys())

        # 挂载导出排除 OCR 来源
        no_ocr = proj.load_cache(exclude_sources=("ocr",))
        self.assertNotIn("OCR_NOISE_123", no_ocr)
        self.assertIn("Hero", no_ocr)

    def test_renpy_loader_template_chains_original_hooks(self):
        gdir = os.path.join(self._tmp, "rp_game")
        os.makedirs(os.path.join(gdir, "game"), exist_ok=True)
        proj = project_mod.Project("rp_proj")
        proj.save_cache({"Hello": "你好"})
        res = RenPyAdapter().install_hook(proj, gdir)
        with open(res["loader"], "r", encoding="utf-8") as f:
            code = f.read()
        self.assertIn("init 999 python:", code)
        self.assertIn("_NT_ORIG_SAY_FILTER", code)
        self.assertIn("invoke_in_main_thread", code)
        self.assertIn("name_text_font", code)
        self.assertIn("C:/Windows/Fonts/msyh.ttc", code)
        self.assertNotIn(r"C:\Windows\Fonts", code)

    def test_updater_sha256_verification(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("NextTrans/README.txt", "ok")
        zip_bytes = buf.getvalue()
        good_sha = hashlib.sha256(zip_bytes).hexdigest()

        class _H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Length", str(len(zip_bytes)))
                self.end_headers()
                self.wfile.write(zip_bytes)

        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _H)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{port}/update.zip"
            # 1. 错误 SHA256 必须中止
            with self.assertRaises(ValueError):
                updater_mod.download_update(url, expected_sha256="0" * 64)
            # 2. 正确 SHA256 通过
            res = updater_mod.download_update(url, expected_sha256=good_sha)
            self.assertEqual(res["sha256"], good_sha)
            shutil.rmtree(res["tmp_root"], ignore_errors=True)
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
