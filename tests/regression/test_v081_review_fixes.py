"""NextTrans v0.8.1 代码审查修复回归测试。"""
import http.client
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from unittest import mock

from core.common import APP_VERSION, detect_source_lang
import core.project as proj_mod
from core.project import Project, validate_project_id
from core import translator as tr_mod
from adapters.tyrano.adapter import TyranoAdapter
from adapters.unity.adapter import UnityAdapter
from adapters.rpgmaker.adapter import RPGMakerAdapter
import server.app as server_app


class TestV081ReviewFixes(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="nexttrans_v081_")
        self._orig_projects_dir = proj_mod.PROJECTS_DIR
        proj_mod.PROJECTS_DIR = os.path.join(self.tmp, "projects")
        os.makedirs(proj_mod.PROJECTS_DIR, exist_ok=True)
        self._orig_buckets = dict(server_app.RUNTIME_RATE_BUCKETS)
        server_app.RUNTIME_RATE_BUCKETS.clear()

    def tearDown(self):
        proj_mod.PROJECTS_DIR = self._orig_projects_dir
        server_app.RUNTIME_RATE_BUCKETS.clear()
        server_app.RUNTIME_RATE_BUCKETS.update(self._orig_buckets)
        shutil.rmtree(self.tmp, ignore_errors=True)

    # ── P0-1: project_id 路径穿越防护 ──
    def test_p0_1_project_id_traversal_rejected(self):
        for bad in ("../evil", "..\\evil", "a/b", "a\\b", "C:/Windows", "", "   ", ".hidden", "foo..bar"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    validate_project_id(bad)
                with self.assertRaises(ValueError):
                    Project(bad)

        # 合法 ID（含中文、连字符、下划线）应通过
        p = Project("测试游戏_v1-0")
        self.assertTrue(os.path.isdir(p.dir))

    # ── P0-2 / P0-3: LAN Token 边界、请求体大小限制、限流、非法 project_id 400 ──
    def test_p0_2_3_http_security_boundaries(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), server_app.Handler)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            # 1) 回环客户端握手接口应返回 token
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request("GET", "/")
            r = conn.getresponse()
            body = json.loads(r.read().decode("utf-8", errors="replace"))
            self.assertEqual(r.status, 200)
            self.assertEqual(body.get("token"), server_app.API_TOKEN)
            conn.close()

            # 2) 非回环（LAN）客户端握手接口不得返回 token
            with mock.patch.object(server_app.Handler, "_is_loopback_client", return_value=False):
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                conn.request("GET", "/")
                r = conn.getresponse()
                body = json.loads(r.read().decode("utf-8", errors="replace"))
                self.assertEqual(r.status, 200)
                self.assertNotIn("token", body)
                conn.close()

                # 非回环客户端无 token 访问 /api/runtime/translate 应返回 401
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                conn.request(
                    "POST",
                    "/api/runtime/translate",
                    body=json.dumps({"project_id": "demo", "texts": ["Hi"]}),
                    headers={"Content-Type": "application/json"},
                )
                r = conn.getresponse()
                r.read()
                self.assertEqual(r.status, 401)
                conn.close()

                # 非回环客户端无 token 访问 /api/xunity/translate 应返回 401
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                conn.request("GET", "/api/xunity/translate?project_id=demo&text=Hi")
                r = conn.getresponse()
                r.read()
                self.assertEqual(r.status, 401)
                conn.close()

            # 3) 路径穿越 project_id 应返回 400
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            conn.request(
                "GET",
                "/api/projects/..%2Fevil/status",
                headers={"X-NT-Token": server_app.API_TOKEN},
            )
            r = conn.getresponse()
            r.read()
            self.assertEqual(r.status, 400)
            conn.close()

            # 4) /api/runtime/translate 超过大小上限应返回 413
            with mock.patch.object(server_app, "RUNTIME_MAX_BODY_BYTES", 256):
                big_payload = json.dumps({"project_id": "demo", "texts": ["A" * 512]})
                conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                conn.request(
                    "POST",
                    "/api/runtime/translate",
                    body=big_payload,
                    headers={"Content-Type": "application/json"},
                )
                r = conn.getresponse()
                r.read()
                self.assertEqual(r.status, 413)
                conn.close()
            # 5) 限流触发应返回 429
            server_app.RUNTIME_RATE_BUCKETS.clear()
            with mock.patch.object(server_app, "RUNTIME_RATE_LIMIT_PER_MIN", 2):
                for idx in range(3):
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                    conn.request(
                        "POST",
                        "/api/runtime/translate",
                        body=json.dumps({"project_id": "demo", "texts": []}),
                        headers={"Content-Type": "application/json"},
                    )
                    r = conn.getresponse()
                    r.read()
                    conn.close()
                    if idx < 2:
                        self.assertEqual(r.status, 200)
                    else:
                        self.assertEqual(r.status, 429)
        finally:
            srv.shutdown()
            srv.server_close()

    # ── P1-1: 运行时并发 singleflight 去重 ──
    def test_p1_1_runtime_translate_singleflight_dedup(self):
        proj = Project("sf_proj")
        proj.save_meta(name="SF", engine="tyrano")
        call_count = 0
        count_lock = threading.Lock()
        def fake_call_llm(cfg, messages, *args, **kwargs):
            nonlocal call_count
            with count_lock:
                call_count += 1
            time.sleep(0.15)
            return json.dumps([{"id": "0", "dst": "你好世界"}], ensure_ascii=False)

        results = []
        errors = []

        def worker():
            try:
                res = tr_mod.translate_runtime_texts(proj, ["Hello world"], cfg={"api_key": "k", "model": "m", "api_url": "http://x"})
                results.append(res)
            except Exception as e:
                errors.append(e)

        with mock.patch.object(tr_mod, "call_llm", side_effect=fake_call_llm):
            threads = [threading.Thread(target=worker) for _ in range(5)]
            for th in threads:
                th.start()
            for th in threads:
                th.join(timeout=5)

        self.assertEqual(errors, [])
        self.assertEqual(len(results), 5)
        self.assertEqual(call_count, 1)
        for r in results:
            self.assertEqual(r["translations"].get("Hello world"), "你好世界")

    # ── P1-2 & P2-2: Tyrano loader 重试退避与 capture_missed 开关（Node.js 实测） ──
    def test_p1_2_tyrano_loader_retry_and_capture_flag(self):
        game_dir = os.path.join(self.tmp, "tyrano_retry")
        os.makedirs(os.path.join(game_dir, "data", "scenario"), exist_ok=True)
        os.makedirs(os.path.join(game_dir, "tyrano"), exist_ok=True)
        with open(os.path.join(game_dir, "index.html"), "w", encoding="utf-8") as f:
            f.write("<html><body><div id='tyrano_base'></div></body></html>")

        proj = Project("ty_retry")
        proj.save_meta(name="TyRetry", engine="tyrano")
        adapter = TyranoAdapter()
        # 1) capture_missed=False 应写入 var CAPTURE_MISSED = false 且不触发实时翻译请求
        adapter.install_hook(proj, game_dir, capture_missed=False)
        loader_path = os.path.join(game_dir, "tyrano", "nexttrans_loader.js")
        with open(loader_path, "r", encoding="utf-8") as f:
            loader_code = f.read()
        self.assertNotIn("__CAPTURE_MISSED__", loader_code)
        self.assertIn("var CAPTURE_MISSED = false;", loader_code)

        def run_node_case(path_js):
            harness = f"""
const fs = require('fs');
let trCalls = 0;
let fakeNow = 1000000;
Date.now = () => fakeNow;
global.window = {{}};
global.document = {{ readyState: 'complete', addEventListener: () => {{}}, getElementById: () => null, createElement: () => ({{}}), head: {{ appendChild: () => {{}} }} }};
const _realSetTimeout = setTimeout;
global.setTimeout = (fn, ms) => {{
  fakeNow += (ms || 0) + 5000;
  return _realSetTimeout(fn, 5);
}};
global.setInterval = () => 0;
global.XMLHttpRequest = function() {{
  this._url = '';
  this._method = 'GET';
  this.readyState = 0;
  this.status = 0;
  this.responseText = '';
  this.open = (m, u) => {{ this._method = m; this._url = u; }};
  this.setRequestHeader = () => {{}};
  this.overrideMimeType = () => {{}};
  this.send = () => {{
    if (this._url.indexOf('nexttrans_dict.json') >= 0) {{
      this.readyState = 4;
      this.status = 200;
      this.responseText = '{{}}';
      return;
    }}
    if (this._url.indexOf('/api/runtime/translate') >= 0) {{
      trCalls += 1;
      _realSetTimeout(() => {{
        this.readyState = 4;
        if (trCalls < 3) {{
          this.status = 500;
          this.responseText = '';
        }} else {{
          this.status = 200;
          this.responseText = JSON.stringify({{ translations: {{ 'Retry me': '重试成功' }} }});
        }}
        if (typeof this.onreadystatechange === 'function') this.onreadystatechange();
      }}, 5);
    }}
  }};
}};
let applied = [];
global.window.TYRANO = {{
  kag: {{
    ftag: {{
      master_tag: {{
        text: {{ start: function(pm) {{ applied.push(pm.val); }} }},
        glink: {{ start: function(pm) {{}} }}
      }}
    }}
  }}
}};
eval(fs.readFileSync({json.dumps(path_js)}, 'utf8'));
window.TYRANO.kag.ftag.master_tag.text.start({{ val: 'Retry me' }});
_realSetTimeout(() => {{
  window.TYRANO.kag.ftag.master_tag.text.start({{ val: 'Retry me' }});
  console.log(JSON.stringify({{ trCalls, translated: applied[applied.length - 1] }}));
}}, 120);
"""
            proc = subprocess.run(["node", "-e", harness], capture_output=True, text=True, encoding="utf-8", timeout=10)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            return json.loads(proc.stdout.strip().splitlines()[-1])

        out_off = run_node_case(loader_path)
        self.assertEqual(out_off["trCalls"], 0)
        self.assertEqual(out_off["translated"], "Retry me")

        # 2) capture_missed=True 应在前 2 次失败后退避重试，第 3 次成功并生效
        adapter.install_hook(proj, game_dir, capture_missed=True)
        out_on = run_node_case(loader_path)
        self.assertEqual(out_on["trCalls"], 3)
        self.assertEqual(out_on["translated"], "重试成功")

    # ── P1-3: 三引擎增量卸载保留用户后续修改 ──
    def test_p1_3_incremental_uninstall_preserves_user_edits(self):
        # 1) Tyrano index.html
        ty_dir = os.path.join(self.tmp, "ty_inc")
        os.makedirs(os.path.join(ty_dir, "tyrano"), exist_ok=True)
        idx_path = os.path.join(ty_dir, "index.html")
        with open(idx_path, "w", encoding="utf-8") as f:
            f.write("<html><body><div>Game</div></body></html>")
        p_ty = Project("ty_inc")
        p_ty.save_meta(name="TyInc", engine="tyrano")
        ty_adapter = TyranoAdapter()
        ty_adapter.install_hook(p_ty, ty_dir)
        # 用户在挂载后追加自定义脚本
        with open(idx_path, "r", encoding="utf-8") as f:
            html_after = f.read()
        with open(idx_path, "w", encoding="utf-8") as f:
            f.write(html_after.replace("<div>Game</div>", "<div>Game</div><script src='user_mod.js'></script>"))
        ty_adapter.uninstall_hook(p_ty, ty_dir)
        with open(idx_path, "r", encoding="utf-8") as f:
            html_final = f.read()
        self.assertIn("user_mod.js", html_final)
        self.assertNotIn("nexttrans_loader.js", html_final)

        # 2) Unity AutoTranslatorConfig.ini
        u_dir = os.path.join(self.tmp, "unity_inc")
        cfg_dir = os.path.join(u_dir, "BepInEx", "config")
        os.makedirs(cfg_dir, exist_ok=True)
        ini_path = os.path.join(cfg_dir, "AutoTranslatorConfig.ini")
        with open(ini_path, "w", encoding="utf-8") as f:
            f.write("[Service]\nEndpoint=GoogleTranslate\n")
        p_u = Project("u_inc")
        p_u.save_meta(name="UInc", engine="unity")
        u_adapter = UnityAdapter()
        u_adapter.install_hook(p_u, u_dir, configure_custom_endpoint=True)
        # 用户在挂载后追加自定义节
        with open(ini_path, "a", encoding="utf-8") as f:
            f.write("\n[Behaviour]\nMaxCharactersPerTranslation=200\n")
        u_adapter.uninstall_hook(p_u, u_dir)
        with open(ini_path, "r", encoding="utf-8") as f:
            ini_final = f.read()
        self.assertIn("Endpoint=GoogleTranslate", ini_final)
        self.assertIn("MaxCharactersPerTranslation=200", ini_final)
        self.assertNotIn("CustomTranslate", ini_final)

        # 3) RPG Maker plugins.js
        rm_dir = os.path.join(self.tmp, "rm_inc")
        os.makedirs(os.path.join(rm_dir, "js", "plugins"), exist_ok=True)
        os.makedirs(os.path.join(rm_dir, "data"), exist_ok=True)
        pjs_path = os.path.join(rm_dir, "js", "plugins.js")
        with open(pjs_path, "w", encoding="utf-8") as f:
            f.write('var $plugins =\n[\n{"name":"Core","status":true,"description":"","parameters":{}}\n];\n')
        p_rm = Project("rm_inc")
        p_rm.save_meta(name="RMInc", engine="rpgmaker")
        rm_adapter = RPGMakerAdapter()
        rm_adapter.install_hook(p_rm, rm_dir)
        # 用户在挂载后添加新插件
        with open(pjs_path, "r", encoding="utf-8") as f:
            pjs_after = f.read()
        with open(pjs_path, "w", encoding="utf-8") as f:
            f.write(pjs_after.replace("\n];", ',\n{"name":"UserMod","status":true,"description":"","parameters":{}}\n];'))
        rm_adapter.uninstall_hook(p_rm, rm_dir)
        with open(pjs_path, "r", encoding="utf-8") as f:
            pjs_final = f.read()
        self.assertIn('"name":"UserMod"', pjs_final)
        self.assertNotIn("NextTransLoader", pjs_final)

    # ── P2-1: 短句日韩语检测与版本号 ──
    def test_p2_1_short_ja_ko_detection_and_version(self):
        self.assertGreaterEqual(tuple(int(x) for x in APP_VERSION.partition('-')[0].split(".")), (0, 8, 1))
        self.assertEqual(detect_source_lang(["本当に？"]), "ja")
        self.assertEqual(detect_source_lang(["정말?"]), "ko")
        self.assertEqual(detect_source_lang(["Hello world"]), "en")


if __name__ == "__main__":
    unittest.main()
