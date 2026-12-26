"""C4 游戏健康检查、安全修复动作与脱敏诊断导出。"""
from __future__ import annotations

import os
import time
from typing import Any

from adapters import detect_adapter
from core.library.path_normalizer import normalize_game_root_dir
from core.library.saves import detect_save_dirs, get_vault_dir, list_backups
from core.runtime.health_env_checks import (
    _FONT_CANDIDATES as _FONT_CANDIDATES,
    _RESIDUE_REL_PATHS as _RESIDUE_REL_PATHS,
    _find_residue_files as _find_residue_files,
    check_font as _check_font,
    check_mount_deps as _check_mount_deps,
    check_residue as _check_residue,
)

_SKIP_EXE_TOKENS = ("unins", "crash", "python", "unitycrash", "dxsetup", "vcredist", "nwjc")


def repair_project_health(*args, **kwargs):
    """Keep the historical import path while avoiding a module cycle."""
    from core.runtime.health_repair import repair_project_health as repair

    return repair(*args, **kwargs)


def export_project_diagnostic_report(*args, **kwargs):
    """Keep the historical import path while avoiding a module cycle."""
    from core.runtime.health_repair import export_project_diagnostic_report as export_report

    return export_report(*args, **kwargs)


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


def _check_backup(proj, vault_dir: str = "") -> dict[str, Any]:
    vdir = get_vault_dir(vault_dir)
    det = detect_save_dirs(proj)
    primary_save = str(det.get("primary") or "")
    snaps = list_backups(vdir, project_id=proj.id)

    save_info = next((item for item in det["candidates"] if item["path"] == primary_save), None)
    if not save_info or not save_info["file_count"]:
        if snaps:
            return {
                "key": "backup",
                "title": "存档与备份状态",
                "status": "ok",
                "summary": f"已有 {len(snaps)} 份本地存档快照（当前未检测到存档文件）",
                "detail": "游戏首次运行保存后将自动生成存档目录。",
                "repair_action": "",
                "repair_label": "",
            }
        meta = proj.meta
        expected = bool(meta.get("save_dir") or meta.get("launch_count") or meta.get("play_seconds"))
        return {
            "key": "backup",
            "title": "存档与备份状态",
            "status": "warn" if expected else "na",
            "summary": "未找到存档文件，请核对存档位置" if expected else "未检测到存档文件，暂不计入健康分",
            "detail": "如已在游戏内保存，请在存档管理中手动指定存档目录。",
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
    """只读执行 6 项游戏健康检查并返回总体状态与修复入口（不适用项标记 na，不扣分也不伪装正常）。"""
    st = settings or {}
    vdir = vault_dir or str(st.get("save_backup_dir") or "")
    checks = [
        _check_executable(proj),
        _check_versions(proj),
        _check_mount_deps(proj),
        _check_residue(proj),
        _check_font(proj, settings=st, font_candidates=_FONT_CANDIDATES),
        _check_backup(proj, vault_dir=vdir),
    ]
    counts = {"ok": 0, "warn": 0, "error": 0, "na": 0}
    for c in checks:
        counts[c["status"]] = counts.get(c["status"], 0) + 1
    overall = "error" if counts["error"] > 0 else ("warn" if counts["warn"] > 0 else "ok")
    applicable = counts["ok"] + counts["warn"] + counts["error"]
    score = round((100 * counts["ok"] + 50 * counts["warn"]) / applicable) if applicable else 0
    return {
        "project_id": proj.id,
        "project_name": proj.meta.get("title_zh") or proj.meta.get("name") or proj.id,
        "engine": proj.meta.get("engine", "unknown"),
        "checked_at": int(time.time()),
        "overall": overall,
        "score": score,
        "applicable": applicable,
        "counts": counts,
        "checks": checks,
    }
