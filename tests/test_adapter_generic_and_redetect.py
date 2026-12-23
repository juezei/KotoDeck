"""引擎误判逃生口与通用文本扫描回归测试（问题 62）。"""
from __future__ import annotations

import http.client
from http.server import ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from adapters import detect_adapter, get_adapter
import core.common as common_mod
import core.library.project as project_mod
from server import app as server_app


class GenericScanAndEngineEscapeHatchTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.projects_dir = self.tmp / "projects"
        self.projects_dir.mkdir(parents=True, exist_ok=True)
        self._patches = [
            patch.object(common_mod, "PROJECTS_DIR", str(self.projects_dir)),
            patch.object(project_mod, "PROJECTS_DIR", str(self.projects_dir)),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in reversed(self._patches):
            p.stop()
        self._tmp.cleanup()

    def test_rpgmaker_mz_loose_files_without_js_or_nested_detected_properly(self):
        """RPG Maker MZ 散文件（无 js/ 目录或嵌套一层子目录）应正确识别为 rpgmaker 并提取。"""
        # 1. 无 js/ 目录但存在 data/System.json + MapInfos.json
        g1 = self.tmp / "Nothing_MZ"
        (g1 / "data").mkdir(parents=True)
        (g1 / "data" / "System.json").write_text(json.dumps({"gameTitle": "Nothing"}), encoding="utf-8")
        (g1 / "data" / "MapInfos.json").write_text(json.dumps([None, {"id": 1, "name": "Void Room"}]), encoding="utf-8")
        (g1 / "data" / "Map001.json").write_text(json.dumps({
            "displayName": "Chapter One",
            "events": [None, {"id": 1, "pages": [{"list": [{"code": 401, "parameters": ["There is nothing here."]}]}]}],
        }), encoding="utf-8")

        ad1 = detect_adapter(str(g1))
        self.assertIsNotNone(ad1)
        self.assertEqual(ad1.name, "rpgmaker")
        proj1 = project_mod.open_or_create_project(str(g1), ad1.name)
        res1 = ad1.extract(proj1, str(g1))
        self.assertGreaterEqual(res1["scenes"], 1)
        self.assertGreaterEqual(res1["ui_items"], 2)

        # 2. game/ 子目录布局（如 Nothing/game/data/System.json）也能识别
        g2 = self.tmp / "Nested_MZ"
        (g2 / "game" / "data").mkdir(parents=True)
        (g2 / "game" / "js").mkdir(parents=True)
        (g2 / "game" / "data" / "System.json").write_text(json.dumps({"gameTitle": "Nested Game"}), encoding="utf-8")
        ad2 = detect_adapter(str(g2))
        self.assertIsNotNone(ad2)
        self.assertEqual(ad2.name, "rpgmaker")

    def test_generic_adapter_runs_generic_text_scan_and_exports_mtool(self):
        """generic 引擎不再直接拒绝提取：扫描可读 JSON/PO/CSV/文本子目录并过滤根噪声文件。"""
        g = self.tmp / "IndieGeneric"
        (g / "data").mkdir(parents=True)
        (g / "lang").mkdir(parents=True)
        (g / "README.txt").write_text("This readme should be ignored.", encoding="utf-8")
        (g / "notes.txt").write_text("No loader", encoding="utf-8")
        (g / "package.json").write_text(json.dumps({"name": "pkg_noise", "description": "noise"}), encoding="utf-8")
        (g / "data" / "dialog.json").write_text(json.dumps({
            "events": [{"code": 401, "parameters": ["Welcome to the silent town."]}],
            "title": "Silent Town",
            "asset": "img/hero.png",
        }), encoding="utf-8")
        (g / "lang" / "story.txt").write_text("Good morning, traveler!\n# comment line\n", encoding="utf-8")
        (g / "data" / "strings.po").write_text('msgid "Press Start"\nmsgstr ""\n', encoding="utf-8")

        proj = project_mod.Project("gen_scan_proj")
        proj.save_meta(name="IndieGeneric", engine="generic", game_dir=str(g))
        ad = get_adapter("generic")
        res = ad.extract(proj, str(g))
        self.assertFalse(res.get("skipped", False))
        self.assertTrue(res.get("generic_scan"))
        self.assertGreaterEqual(res["scenes"], 3)

        srcs = common_mod.unique_source_texts(
            common_mod.load_json(proj.contexts_path, {}),
            common_mod.load_json(proj.ui_path, {}),
        )
        self.assertIn("Welcome to the silent town.", srcs)
        self.assertIn("Silent Town", srcs)
        self.assertIn("Good morning, traveler!", srcs)
        self.assertIn("Press Start", srcs)
        self.assertNotIn("No loader", srcs)
        self.assertNotIn("img/hero.png", srcs)
        self.assertNotIn("This readme should be ignored.", srcs)

        # 提取出文本后支持 MTool 导出
        proj.update_cache({"Press Start": "按开始键"}, source="manual", status="locked")
        exp = ad.export_mtool(proj)
        self.assertFalse(exp.get("skipped", False))
        self.assertEqual(exp["translated"], 1)

        # 纯二进制/空目录返回明确中文引导，而非静默报错
        g_empty = self.tmp / "EmptyGeneric"
        g_empty.mkdir(parents=True)
        (g_empty / "data.bin").write_bytes(b"\x00\x01\x02\x03" * 20)
        proj_e = project_mod.Project("gen_empty_proj")
        proj_e.save_meta(name="EmptyGeneric", engine="generic", game_dir=str(g_empty))
        res_e = ad.extract(proj_e, str(g_empty))
        self.assertEqual(res_e["scenes"], 0)
        self.assertIn("重新识别", res_e.get("reason", ""))
        self.assertIn("OCR", res_e.get("reason", ""))

    def test_manual_engine_override_and_redetect_http_endpoints(self):
        """详情页手动修改引擎与 POST /redetect-engine 同步项目和当前版本引擎并允许立刻提取。"""
        g = self.tmp / "MisdetectedMZ"
        (g / "data").mkdir(parents=True)
        (g / "js").mkdir(parents=True)
        (g / "data" / "System.json").write_text(json.dumps({"gameTitle": "Escaped MZ"}), encoding="utf-8")
        (g / "data" / "Map001.json").write_text(json.dumps({
            "events": [None, {"id": 1, "pages": [{"list": [{"code": 401, "parameters": ["Hello from MZ!"]}]}]}],
        }), encoding="utf-8")

        # 模拟历史上被误判为 generic 入库
        proj = project_mod.open_or_create_project(str(g), "generic")
        self.assertEqual(proj.meta["engine"], "generic")

        srv = ThreadingHTTPServer(("127.0.0.1", 0), server_app.Handler)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close()))

        def post(path, body):
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
            headers = {"X-NT-Token": server_app.API_TOKEN, "Content-Type": "application/json"}
            conn.request("POST", path, json.dumps(body).encode("utf-8"), headers)
            resp = conn.getresponse()
            data = json.loads(resp.read().decode("utf-8"))
            conn.close()
            return resp.status, data

        # 1. 点击「重新识别」自动纠正为 rpgmaker，并同步 installations
        st1, d1 = post(f"/api/projects/{proj.id}/redetect-engine", {})
        self.assertEqual(st1, 200)
        self.assertTrue(d1["result"]["changed"])
        self.assertEqual(d1["result"]["detected_engine"], "rpgmaker")
        self.assertEqual(d1["project"]["engine"], "rpgmaker")
        self.assertEqual(d1["project"]["installations"][0]["engine"], "rpgmaker")

        # 2. 手动改引擎同步生效
        st2, d2 = post(f"/api/projects/{proj.id}/update-meta", {"engine": "generic"})
        self.assertEqual(st2, 200)
        self.assertEqual(d2["project"]["engine"], "generic")
        self.assertEqual(d2["project"]["installations"][0]["engine"], "generic")

        st3, d3 = post(f"/api/projects/{proj.id}/update-meta", {"engine": "rpgmaker"})
        self.assertEqual(st3, 200)
        self.assertEqual(d3["project"]["engine"], "rpgmaker")

        # 3. 纠正引擎后直接提取成功
        st4, d4 = post(f"/api/projects/{proj.id}/extract", {})
        self.assertEqual(st4, 200)
        self.assertGreaterEqual(d4["result"]["scenes"], 1)

    def test_evb_packed_rpgmaker_mz_detected_and_scan_survives_meta_permission_error(self):
        """回归问题 62 & 63：EVB 封包 MZ（无 data/System.json 但含 js/rmmz_core.js）判 rpgmaker；单项目 meta 权限冲突不拖垮扫盘。"""
        from core.library.identity import scan_games_root

        # 问题 62：模拟 NothingWINDOWS 结构（js/rmmz_core.js + plugins.js，无 data/System.json）
        g_evb = self.tmp / "NothingWINDOWS"
        (g_evb / "data" / "plugin").mkdir(parents=True)
        (g_evb / "js").mkdir(parents=True)
        (g_evb / "js" / "rmmz_core.js").write_text("// rmmz core", encoding="utf-8")
        (g_evb / "js" / "plugins.js").write_text(
            'var $plugins = [{"name":"UI","status":true,"parameters":{"title":"Nothing Title"}}];',
            encoding="utf-8",
        )
        (g_evb / "Game.exe").write_bytes(b"MZ" + b"\x00" * 64)

        ad = detect_adapter(str(g_evb))
        self.assertIsNotNone(ad)
        self.assertEqual(ad.name, "rpgmaker")

        proj_evb = project_mod.open_or_create_project(str(g_evb), ad.name)
        res = ad.extract(proj_evb, str(g_evb))
        self.assertEqual(res["scenes"], 0)
        self.assertEqual(res["ui_items"], 1)
        self.assertIn("Enigma Virtual Box", res.get("reason", ""))

        # 问题 63-a：load_json 遇到 Windows 瞬时 PermissionError 自动重试成功
        target_json = self.tmp / "transient.json"
        target_json.write_text('{"ok": true}', encoding="utf-8")
        real_open = open
        attempts = {"n": 0}

        def flaky_open(path, *args, **kwargs):
            if str(path) == str(target_json) and attempts["n"] < 2:
                attempts["n"] += 1
                raise PermissionError(13, "Permission denied", str(path))
            return real_open(path, *args, **kwargs)

        with patch("builtins.open", side_effect=flaky_open):
            loaded = common_mod.load_json(str(target_json))
        self.assertEqual(loaded, {"ok": True})
        self.assertEqual(attempts["n"], 2)

        # 问题 63-b：单个已有项目 meta.json 持续 PermissionError 时，scan_games_root 记日志跳过而不炸整次扫盘
        class _BrokenProj:
            id = "locked_proj"

            @property
            def meta(self):
                raise PermissionError(13, "Permission denied", "locked/meta.json")

        found = scan_games_root(str(self.tmp), [_BrokenProj()], max_depth=3)
        hit = next((x for x in found if x["name"] == "NothingWINDOWS"), None)
        self.assertIsNotNone(hit)
        self.assertEqual(hit["engine"], "rpgmaker")


if __name__ == "__main__":
    unittest.main()
