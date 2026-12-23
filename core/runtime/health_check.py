"""C4 游戏健康检查、安全修复动作与脱敏诊断导出。"""
from __future__ import annotations

import os
import time
from typing import Any

from adapters import detect_adapter
from core.library.path_normalizer import normalize_game_root_dir
from core.library.saves import detect_save_dirs, get_vault_dir, list_backups
from core.runtime.health_repair import export_project_diagnostic_report, repair_project_health

_SKIP_EXE_TOKENS = ("unins", "crash", "python", "unitycrash", "dxsetup", "vcredist", "nwjc")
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


def _find_exe_in_dir(game_dir: str) -> str:
    if not game_dir or not os.path.isdir(game_dir):
        return ""
    root = os.path.abspath(game_dir)
    if os.path.basename(root).lower() == "game":
        root = os.path.dirname(root)
    if not os.path.isdir(root):
        return ""
    for fn in sorted(os.listdir(root)):
        low = fn.lower()
        if low.endswith(".exe") and not any(tok in low for tok in _SKIP_EXE_TOKENS):
            return os.path.join(root, fn)
    return ""


def _check_executable(proj) -> dict[str, Any]:
    gdir = str(proj.meta.get("game_dir") or "").strip()
    eng = str(proj.meta.get("engine") or "").strip().lower()
    exe = str(proj.meta.get("exe_path") or "").strip()
    if not gdir or not os.path.isdir(gdir):
        return {
            "key": "executable",
            "title": "主程序与游戏目录",
            "status": "error",
            "summary": "游戏目录不存在或已移动",
            "detail": f"当前记录目录不可访问：{gdir or '未设置'}",
            "repair_action": "open_migrate",
            "repair_label": "前往目录迁移",
        }
    norm_root = normalize_game_root_dir(gdir, eng)
    if norm_root != os.path.abspath(gdir):
        return {
            "key": "executable",
            "title": "主程序与游戏目录",
            "status": "warn",
            "summary": f"游戏目录指向内部子目录（{os.path.basename(os.path.abspath(gdir))}），建议归位至根目录",
            "detail": f"归位后将指向：{os.path.basename(norm_root)}，可避免启动路径、版本识别与挂载残留检测错位。",
            "repair_action": "normalize_game_dir",
            "repair_label": "归位至游戏根目录",
        }
    if exe and os.path.isfile(exe):
        return {
            "key": "executable",
            "title": "主程序与游戏目录",
            "status": "ok",
            "summary": f"主程序正常（{os.path.basename(exe)}）",
            "detail": f"目录存在且可执行文件可访问：{os.path.basename(exe)}",
            "repair_action": "",
            "repair_label": "",
        }
    detected = _find_exe_in_dir(gdir)
    if detected:
        return {
            "key": "executable",
            "title": "主程序与游戏目录",
            "status": "warn",
            "summary": "记录的主程序路径失效，但在目录内发现候选 .exe",
            "detail": f"可自动更新为：{os.path.basename(detected)}",
            "repair_action": "redetect_exe",
            "repair_label": "重新探测主程序",
        }
    return {
        "key": "executable",
        "title": "主程序与游戏目录",
        "status": "error",
        "summary": "目录内未找到可启动的 .exe 主程序",
        "detail": "请检查游戏是否解压完整，或通过目录迁移重新绑定正确目录。",
        "repair_action": "open_migrate",
        "repair_label": "重绑游戏目录",
    }


def _check_versions(proj) -> dict[str, Any]:
    insts = proj.get_installations()
    if not insts:
        return {
            "key": "versions",
            "title": "版本与多安装记录",
            "status": "warn",
            "summary": "尚未登记版本目录记录",
            "detail": "建议前往游戏信息重新确认版本安装目录。",
            "repair_action": "open_info",
            "repair_label": "打开版本管理",
        }
    active_id = str(proj.meta.get("active_installation_id") or "")
    missing_insts = [x for x in insts if not os.path.isdir(str(x.get("game_dir") or ""))]
    valid_insts = [x for x in insts if os.path.isdir(str(x.get("game_dir") or ""))]
    active_inst = next((x for x in insts if x.get("id") == active_id), insts[0])
    active_dir = str(active_inst.get("game_dir") or "")

    if not os.path.isdir(active_dir) and valid_insts:
        return {
            "key": "versions",
            "title": "版本与多安装记录",
            "status": "error",
            "summary": f"当前激活版本目录失效，存在 {len(valid_insts)} 个可用旧/备选版本",
            "detail": "可一键切换激活至可用的本地版本目录。",
            "repair_action": "sync_versions",
            "repair_label": "切换至有效版本",
        }
    if missing_insts:
        return {
            "key": "versions",
            "title": "版本与多安装记录",
            "status": "warn",
            "summary": f"共 {len(insts)} 个版本，其中 {len(missing_insts)} 个旧版本目录已丢失",
            "detail": "建议清理已失效的旧版本关联或迁移目录。",
            "repair_action": "open_info",
            "repair_label": "管理版本目录",
        }
    # 检查当前目录检测引擎是否与项目登记引擎冲突
    eng_recorded = str(proj.meta.get("engine") or "unknown").lower()
    if os.path.isdir(active_dir) and eng_recorded != "generic":
        det_ad = detect_adapter(active_dir)
        if det_ad and det_ad.name != eng_recorded and not (
            det_ad.name.startswith("rpgmaker") and eng_recorded.startswith("rpgmaker")
        ):
            return {
                "key": "versions",
                "title": "版本与多安装记录",
                "status": "warn",
                "summary": f"目录检测引擎（{det_ad.name}）与记录引擎（{eng_recorded}）不一致",
                "detail": "若游戏跨引擎重制或目录被替换，请核对版本信息。",
                "repair_action": "open_info",
                "repair_label": "核对版本信息",
            }
    return {
        "key": "versions",
        "title": "版本与多安装记录",
        "status": "ok",
        "summary": f"版本记录正常（共 {len(insts)} 个本地版本）",
        "detail": f"当前激活：{active_inst.get('label') or os.path.basename(active_dir)}",
        "repair_action": "",
        "repair_label": "",
    }


def _check_mount_deps(proj) -> dict[str, Any]:
    gdir = str(proj.meta.get("game_dir") or "").strip()
    eng = str(proj.meta.get("engine") or "unknown").lower()
    hook_installed = bool(proj.meta.get("hook_installed", False))
    tr_mode = str(proj.meta.get("translation_mode") or "auto")

    if eng == "generic" or tr_mode == "official_zh":
        return {
            "key": "mount_deps",
            "title": "挂载依赖与环境",
            "status": "ok",
            "summary": "官中或通用模式，无需挂载汉化插件",
            "detail": "可直接启动管理游戏、记录时长、备份存档与使用局内 OCR。",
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
    elif eng.startswith("rpgmaker"):
        has_plugins_js = (
            os.path.isfile(os.path.join(gdir, "js", "plugins.js"))
            or os.path.isfile(os.path.join(gdir, "www", "js", "plugins.js"))
        )
        if not has_plugins_js:
            return {
                "key": "mount_deps",
                "title": "挂载依赖与环境",
                "status": "error",
                "summary": "缺少 RPG Maker 的 js/plugins.js 入口文件",
                "detail": "请确认目录结构完整（支持 MV 的 www/ 与 MZ 根目录）。",
                "repair_action": "open_migrate",
                "repair_label": "核对目录",
            }
        if hook_installed:
            has_nt_js = (
                os.path.isfile(os.path.join(gdir, "js", "plugins", "NextTrans.js"))
                or os.path.isfile(os.path.join(gdir, "www", "js", "plugins", "NextTrans.js"))
            )
            if not has_nt_js:
                return {
                    "key": "mount_deps",
                    "title": "挂载依赖与环境",
                    "status": "error",
                    "summary": "已标记挂载，但 NextTrans.js 插件缺失",
                    "detail": "可点击重新挂载补丁以恢复插件。",
                    "repair_action": "remount",
                    "repair_label": "重新挂载补丁",
                }
    elif eng == "tyrano":
        if not os.path.isfile(os.path.join(gdir, "index.html")):
            return {
                "key": "mount_deps",
                "title": "挂载依赖与环境",
                "status": "error",
                "summary": "缺少 TyranoScript 的 index.html 入口文件",
                "detail": "请核对游戏目录是否完整。",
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


def _find_residue_files(game_dir: str) -> list[str]:
    if not game_dir or not os.path.isdir(game_dir):
        return []
    found = []
    for rel in _RESIDUE_REL_PATHS:
        fp = os.path.join(game_dir, rel)
        if os.path.isfile(fp):
            found.append(rel.replace("\\", "/"))
    return found


def _check_residue(proj) -> dict[str, Any]:
    gdir = str(proj.meta.get("game_dir") or "").strip()
    hook_installed = bool(proj.meta.get("hook_installed", False))
    tr_mode = str(proj.meta.get("translation_mode") or "auto")
    if not gdir or not os.path.isdir(gdir):
        return {
            "key": "residue",
            "title": "挂载残留检查",
            "status": "ok",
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
    return {
        "key": "residue",
        "title": "挂载残留检查",
        "status": "ok",
        "summary": "未发现异常挂载残留",
        "detail": "游戏目录干净，与当前挂载状态一致。",
        "repair_action": "",
        "repair_label": "",
    }


def _check_font(proj, settings: dict | None = None) -> dict[str, Any]:
    st = settings or {}
    eng = str(proj.meta.get("engine") or "unknown").lower()
    gdir = str(proj.meta.get("game_dir") or "").strip()
    auto_font = bool(st.get("auto_font", True))

    available_sys_fonts = [p for p in _FONT_CANDIDATES if os.path.isfile(p)]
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


def _check_backup(proj, vault_dir: str = "") -> dict[str, Any]:
    vdir = get_vault_dir(vault_dir)
    det = detect_save_dirs(proj)
    primary_save = str(det.get("primary") or "")
    snaps = list_backups(vdir, project_id=proj.id)

    if not primary_save or not os.path.isdir(primary_save):
        if snaps:
            return {
                "key": "backup",
                "title": "存档与备份状态",
                "status": "ok",
                "summary": f"已有 {len(snaps)} 份本地存档快照（当前未检测到游戏存档目录）",
                "detail": "游戏首次运行保存后将自动生成存档目录。",
                "repair_action": "",
                "repair_label": "",
            }
        return {
            "key": "backup",
            "title": "存档与备份状态",
            "status": "warn",
            "summary": "未检测到存档目录，尚无本地备份",
            "detail": "可在存档管理中手动指定该游戏的存档目录。",
            "repair_action": "open_saves",
            "repair_label": "前往存档管理",
        }

    if not snaps:
        return {
            "key": "backup",
            "title": "存档与备份状态",
            "status": "warn",
            "summary": "已检测到存档目录，但尚无任何本地备份快照",
            "detail": "建议立即创建一份基准存档快照以防损坏或误覆盖。",
            "repair_action": "backup_now",
            "repair_label": "立即备份存档",
        }

    latest_ts = int(snaps[0].get("created_at") or 0)
    age_days = (time.time() - latest_ts) / 86400.0 if latest_ts > 0 else 999.0
    if age_days > 7:
        return {
            "key": "backup",
            "title": "存档与备份状态",
            "status": "warn",
            "summary": f"共 {len(snaps)} 份备份，最近一次已超过 {int(age_days)} 天",
            "detail": "建议立即备份最新游玩进度。",
            "repair_action": "backup_now",
            "repair_label": "立即备份存档",
        }
    return {
        "key": "backup",
        "title": "存档与备份状态",
        "status": "ok",
        "summary": f"备份正常（共 {len(snaps)} 份本地快照）",
        "detail": f"最近快照：{snaps[0].get('note') or snaps[0].get('id')}",
        "repair_action": "",
        "repair_label": "",
    }


def run_project_health_check(proj, *, settings: dict | None = None, vault_dir: str = "") -> dict[str, Any]:
    """只读执行 6 项游戏健康检查并返回总体状态与修复入口。"""
    st = settings or {}
    vdir = vault_dir or str(st.get("save_backup_dir") or "")
    checks = [
        _check_executable(proj),
        _check_versions(proj),
        _check_mount_deps(proj),
        _check_residue(proj),
        _check_font(proj, settings=st),
        _check_backup(proj, vault_dir=vdir),
    ]
    counts = {"ok": 0, "warn": 0, "error": 0}
    for c in checks:
        counts[c["status"]] = counts.get(c["status"], 0) + 1
    overall = "error" if counts["error"] > 0 else ("warn" if counts["warn"] > 0 else "ok")
    score = max(0, 100 - counts["error"] * 25 - counts["warn"] * 10)
    return {
        "project_id": proj.id,
        "project_name": proj.meta.get("title_zh") or proj.meta.get("name") or proj.id,
        "engine": proj.meta.get("engine", "unknown"),
        "checked_at": int(time.time()),
        "overall": overall,
        "score": score,
        "counts": counts,
        "checks": checks,
    }


__all__ = [
    "run_project_health_check",
    "repair_project_health",
    "export_project_diagnostic_report",
]
