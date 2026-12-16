"""P0 止血修复回归测试（零第三方依赖，兼容 unittest 与 pytest）。"""
import http.server
import json
import os
import pickle
import shutil
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import zipfile
import zlib
from unittest import mock

import core.common as common_mod
import core.project as project_mod
import core.saves as saves_mod
import core.translator as translator_mod
import server.app as server_mod
from adapters.renpy.rpyc_reader import _safe_loads_rpa_index, read_rpa_archive
from adapters.rpgmaker.adapter import RPGMakerAdapter


class _TempWorkspaceMixin:
    def _setup_temp_projects(self):
        self._tmp = tempfile.mkdtemp(prefix="nexttrans_test_")
        self._orig_proj_dirs = (common_mod.PROJECTS_DIR, project_mod.PROJECTS_DIR, server_mod.SETTINGS_PATH)
        common_mod.PROJECTS_DIR = self._tmp
        project_mod.PROJECTS_DIR = self._tmp
        server_mod.SETTINGS_PATH = os.path.join(self._tmp, "_settings.json")

    def _teardown_temp_projects(self):
        common_mod.PROJECTS_DIR, project_mod.PROJECTS_DIR, server_mod.SETTINGS_PATH = self._orig_proj_dirs
        shutil.rmtree(self._tmp, ignore_errors=True)


class TestP0Fixes(unittest.TestCase, _TempWorkspaceMixin):
    def setUp(self):
        self._setup_temp_projects()

    def tearDown(self):
        self._teardown_temp_projects()

    def test_runtime_translate_uses_llm_not_google(self):
        proj = project_mod.Project("rt_llm")
        cfg = {"engine": "llm", "protocol": "openai", "api_key": "sk-test", "model": "gpt-4o-mini"}

        def fake_llm(_cfg, _msgs):
            return json.dumps([{"id": "0", "dst": "你好，[mc]！"}], ensure_ascii=False)

        with mock.patch.object(translator_mod, "call_llm", side_effect=fake_llm) as m_llm, \
             mock.patch.object(translator_mod, "google_translate", side_effect=AssertionError("should not hit google")):
            res = translator_mod.translate_runtime_texts(proj, ["Hello, [mc]!"], cfg)

        self.assertEqual(m_llm.call_count, 1)
        self.assertEqual(res["newly_translated"], 1)
        self.assertEqual(res["translations"]["Hello, [mc]!"], "你好，[mc]！")
        self.assertEqual(proj.load_cache()["Hello, [mc]!"], "你好，[mc]！")

    def test_concurrent_cache_update_no_lost_writes(self):
        proj = project_mod.Project("conc_proj")
        proj.save_cache({"Initial": "初始"})
        cache_in_mem = proj.load_cache()
        tr = translator_mod.Translator(proj, {"save_every": 50}, cache_in_mem, translator_mod.Hints([], {}))

        tr.commit({"Batch1": "批次一"})
        # 模拟运行期接口在 Translator 尚未 flush 时写入另一条
        proj.update_cache({"Runtime1": "实时一"})
        tr.save()

        final_cache = proj.load_cache()
        self.assertEqual(final_cache.get("Initial"), "初始")
        self.assertEqual(final_cache.get("Batch1"), "批次一")
        self.assertEqual(final_cache.get("Runtime1"), "实时一")

    def test_rpgmaker_command101_multiline_lookup_in_node(self):
        gdir = os.path.join(self._tmp, "rm_game")
        os.makedirs(os.path.join(gdir, "data"), exist_ok=True)
        os.makedirs(os.path.join(gdir, "js", "plugins"), exist_ok=True)
        with open(os.path.join(gdir, "data", "System.json"), "w", encoding="utf-8") as f:
            json.dump({"gameTitle": "TestGame"}, f)
        with open(os.path.join(gdir, "js", "plugins.js"), "w", encoding="utf-8") as f:
            f.write("var $plugins = [];\n")

        proj = project_mod.Project("rm_proj")
        proj.save_cache({
            "Line one of speech.\nLine two of speech.": "这是一段合并后的中文对白。",
            "Row A\nRow B": "第一行\n第二行",
        })
        ad = RPGMakerAdapter()
        ad.install_hook(proj, gdir)

        dict_path = os.path.join(gdir, "data", "nexttrans_dict.json")
        with open(dict_path, encoding="utf-8") as df:
            d = json.load(df)
        # 校验等长多行派生兜底
        self.assertEqual(d.get("Row A"), "第一行")
        self.assertEqual(d.get("Row B"), "第二行")

        # 用真实 Node.js 执行 loader_template.js 验证 command101 整段查表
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
global.Window_Base = function() {{}};
Window_Base.prototype.drawText = function(t) {{ return t; }};
global.DataManager = {{ onLoad: function() {{}} }};
global.$dataSystem = {{}};
global.$gameMessage = new Game_Message();
global.Game_Interpreter = function(list) {{ this._list = list; this._index = 0; }};
Game_Interpreter.prototype.command101 = function() {{
  while (this._list[this._index + 1] && this._list[this._index + 1].code === 401) {{
    this._index++;
    $gameMessage.add(this._list[this._index].parameters[0]);
  }}
  return true;
}};
require({json.dumps(plugin_path)});
const interp = new Game_Interpreter([
  {{ code: 101, parameters: ["", 0, 0, 2] }},
  {{ code: 401, parameters: ["Line one of speech."] }},
  {{ code: 401, parameters: ["Line two of speech."] }},
]);
interp.command101();
console.log(JSON.stringify($gameMessage.lines));
"""
        proc = subprocess.run(["node", "-e", harness], capture_output=True, text=True, encoding="utf-8", check=True)
        self.assertEqual(json.loads(proc.stdout.strip()), ["这是一段合并后的中文对白。"])

    def test_api_auth_cors_and_secret_masking(self):
        server_mod._save_settings({
            "api_key": "sk-1234567890abcdef",
            "webdav_pass": "my-secret-webdav-pass",
        })
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), server_mod.Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            base = f"http://127.0.0.1:{port}"
            # 1. 纯 API 握手接口仅向本机回环返回 token
            with urllib.request.urlopen(f"{base}/") as r:
                hs = json.loads(r.read().decode("utf-8"))
                self.assertEqual(hs.get("token"), server_mod.API_TOKEN)

            # 2. 未带 Token 访问 /api/settings 被 401 拒绝，且无 CORS *
            with self.assertRaises(urllib.error.HTTPError) as ctx:
                urllib.request.urlopen(f"{base}/api/settings")
            self.assertEqual(ctx.exception.code, 401)
            self.assertIsNone(ctx.exception.headers.get("Access-Control-Allow-Origin"))

            # 3. /api/ping 与 /api/runtime/dict 放行，且 /api/runtime/* 允许跨域
            with urllib.request.urlopen(f"{base}/api/ping") as r:
                self.assertEqual(r.status, 200)
            with urllib.request.urlopen(f"{base}/api/runtime/dict?project_id=none") as r:
                self.assertEqual(r.status, 200)
                self.assertEqual(r.headers.get("Access-Control-Allow-Origin"), "*")

            # 4. 带 Token 访问 /api/settings，密钥已打码
            req = urllib.request.Request(f"{base}/api/settings", headers={"X-NT-Token": server_mod.API_TOKEN})
            with urllib.request.urlopen(req) as r:
                self.assertIsNone(r.headers.get("Access-Control-Allow-Origin"))
                data = json.loads(r.read().decode("utf-8"))["settings"]
                self.assertIn("****", data["api_key"])
                self.assertNotIn("1234567890", data["api_key"])
                self.assertIn("****", data["webdav_pass"])
                self.assertNotIn("secret-webdav", data["webdav_pass"])

            # 5. 保存配置时回传打码值，真值必须保留
            payload = json.dumps({"api_key": data["api_key"], "webdav_pass": data["webdav_pass"], "temperature": 0.5}).encode("utf-8")
            req2 = urllib.request.Request(
                f"{base}/api/settings",
                data=payload,
                headers={"Content-Type": "application/json", "X-NT-Token": server_mod.API_TOKEN},
                method="POST",
            )
            with urllib.request.urlopen(req2) as r:
                self.assertEqual(r.status, 200)
            real = server_mod._load_settings()
            self.assertEqual(real["api_key"], "sk-1234567890abcdef")
            self.assertEqual(real["webdav_pass"], "my-secret-webdav-pass")
            self.assertEqual(real["temperature"], 0.5)
        finally:
            srv.shutdown()
            srv.server_close()

    def test_rpa_safe_unpickler_blocks_rce(self):
        class Exploit:
            def __reduce__(self):
                return (os.system, ("echo PWNED",))

        evil_blob = pickle.dumps({"a.rpy": Exploit()})
        with self.assertRaises(pickle.UnpicklingError):
            _safe_loads_rpa_index(evil_blob)

        # 正常 RPA-3.0 归档仍可读取
        rpa_path = os.path.join(self._tmp, "test.rpa")
        content = b'label start:\n    "Hello"\n'
        key = 0x12345678
        header_placeholder = b"RPA-3.0 0000000000000000 12345678\n"
        data_offset = len(header_placeholder)
        index_offset = data_offset + len(content)
        header = f"RPA-3.0 {index_offset:016x} {key:08x}\n".encode("ascii")
        index = {"script.rpy": [(data_offset ^ key, len(content) ^ key, b"")]}
        with open(rpa_path, "wb") as f:
            f.write(header)
            f.write(content)
            f.write(zlib.compress(pickle.dumps(index, protocol=2)))
        items = read_rpa_archive(rpa_path)
        self.assertEqual(items, [("script.rpy", content)])

    def test_save_restore_blocks_path_traversal(self):
        vault = os.path.join(self._tmp, "vault")
        os.makedirs(vault, exist_ok=True)
        snap_id = "test_snap_001"
        zp = os.path.join(vault, f"{snap_id}.zip")
        with zipfile.ZipFile(zp, "w") as zf:
            zf.writestr("nexttrans_save_meta.json", json.dumps({"id": snap_id}))
            zf.writestr("files/../../evil_escape.txt", b"bad1")
            zf.writestr("files/C:/evil_drive.txt", b"bad2")
            zf.writestr("files//evil_abs.txt", b"bad3")
            zf.writestr("files/slot1.save", b"good_save")

        target_dir = os.path.join(self._tmp, "target_saves")
        proj = project_mod.Project("save_proj")
        res = saves_mod.restore_backup(vault, snap_id, proj, target_dir=target_dir, safety_backup=False)
        self.assertEqual(res["restored_files"], 1)
        self.assertTrue(os.path.isfile(os.path.join(target_dir, "slot1.save")))
        self.assertFalse(os.path.exists(os.path.join(self._tmp, "evil_escape.txt")))


if __name__ == "__main__":
    unittest.main()
