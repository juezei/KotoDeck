"""NSIS 安装引导多语言/目录防污染保护与 ui_language 配置预留回归测试。"""
import json
from pathlib import Path
import tempfile
import unittest

from server.settings_store import load_settings, save_settings

ROOT = Path(__file__).resolve().parent.parent
TAURI_DIR = ROOT / "desktop" / "src-tauri"
TAURI_CONF = TAURI_DIR / "tauri.conf.json"
NSIS_HOOKS = TAURI_DIR / "nsis" / "hooks.nsh"


class NsisAndI18nConfigTests(unittest.TestCase):
    def test_settings_ui_language_default_persist_and_sanitize(self):
        """settings_store 预留 ui_language：默认 auto，支持 auto/zh-CN/en，非法值自动归一化为 auto。"""
        with tempfile.TemporaryDirectory() as tmp:
            sp = str(Path(tmp) / "settings.json")
            st0 = load_settings(sp)
            self.assertEqual(st0["ui_language"], "auto")

            st1 = save_settings({"ui_language": "en"}, sp)
            self.assertEqual(st1["ui_language"], "en")

            st2 = save_settings({"ui_language": "zh-CN"}, sp)
            self.assertEqual(st2["ui_language"], "zh-CN")

            st3 = save_settings({"ui_language": "invalid-lang"}, sp)
            self.assertEqual(st3["ui_language"], "auto")

    def test_tauri_nsis_auto_system_language_config(self):
        """tauri.conf.json 配置 NSIS 跟随系统语言（英/简中/繁中/日），不弹多余语言框并指定图标与钩子。"""
        conf = json.loads(TAURI_CONF.read_text(encoding="utf-8"))
        nsis = conf["bundle"]["windows"]["nsis"]
        self.assertEqual(nsis["languages"], ["English", "SimpChinese", "TradChinese", "Japanese"])
        self.assertIs(nsis["displayLanguageSelector"], False)
        self.assertEqual(nsis["installerIcon"], "icons/icon.ico")
        self.assertEqual(nsis["installerHooks"], "nsis/hooks.nsh")

    def test_nsis_hooks_bom_dir_guard_and_multilang_uninstall(self):
        """hooks.nsh 必须保留 UTF-8 BOM、包含共享父目录防污染保护及 4 语卸载确认弹窗。"""
        raw = NSIS_HOOKS.read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"), "NSIS Unicode hooks.nsh must start with UTF-8 BOM")
        text = raw.decode("utf-8-sig")
        for needle in (
            "!macro NSIS_HOOK_PREINSTALL",
            "${IfNot} ${Silent}",
            "${AndIf} $UpdateMode <> 1",
            'StrCpy $INSTDIR "$0\\${PRODUCTNAME}"',
            "SetOutPath $INSTDIR",
            'IfFileExists "$INSTDIR\\${MAINBINARYNAME}.exe" kotodeck_clean_internal 0',
            'IfFileExists "$INSTDIR\\kotodeck-server.exe" kotodeck_clean_internal kotodeck_clean_internal_done',
            'RMDir /r "$INSTDIR\\_internal"',
            "!macro NSIS_HOOK_POSTINSTALL",
            "!macro NSIS_HOOK_POSTUNINSTALL",
            "${If} $UpdateMode <> 1",
            "${If} $LANGUAGE = 2052",
            "${ElseIf} $LANGUAGE = 1028",
            "${ElseIf} $LANGUAGE = 1041",
        ):
            self.assertIn(needle, text)
        # Ensure _internal cleanup appears in both pre-install upgrade and post-uninstall hooks
        self.assertGreaterEqual(text.count('RMDir /r "$INSTDIR\\_internal"'), 2)


if __name__ == "__main__":
    unittest.main()
