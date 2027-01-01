"""Ren'Py 适配器版本探测、Python 2/3 双兼容 loader 与挂载前预检测试（回归问题 58）。"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import core.common as common_mod
import core.project as project_mod
from core.library.packaging import export_standalone_patch
from core.runtime.launch_service import launch_game_project
from core.runtime.mount_sync import compute_project_mount_digest, install_hook_with_digest
from adapters.renpy.adapter import DICT_NAME, LOADER_NAME, RenPyAdapter
from adapters.renpy.compat import (
    extract_renpy_python_blocks,
    inspect_renpy_runtime,
    validate_renpy_loader_code,
)


class TestRenPyCompatAndPrecheck(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.mkdtemp(prefix="kt_renpy_compat_")
        self._orig = (common_mod.PROJECTS_DIR, project_mod.PROJECTS_DIR)
        common_mod.PROJECTS_DIR = self._tmp
        project_mod.PROJECTS_DIR = self._tmp

    def tearDown(self):
        common_mod.PROJECTS_DIR, project_mod.PROJECTS_DIR = self._orig
        shutil.rmtree(self._tmp, ignore_errors=True)

    def _make_game(self, name: str) -> str:
        root = os.path.join(self._tmp, name)
        os.makedirs(os.path.join(root, "game"), exist_ok=True)
        os.makedirs(os.path.join(root, "renpy"), exist_ok=True)
        return root

    def test_inspect_renpy_runtime_detects_py2_py3_and_legacy_warning(self):
        # 1. Ren'Py 7 (Python 2.7，如 Butterfly Soup)
        g7 = self._make_game("butterfly_rp7")
        with open(os.path.join(g7, "renpy", "vc_version.py"), "w", encoding="utf-8") as f:
            f.write("version = '7.3.5.606'\n")
        os.makedirs(os.path.join(g7, "lib", "windows-i686"), exist_ok=True)
        with open(os.path.join(g7, "lib", "windows-i686", "python27.dll"), "wb") as f:
            f.write(b"MZ")
        info7 = inspect_renpy_runtime(g7)
        self.assertEqual(info7["renpy_major"], 7)
        self.assertEqual(info7["renpy_version"], "7.3.5")
        self.assertEqual(info7["python_major"], 2)
        self.assertTrue(info7["is_legacy_py2"])
        self.assertEqual(info7["warnings"], [])

        # 2. Ren'Py 8 (Python 3)
        g8 = self._make_game("modern_rp8")
        with open(os.path.join(g8, "renpy", "__init__.py"), "w", encoding="utf-8") as f:
            f.write("version_tuple = VersionTuple(8, 2, 1, 24030407)\n")
        os.makedirs(os.path.join(g8, "lib", "py3-windows-x86_64"), exist_ok=True)
        info8 = inspect_renpy_runtime(g8)
        self.assertEqual(info8["renpy_major"], 8)
        self.assertEqual(info8["python_major"], 3)
        self.assertFalse(info8["is_legacy_py2"])

        # 3. 仅凭 game/cache/bytecode.rpyb 也能识别 Python 2
        g_cache = self._make_game("cache_only_rp7")
        os.makedirs(os.path.join(g_cache, "game", "cache"), exist_ok=True)
        with open(os.path.join(g_cache, "game", "cache", "bytecode.rpyb"), "wb") as f:
            f.write(b"RPYB")
        info_c = inspect_renpy_runtime(g_cache)
        self.assertEqual(info_c["python_major"], 2)
        self.assertTrue(info_c["is_legacy_py2"])

        # 4. 极早期 Ren'Py 6.18 输出兼容提醒
        g6 = self._make_game("ancient_rp6")
        with open(os.path.join(g6, "renpy", "vc_version.py"), "w", encoding="utf-8") as f:
            f.write("version = '6.18.3.761'\n")
        info6 = inspect_renpy_runtime(g6)
        self.assertEqual(info6["renpy_major"], 6)
        self.assertEqual(info6["python_major"], 2)
        self.assertTrue(info6["warnings"])
        self.assertIn("仅支持原版启动", info6["mount_block_reason"])
        with open(os.path.join(g6, "renpy", "vc_version.py"), "w", encoding="utf-8") as f:
            f.write("version = '6.99.14.3'\n")
        self.assertTrue(RenPyAdapter().get_capabilities(g6)["runtime_translate"])

    def _digital_copy(self):
        samples = Path(os.environ.get("KOTODECK_REAL_SAMPLES", "D:/download/KotoDeck测试"))
        sample = samples / "renpy-old-digital"
        if not sample.is_dir():
            self.skipTest("需要 Digital: A Love Story 的授权样本")
        root = Path(self._tmp, sample.name, "game")
        shutil.copytree(sample / "game", root)
        self.assertTrue((root / "python25.dll").is_file())
        proj = project_mod.Project("digital_159")
        proj.save_meta(game_dir=str(root), exe_path=str(root / "Digital.exe"), engine="renpy")
        return root, proj

    def test_digital_rejects_loader_before_any_writes(self):
        root, proj = self._digital_copy()
        ad = RenPyAdapter()
        for directory in (root.parent, root, root / "game"):
            info = inspect_renpy_runtime(str(directory))
            self.assertEqual((info["renpy_version"], info["python_major"], info["python_minor"]), ("6.10.2e", 2, 5))
            self.assertFalse(ad.get_capabilities(str(directory))["runtime_translate"])
        ad.uninstall_hook(proj, str(root))
        ad.extract(proj, str(root))
        summary = proj.stats()
        from tests.extraction_counts import current_count
        self.assertEqual((summary["total_unique"], summary["translated"]),
                         (current_count('renpy-old-digital', 323), 2))
        self.assertIn("原版启动", summary["mount_block_reason"])
        with self.assertRaisesRegex(ValueError, "Python 2.5.*OCR"):
            install_hook_with_digest(ad, proj, str(root))
        with self.assertRaisesRegex(ValueError, "Python 2.5.*OCR"):
            export_standalone_patch(proj)
        self.assertNotIn("runtime_token", proj.meta)
        self.assertFalse(list((root / "game").glob("*nexttrans*")))
        self.assertFalse(list(Path(proj.dir).glob("*.zip")))
        # 仅保留一种版本证据时也必须拦截。
        (root / "python25.dll").rename(root / "python25.dll.bak")
        self.assertIn("6.10.2e", proj.stats()["mount_block_reason"])
        (root / "python25.dll.bak").rename(root / "python25.dll")
        (root / "renpy/__init__.py").rename(root / "renpy/__init__.py.bak")
        self.assertIn("Python 2.5", proj.stats()["mount_block_reason"])

    def test_digital_launch_removes_stale_loader_even_with_current_digest(self):
        root, proj = self._digital_copy()
        RenPyAdapter().extract(proj, str(root))
        loader = root / "game" / LOADER_NAME
        template = Path(__file__).resolve().parents[1] / "adapters/renpy/loader_template.rpy"
        manager = Mock()
        manager.launch.return_value = {"pid": 1}
        for installed, vanilla in ((True, False), (False, False), (True, True)):
            if not loader.exists():
                shutil.copyfile(template, loader)
            proj.save_meta(hook_installed=installed, mounted_cache_digest=compute_project_mount_digest(proj))
            result = launch_game_project(proj, settings={"auto_mount_on_launch": True},
                                         body={"vanilla": vanilla}, process_manager=manager)
            self.assertTrue(result["vanilla"])
            self.assertIn("OCR", result["mount_block_reason"])
            self.assertFalse(result["temporarily_unmounted"] or result["auto_mounted"] or result["mount_refreshed"])
            self.assertFalse(loader.exists())
            manager.launch.call_args.kwargs["on_exit"](proj, 1)
            self.assertFalse(list((root / "game").glob("*nexttrans*")))
            self.assertFalse(proj.meta["hook_installed"])
            self.assertEqual(proj.meta["mounted_cache_digest"], "")

        shutil.copyfile(template, loader)
        manager.reset_mock()
        with patch.object(Path, "unlink", side_effect=PermissionError), self.assertRaisesRegex(ValueError, "清理失败"):
            launch_game_project(proj, settings={}, process_manager=manager)
        manager.launch.assert_not_called()

    def test_validate_renpy_loader_blocks_py3_only_constructs(self):
        bad_code = (
            "init -999 python:\n"
            "    import urllib.request\n"
            "    import os, threading\n"
            "    x = f'hello {1}'\n"
            "    t = threading.Thread(target=lambda: None, daemon=True)\n"
            "    req = urllib.request.Request('http://x', method='POST')\n"
            "    os.replace('a', 'b')\n"
            "    f = open('x', 'w', encoding='utf-8')\n"
            "    ok = isinstance(x, str)\n"
        )
        issues = validate_renpy_loader_code(bad_code, target_python_major=2)
        joined = "\n".join(issues)
        self.assertIn("f-string", joined)
        self.assertIn("urllib.request", joined)
        self.assertIn("daemon", joined)
        self.assertIn("method", joined)
        self.assertIn("os.replace", joined)
        self.assertIn("open(", joined)
        self.assertIn("isinstance", joined)

    def test_install_hook_passes_py2_precheck_cleans_stale_rpyc_and_executes(self):
        g7 = self._make_game("butterfly_mount")
        with open(os.path.join(g7, "renpy", "vc_version.py"), "w", encoding="utf-8") as f:
            f.write("version = '7.3.5.606'\n")
        stale_rpyc = os.path.join(g7, "game", LOADER_NAME + "c")
        with open(stale_rpyc, "wb") as f:
            f.write(b"STALE_BROKEN_RPYC")

        proj = project_mod.Project("butterfly_proj")
        proj.save_cache({
            "Hello, world!": "你好，世界！",
            "Welcome, [mc]!": "欢迎你，[mc]！",
            "Diya": "迪亚",
        })
        with patch.dict(os.environ, {"NEXTTRANS_SERVER_URL": ""}):
            res = RenPyAdapter().install_hook(proj, g7, capture_missed=True, auto_font=True)
        self.assertTrue(res["compat_checked"])
        self.assertEqual(res["renpy_version"], "7.3.5")
        self.assertEqual(res["python_major"], 2)
        self.assertFalse(os.path.exists(stale_rpyc))

        with open(res["loader"], "r", encoding="utf-8") as f:
            code = f.read()
        self.assertEqual(validate_renpy_loader_code(code, target_python_major=2), [])

        # 在隔离命名空间内实际执行生成的两个 init python 块（模拟无 gui 对象的旧版 Ren'Py）
        dict_path = os.path.join(g7, "game", DICT_NAME)
        orig_calls = []

        def orig_say(s):
            orig_calls.append(s)
            return s

        fake_config = types.SimpleNamespace(
            basedir=g7,
            say_menu_text_filter=orig_say,
            replace_text=None,
            underlay=[],
        )
        fake_style = types.SimpleNamespace(default=types.SimpleNamespace(font=None))
        notified = []
        fake_renpy = types.SimpleNamespace(
            loader=types.SimpleNamespace(load=lambda fn: open(dict_path, "rb")),
            Keymap=lambda **kw: kw,
            notify=lambda msg: notified.append(msg),
            restart_interaction=lambda: None,
            invoke_in_main_thread=lambda fn: fn(),
        )
        env = {"renpy": fake_renpy, "config": fake_config, "style": fake_style}
        for _ln, block_src in extract_renpy_python_blocks(code):
            exec(compile(block_src, LOADER_NAME, "exec"), env, env)
        self.addCleanup(env["atexit"].unregister, env["_nt_save_missed"])
        # 禁用测试内异步自动落盘线程，由下方主线程确定性验证无 os.replace 兜底写盘
        env["_nt_spawn"] = lambda _fn: None

        self.assertEqual(fake_config.say_menu_text_filter("Hello, world!"), "你好，世界！")
        self.assertEqual(orig_calls, ["Hello, world!"])
        self.assertEqual(fake_config.replace_text("Welcome, Diya!"), "欢迎你，迪亚！")
        # F8 切换原文后直接回原文，再切回中文
        env["_nt_toggle_lang"]()
        self.assertEqual(fake_config.say_menu_text_filter("Hello, world!"), "Hello, world!")
        env["_nt_toggle_lang"]()
        self.assertEqual(fake_config.say_menu_text_filter("Hello, world!"), "你好，世界！")
        self.assertEqual(len(notified), 2)

        # 未命中文本记入 missed 并可原子落盘（模拟 Python 2 无 os.replace）
        fake_config.say_menu_text_filter("Unseen English line")
        with patch.object(env["os"], "replace", None, create=True):
            env["_nt_save_missed"]()
        missed_file = os.path.join(g7, "nexttrans_missed.json")
        self.assertTrue(os.path.isfile(missed_file))
        with open(missed_file, "r", encoding="utf-8") as f:
            self.assertIn("Unseen English line", json.load(f))

        # 卸载零残留（包含运行期写入根目录的 nexttrans_missed.json 与 .tmp，回归问题 64）
        missed_tmp = os.path.join(g7, "nexttrans_missed.json.tmp")
        with open(missed_tmp, "w", encoding="utf-8") as f:
            f.write("{}")
        un = RenPyAdapter().uninstall_hook(proj, g7)
        self.assertIn(LOADER_NAME, un["removed"])
        self.assertIn(DICT_NAME, un["removed"])
        self.assertIn("nexttrans_missed.json", un["removed"])
        self.assertFalse(os.path.exists(res["loader"]))
        self.assertFalse(os.path.exists(res["dict"]))
        self.assertFalse(os.path.exists(missed_file))
        self.assertFalse(os.path.exists(missed_tmp))

    def test_install_hook_aborts_cleanly_if_precheck_fails(self):
        g7 = self._make_game("broken_tpl_rp7")
        with open(os.path.join(g7, "renpy", "vc_version.py"), "w", encoding="utf-8") as f:
            f.write("version = '7.4.11.2266'\n")
        proj = project_mod.Project("broken_tpl_proj")
        proj.save_cache({"Hello": "你好"})

        with patch("adapters.renpy.adapter.validate_renpy_loader_code", return_value=["第 10 行使用了 f-string"]):
            with self.assertRaisesRegex(RuntimeError, "兼容预检未通过"):
                RenPyAdapter().install_hook(proj, g7)

        # 预检失败绝不写入 loader 或 dict，游戏目录零污染
        self.assertFalse(os.path.exists(os.path.join(g7, "game", LOADER_NAME)))
        self.assertFalse(os.path.exists(os.path.join(g7, "game", DICT_NAME)))


if __name__ == "__main__":
    unittest.main()
