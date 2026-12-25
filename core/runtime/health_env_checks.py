"""C4 游戏健康检查环境项：挂载依赖、挂载残留与中文字体支持（从 health_check.py 解耦）。"""
from __future__ import annotations

import os
from typing import Any

_FONT_CANDIDATES = (
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\msyh.ttf",
    r"C:\Windows\Fonts\simhei.ttf",
    r"C:\Windows\Fonts\simsun.ttc",
    r"C:\Windows\Fonts\NotoSansCJK-Regular.ttc",
)
_RESIDUE_REL_PATHS = (
    os.path.join("game", "00_nexttrans_loader.rpy"),
    os.path.join("game", "00_nexttrans_loader.rpyc"),
    os.path.join("game", "nexttrans_dict.zlib"),
    os.path.join("js", "plugins", "NextTrans.js"),
    os.path.join("www", "js", "plugins", "NextTrans.js"),
    "nexttrans_tyrano.js",
    "nexttrans_dict.json",
    "nexttrans_missed.json",
)


def _find_residue_files(game_dir: str) -> list[str]:
    if not game_dir or not os.path.isdir(game_dir):
        return []
    found = []
    for rel in _RESIDUE_REL_PATHS:
        fp = os.path.join(game_dir, rel)
        if os.path.isfile(fp):
            found.append(rel.replace("\\", "/"))
    return found


_MOUNTABLE_ENGINES = frozenset({"renpy", "rpgmaker", "rpgmaker_mv", "rpgmaker_mz", "tyrano", "unity"})

_NON_MOUNTABLE_DETAIL = {
    "rpgmaker_rgss": "RPG Maker XP/VX/VX Ace 当前专注离线提取（含 .rgss* 归档），暂不支持运行期自动挂载，可导出词库或配合局内 OCR 使用。",
    "wolf": "Wolf RPG 当前支持未加密散文件离线提取与词库管理，暂不支持运行期自动挂载，可配合局内 OCR 使用。",
    "godot": "Godot 当前支持明文资源离线提取，暂不支持运行期自动挂载，可配合局内 OCR 使用。",
    "kirikiri": "吉里吉里 (Kirikiri/KAG) 当前仅支持识别、启动与存档管理，暂不支持静态提取与运行期挂载，建议使用局内 OCR 伴随窗。",
    "nscripter": "NScripter 当前仅支持识别、启动与存档管理，暂不支持静态提取与运行期挂载，建议使用局内 OCR 伴随窗。",
    "generic": "通用本地游戏暂不支持运行期自动挂载；若本作实际属于特定引擎，可在概览页切换引擎或重新识别，否则可直接使用局内 OCR。",
}


def check_mount_deps(proj) -> dict[str, Any]:
    gdir = str(proj.meta.get("game_dir") or "").strip()
    eng = str(proj.meta.get("engine") or "unknown").lower()
    hook_installed = bool(proj.meta.get("hook_installed", False))
    tr_mode = str(proj.meta.get("translation_mode") or "auto")

    if tr_mode == "official_zh":
        return {
            "key": "mount_deps",
            "title": "挂载依赖与环境",
            "status": "na",
            "summary": "不适用（自带官方中文，无需挂载补丁）",
            "detail": "已识别为官中作品，可直接启动管理游戏、记录时长与备份存档。",
            "repair_action": "",
            "repair_label": "",
        }
    if eng not in _MOUNTABLE_ENGINES:
        return {
            "key": "mount_deps",
            "title": "挂载依赖与环境",
            "status": "na",
            "summary": f"不适用（{eng} 暂不支持运行期挂载）",
            "detail": _NON_MOUNTABLE_DETAIL.get(
                eng, "当前引擎暂不支持运行期自动挂载，可使用局内 OCR 伴随窗。"
            ),
            "repair_action": "",
            "repair_label": "",
        }
    if not gdir or not os.path.isdir(gdir):
        return {
            "key": "mount_deps",
            "title": "挂载依赖与环境",
            "status": "error",
            "summary": "游戏目录不可访问，无法检查挂载依赖",
            "detail": "请先修复游戏目录路径。",
            "repair_action": "open_migrate",
            "repair_label": "重绑目录",
        }

    if eng == "unity":
        bepinex_dir = os.path.join(gdir, "BepInEx")
        xunity_dir = os.path.join(bepinex_dir, "plugins", "XUnity.AutoTranslator")
        if not os.path.isdir(bepinex_dir) or not os.path.isdir(xunity_dir):
            return {
                "key": "mount_deps",
                "title": "挂载依赖与环境",
                "status": "warn",
                "summary": "缺少 Unity 挂载依赖（BepInEx / XUnity.AutoTranslator）",
                "detail": "Unity 游戏需要安装 BepInEx 及 XUnity.AutoTranslator 插件后，挂载的 NextTrans.txt 才能在游戏内生效。",
                "repair_action": "open_workbench",
                "repair_label": "查看挂载指引",
            }
        return {
            "key": "mount_deps",
            "title": "挂载依赖与环境",
            "status": "ok",
            "summary": "Unity BepInEx + XUnity 插件环境已就绪",
            "detail": "检测到 BepInEx/plugins/XUnity.AutoTranslator 目录。",
            "repair_action": "",
            "repair_label": "",
        }

    if eng == "renpy":
        renpy_game = gdir if os.path.basename(gdir).lower() == "game" else os.path.join(gdir, "game")
        if not os.path.isdir(renpy_game):
            return {
                "key": "mount_deps",
                "title": "挂载依赖与环境",
                "status": "error",
                "summary": "未找到 Ren'Py 的 game/ 脚本目录",
                "detail": "请确认目录指向 Ren'Py 游戏根目录。",
                "repair_action": "open_migrate",
                "repair_label": "重绑目录",
            }
        if hook_installed:
            hook_f = os.path.join(renpy_game, "00_nexttrans_loader.rpy")
            dict_f = os.path.join(renpy_game, "nexttrans_dict.zlib")
            if not (os.path.isfile(hook_f) and os.path.isfile(dict_f)):
                return {
                    "key": "mount_deps",
                    "title": "挂载依赖与环境",
                    "status": "error",
                    "summary": "已标记挂载，但 Ren'Py 挂钩或词典文件缺失",
                    "detail": "可能被杀毒软件误删或目录被覆盖，建议一键重新挂载。",
                    "repair_action": "remount",
                    "repair_label": "重新挂载补丁",
                }
    elif eng in ("rpgmaker", "rpgmaker_mv", "rpgmaker_mz"):
        has_plugins_js = (
            os.path.isfile(os.path.join(gdir, "js", "plugins.js"))
            or os.path.isfile(os.path.join(gdir, "www", "js", "plugins.js"))
            or os.path.isfile(os.path.join(gdir, "resources", "app", "js", "plugins.js"))
        )
        if not has_plugins_js:
            has_core_js = (
                os.path.isfile(os.path.join(gdir, "js", "rmmz_core.js"))
                or os.path.isfile(os.path.join(gdir, "js", "rpg_core.js"))
                or os.path.isfile(os.path.join(gdir, "www", "js", "rpg_core.js"))
            )
            if has_core_js:
                return {
                    "key": "mount_deps",
                    "title": "挂载依赖与环境",
                    "status": "warn",
                    "summary": "检测到 RPG Maker 核心脚本，但缺少明文 js/plugins.js（疑似 EVB 封包）",
                    "detail": "Enigma Virtual Box 等单文件封包版无法直接注入 plugins.js，建议使用局内 OCR 或先解包。",
                    "repair_action": "",
                    "repair_label": "",
                }
            return {
                "key": "mount_deps",
                "title": "挂载依赖与环境",
                "status": "error",
                "summary": "缺少 RPG Maker MV/MZ 的 js/plugins.js 入口文件",
                "detail": "请确认目录结构完整（支持 MV 的 www/ 与 MZ 根目录）。",
                "repair_action": "open_migrate",
                "repair_label": "核对目录",
            }
        if hook_installed:
            has_nt_js = (
                os.path.isfile(os.path.join(gdir, "js", "plugins", "NextTrans.js"))
                or os.path.isfile(os.path.join(gdir, "www", "js", "plugins", "NextTrans.js"))
                or os.path.isfile(os.path.join(gdir, "js", "plugins", "NextTransLoader.js"))
                or os.path.isfile(os.path.join(gdir, "www", "js", "plugins", "NextTransLoader.js"))
            )
            if not has_nt_js:
                return {
                    "key": "mount_deps",
                    "title": "挂载依赖与环境",
                    "status": "error",
                    "summary": "已标记挂载，但 NextTrans 插件文件缺失",
                    "detail": "可点击重新挂载补丁以恢复插件。",
                    "repair_action": "remount",
                    "repair_label": "重新挂载补丁",
                }
    elif eng == "tyrano":
        has_index = (
            os.path.isfile(os.path.join(gdir, "index.html"))
            or os.path.isfile(os.path.join(gdir, "resources", "app", "index.html"))
        )
        if not has_index:
            return {
                "key": "mount_deps",
                "title": "挂载依赖与环境",
                "status": "error",
                "summary": "缺少 TyranoScript 的 index.html 入口文件",
                "detail": "请核对游戏目录是否完整（支持根目录或 resources/app/index.html）。",
                "repair_action": "open_migrate",
                "repair_label": "核对目录",
            }

    return {
        "key": "mount_deps",
        "title": "挂载依赖与环境",
        "status": "ok",
        "summary": f"{eng} 挂载环境正常（{'已挂载' if hook_installed else '未挂载'}）",
        "detail": "引擎入口文件与挂载状态一致。",
        "repair_action": "",
        "repair_label": "",
    }


def check_residue(proj) -> dict[str, Any]:
    gdir = str(proj.meta.get("game_dir") or "").strip()
    eng = str(proj.meta.get("engine") or "unknown").lower()
    hook_installed = bool(proj.meta.get("hook_installed", False))
    tr_mode = str(proj.meta.get("translation_mode") or "auto")
    if not gdir or not os.path.isdir(gdir):
        return {
            "key": "residue",
            "title": "挂载残留检查",
            "status": "na",
            "summary": "目录不可访问，跳过残留检查",
            "detail": "",
            "repair_action": "",
            "repair_label": "",
        }
    found = _find_residue_files(gdir)
    if (not hook_installed or tr_mode == "official_zh") and found:
        return {
            "key": "residue",
            "title": "挂载残留检查",
            "status": "warn",
            "summary": f"未启用挂载但检测到 {len(found)} 个 KotoDeck 残留文件",
            "detail": "残留文件：" + ", ".join(found[:6]),
            "repair_action": "clean_residue",
            "repair_label": "一键清理残留",
        }
    if eng not in _MOUNTABLE_ENGINES or tr_mode == "official_zh":
        return {
            "key": "residue",
            "title": "挂载残留检查",
            "status": "na",
            "summary": "不适用（未产生挂载文件）",
            "detail": "当前引擎或模式不注入挂载文件，目录无残留。",
            "repair_action": "",
            "repair_label": "",
        }
    return {
        "key": "residue",
        "title": "挂载残留检查",
        "status": "ok",
        "summary": "未发现异常挂载残留",
        "detail": "游戏目录干净，与当前挂载状态一致。",
        "repair_action": "",
        "repair_label": "",
    }


def check_font(proj, settings: dict | None = None, *, font_candidates=None) -> dict[str, Any]:
    st = settings or {}
    eng = str(proj.meta.get("engine") or "unknown").lower()
    tr_mode = str(proj.meta.get("translation_mode") or "auto")
    gdir = str(proj.meta.get("game_dir") or "").strip()
    auto_font = bool(st.get("auto_font", True))

    if tr_mode == "official_zh" or eng not in _MOUNTABLE_ENGINES:
        return {
            "key": "font",
            "title": "中文字体支持",
            "status": "na",
            "summary": "不适用（当前模式无需挂载注入中文字体）",
            "detail": "官中或不支持运行期挂载的引擎不会向游戏目录注入中文字体配置。",
            "repair_action": "",
            "repair_label": "",
        }

    candidates = _FONT_CANDIDATES if font_candidates is None else font_candidates
    available_sys_fonts = [p for p in candidates if os.path.isfile(p)]
    game_fonts_dir = os.path.join(gdir, "game", "fonts") if gdir else ""
    has_game_font = bool(
        game_fonts_dir and os.path.isdir(game_fonts_dir) and any(
            fn.lower().endswith((".ttf", ".otf", ".ttc")) for fn in os.listdir(game_fonts_dir)
        )
    )

    if eng == "renpy" and not auto_font and not has_game_font:
        return {
            "key": "font",
            "title": "中文字体支持",
            "status": "warn",
            "summary": "Ren'Py 自动中文字体已关闭且游戏目录未检测到内置中文字体",
            "detail": "未启用中文字体可能导致游戏内中文显示为方块（豆腐块）。",
            "repair_action": "enable_auto_font",
            "repair_label": "开启自动中文字体",
        }
    if not available_sys_fonts and not has_game_font:
        return {
            "key": "font",
            "title": "中文字体支持",
            "status": "warn",
            "summary": "未在默认系统路径检测到常见中文字体",
            "detail": "建议安装微软雅黑 / 思源黑体，或在全局设置中确认字体名称。",
            "repair_action": "open_settings",
            "repair_label": "前往字体设置",
        }
    font_name = str(st.get("font_family") or "Microsoft YaHei")
    return {
        "key": "font",
        "title": "中文字体支持",
        "status": "ok",
        "summary": f"中文字体可用（配置：{font_name}）",
        "detail": f"检测到 {len(available_sys_fonts)} 个系统可用中文字体" + ("，且游戏目录含本地字体" if has_game_font else ""),
        "repair_action": "",
        "repair_label": "",
    }
