"""Unity 引擎适配器：自动识别 UnityPlayer.dll，桥接 BepInEx / XUnity.AutoTranslator。

工作方式：
  - detect：检测 UnityPlayer.dll 或 *_Data/globalgamemanagers；
  - extract：提取语言表、TextAsset、XUnity 捕获词典和 ManualTransFile 对照；
  - install_hook：生成 XUnity.AutoTranslator 标准译文文件
    BepInEx/Translation/zh-CN/Text/NextTrans.txt（原文=译文，自动转义换行与等号）；
  - uninstall_hook：删除 NextTrans.txt，零残留还原。
"""
import configparser
import hashlib
import io
from pathlib import Path
import os
import shutil

from adapters.base import EngineAdapter
from adapters.unity.bepinex_probe import probe_unity_bepinex_env
from .assets import _extract_unity_text_assets
from .localization import dictionary_rows, preview
from core.common import load_json, save_json, unique_source_texts, validate

OUT_REL = os.path.join("BepInEx", "Translation", "zh-CN", "Text", "NextTrans.txt")
XUNITY_INI_REL = os.path.join("BepInEx", "config", "AutoTranslatorConfig.ini")


def _esc_xunity(s):
    return s.replace("\\", "\\\\").replace("\n", "\\n").replace("\r", "").replace("=", "\\=")


def _resolve_xunity_layout(root: str) -> tuple[str, str, bool]:
    """自动识别 Unity 游戏的 XUnity 挂载布局（优先 BepInEx，兼容 ReiPatcher 独立 AutoTranslator 目录）。

    返回: (out_rel_path, ini_rel_path, xunity_detected)
    """
    has_bep = os.path.isdir(os.path.join(root, "BepInEx"))
    has_auto = os.path.isdir(os.path.join(root, "AutoTranslator"))
    if has_bep or not has_auto:
        return OUT_REL, XUNITY_INI_REL, has_bep

    ini_rel = os.path.join("AutoTranslator", "Config.ini")
    ini_abs = os.path.join(root, ini_rel)
    lang = ""
    if os.path.isfile(ini_abs):
        try:
            cp = configparser.RawConfigParser()
            cp.read(ini_abs, encoding="utf-8-sig")
            lang = str(cp.get("General", "Language", fallback="") or "").strip()
        except Exception:
            lang = ""
    if not lang:
        tr_dir = os.path.join(root, "AutoTranslator", "Translation")
        for cand in ("zh-CN", "zh", "zh-Hans", "chs"):
            if os.path.isdir(os.path.join(tr_dir, cand)):
                lang = cand
                break
    lang = lang or "zh-CN"
    out_rel = os.path.join("AutoTranslator", "Translation", lang, "Text", "NextTrans.txt")
    return out_rel, ini_rel, True


class UnityAdapter(EngineAdapter):
    name = "unity"
    display_name = "Unity (BepInEx)"
    capabilities = {
        "runtime_translate": True,
        "live_override": False,
        "saves_backup": True,
        "standalone_patch": True,
        "font_config": False,
        "tl_export": False,
    }

    def detect(self, game_dir: str) -> bool:
        p = os.path.abspath(game_dir)
        if not os.path.isdir(p):
            return False
        if os.path.exists(os.path.join(p, "UnityPlayer.dll")):
            return True
        for fn in os.listdir(p):
            if fn.endswith("_Data") and os.path.isdir(os.path.join(p, fn)):
                if os.path.exists(os.path.join(p, fn, "globalgamemanagers")):
                    return True
        return False

    def localization_preview(self, game_dir: str, *, offset=0, limit=50) -> dict:
        return preview(game_dir, offset=offset, limit=limit)

    def _extract(self, proj, game_dir, progress_cb, stop_event):
        root = os.path.abspath(game_dir)
        ui_items, dictionary_scan = dictionary_rows(root)
        ta_info = _extract_unity_text_assets(root, ui_items, set(), stop_event=stop_event)
        ta_info['scan']['failed_files'].extend(dictionary_scan.pop('failed_files'))
        ta_info['xunity'] = dictionary_scan
        if stop_event and stop_event.is_set():
            return {}
        save_json(proj.contexts_path, {"engine": "Unity", "total_scenes": 0, "stats": {"ui_text": len(ui_items), "text_asset_items": ta_info["text_asset_items"]}, "scenes": []})
        save_json(proj.ui_path, {"count": len(ui_items), "items": ui_items})
        save_json(proj.glossary_path, load_json(proj.glossary_path, []))
        asset_scan = ta_info.get('scan', {})
        save_json(proj.audit_path, {"missed_count": None, "samples": [], "scan": ta_info,
                                    "failed_files": asset_scan.get('failed_files', [])})
        _, _, xunity_detected = _resolve_xunity_layout(root)
        unity_env = probe_unity_bepinex_env(root)
        bepinex_detected = unity_env["bepinex_installed"]
        ret = {
            "ui_items": len(ui_items),
            "imported_existing": 0,
            "bepinex_detected": bepinex_detected,
            "xunity_detected": xunity_detected,
            "unity_env": unity_env,
            "unitypy_available": ta_info["unitypy_available"],
            "text_assets_scanned": ta_info["text_assets_scanned"],
            "text_asset_items": ta_info["text_asset_items"],
        }
        if not ui_items:
            if asset_scan['found'] and not ta_info['unitypy_available']:
                ret['reason'] = '发现 Unity 资产，但离线读取组件不可用，请检查安装包或导入现有词典。'
            elif asset_scan['failed_files'] or asset_scan['oversized']:
                ret['reason'] = '部分 Unity 资源无法读取，请查看提取审计中的文件记录。'
            elif not unity_env["ready_for_runtime_hook"]:
                ret["reason"] = (
                    f"检测到 Unity {unity_env['backend_label']}，但尚未安装 BepInEx + XUnity.AutoTranslator"
                    f"（推荐：{unity_env['recommended_bepinex']} + {unity_env['recommended_xunity']}）；"
                    "未发现现成词库或可直接读取的明文文本资产，请按上方引导安装插件后先运行游戏一次采集文本，"
                    "导入 ManualTransFile.json，或直接使用局内截屏/连续 OCR"
                )
            else:
                ret["reason"] = (
                    "已检测到 XUnity.AutoTranslator，但当前翻译字典尚为空："
                    "请先启动游戏进入主菜单或剧情对话界面触发自动文本采集，再返回点击「提取文本」；"
                    "也可直接导入现成词典或使用局内 OCR"
                )
        return ret

    def install_hook(self, proj, game_dir: str, capture_missed: bool = True, configure_custom_endpoint: bool = True) -> dict:
        root = os.path.abspath(game_dir)
        out_rel, ini_rel, xunity_detected = _resolve_xunity_layout(root)
        unity_env = probe_unity_bepinex_env(root)
        out_p = os.path.join(root, out_rel)
        os.makedirs(os.path.dirname(out_p), exist_ok=True)
        cache = proj.load_cache(exclude_sources=("ocr",))
        lines = ["// Generated by NextTrans"]
        count = 0
        for src, dst in cache.items():
            if src.startswith("r:") or src.startswith("sr:"):
                lines.append(f"{src}={dst}")
                count += 1
            elif not validate(src, dst, engine="unity"):
                lines.append(f"{_esc_xunity(src)}={_esc_xunity(dst)}")
                count += 1
        with open(out_p, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines) + "\n")

        ini_configured = False
        ini_path = os.path.join(root, ini_rel)
        patch_meta_path = ini_path + ".ntpatch.json"
        if configure_custom_endpoint and os.path.isfile(ini_path):
            cp = configparser.RawConfigParser()
            cp.optionxform = str
            cp.read(ini_path, encoding="utf-8-sig")
            first_install = not os.path.exists(patch_meta_path)
            if first_install:
                prev_meta = {
                    "prev_endpoint": cp.get("Service", "Endpoint", fallback=None),
                    "prev_custom_url": cp.get("Custom", "Url", fallback=None),
                }
            if not cp.has_section("Service"):
                cp.add_section("Service")
            cp.set("Service", "Endpoint", "CustomTranslate")
            if not cp.has_section("Custom"):
                cp.add_section("Custom")
            live_url = os.environ.get("NEXTTRANS_SERVER_URL", "http://127.0.0.1:8765").rstrip("/")
            cp.set("Custom", "Url", f"{live_url}/api/xunity/translate?project_id={proj.id}")
            buf = io.StringIO()
            cp.write(buf, space_around_delimiters=False)
            mounted = buf.getvalue().encode('utf-8')
            if first_install:
                backup = Path(ini_path + '.ntbak')
                if not backup.exists():
                    shutil.copy2(ini_path, backup)
                    prev_meta['mounted_sha256'] = hashlib.sha256(mounted).hexdigest()
                    prev_meta['original_sha256'] = hashlib.sha256(backup.read_bytes()).hexdigest()
                save_json(patch_meta_path, prev_meta)
            Path(ini_path).write_bytes(mounted)
            ini_configured = True

        proj.save_meta(hook_installed=True)
        ret = {
            "out": out_p,
            "entries": count,
            "bepinex_detected": unity_env["bepinex_installed"],
            "xunity_detected": xunity_detected,
            "custom_endpoint_configured": ini_configured,
            "unity_env": unity_env,
        }
        if unity_env["warning"]:
            ret["bepinex_warning"] = unity_env["warning"]
        return ret

    def uninstall_hook(self, proj, game_dir: str) -> dict:
        root = os.path.abspath(game_dir)
        out_rel, ini_rel, _ = _resolve_xunity_layout(root)
        out_p = os.path.join(root, out_rel)
        removed = []
        if os.path.exists(out_p):
            os.remove(out_p)
            removed.append(out_rel)
        ini_path = os.path.join(root, ini_rel)
        patch_meta_path = ini_path + ".ntpatch.json"
        bak_path = ini_path + ".ntbak"
        if os.path.isfile(ini_path) and os.path.isfile(patch_meta_path):
            meta = load_json(patch_meta_path, {})
            cp = configparser.RawConfigParser()
            cp.optionxform = str
            cp.read(ini_path, encoding="utf-8-sig")
            if cp.get('Service', 'Endpoint', fallback=None) == 'CustomTranslate':
                if meta.get("prev_endpoint") is not None:
                    cp.set("Service", "Endpoint", meta["prev_endpoint"])
                else:
                    cp.remove_option("Service", "Endpoint")
                if not cp.options("Service"):
                    cp.remove_section("Service")
            if '/api/xunity/translate?project_id=' in cp.get('Custom', 'Url', fallback=''):
                if meta.get("prev_custom_url") is not None:
                    cp.set("Custom", "Url", meta["prev_custom_url"])
                else:
                    cp.remove_option("Custom", "Url")
                if not cp.options("Custom"):
                    cp.remove_section("Custom")
            # Restore original formatting only if neither file changed after installation.
            backup = Path(bak_path)
            own_backup = (backup.is_file() and meta.get('original_sha256') ==
                          hashlib.sha256(backup.read_bytes()).hexdigest())
            if own_backup and meta.get('mounted_sha256') == hashlib.sha256(Path(ini_path).read_bytes()).hexdigest():
                os.replace(backup, ini_path)
            else:
                buf = io.StringIO()
                cp.write(buf, space_around_delimiters=False)
                Path(ini_path).write_bytes((buf.getvalue().rstrip('\n') + '\n').encode('utf-8'))
                if own_backup:
                    backup.unlink()
            os.remove(patch_meta_path)
            removed.append("reverted NextTrans keys in AutoTranslatorConfig.ini")
        elif os.path.exists(bak_path):
            shutil.move(bak_path, ini_path)
            removed.append("restored AutoTranslatorConfig.ini")
        proj.save_meta(hook_installed=False)
        return {"removed": removed}

    def export_mtool(self, proj, out_path: str = None, template_path: str = None, include_empty: bool = False) -> dict:
        out_path = out_path or proj.mtool_path
        dc, ui = load_json(proj.contexts_path, {"scenes": []}), load_json(proj.ui_path, {"items": []})
        cache = proj.load_cache()
        mtool, translated, missing = {}, 0, 0
        for src in unique_source_texts(dc, ui):
            dst = cache.get(src)
            if dst is None or validate(src, dst, engine="unity"):
                missing += 1
                if include_empty:
                    mtool[src] = src
            else:
                mtool[src] = dst
                translated += 1
        if mtool:
            save_json(out_path, mtool, indent=4)
        return {"out": out_path, "total": len(mtool), "translated": translated, "missing": missing}
