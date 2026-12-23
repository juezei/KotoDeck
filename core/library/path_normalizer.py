"""游戏根目录路径规范化器：防止误选 \\game、\\www 或 \\resources\\app 子目录导致纳管与启动路径错位。"""
from __future__ import annotations

import os
import re

from core.library.chinese_detector import is_container_or_noise_dir_name
from core.library.import_hygiene import BUCKET_DIR_NAMES, find_best_game_exe


def _is_valid_game_parent(parent: str) -> bool:
    if not parent or not os.path.isdir(parent):
        return False
    base = os.path.basename(parent.rstrip("\\/"))
    low = base.lower()
    if not base or re.fullmatch(r"[a-z]:", low):
        return False
    if low in BUCKET_DIR_NAMES or is_container_or_noise_dir_name(base):
        return False
    return True


def _has_direct_game_exe(directory: str, engine: str = "") -> bool:
    exe = find_best_game_exe(directory, engine)
    if not exe:
        return False
    return os.path.normcase(os.path.dirname(os.path.abspath(exe))) == os.path.normcase(os.path.abspath(directory))


def normalize_game_root_dir(game_dir: str, engine: str = "") -> str:
    """将误选的引擎内部结构子目录（如 Ren'Py 的 \\game、MV 的 \\www、Electron 的 \\resources\\app）回溯至真正游戏根目录。"""
    if not game_dir:
        return game_dir
    cur = os.path.abspath(game_dir).rstrip("\\/")
    if not os.path.isdir(cur):
        return cur
    eng = (engine or "").strip().lower()
    base = os.path.basename(cur).lower()
    parent = os.path.dirname(cur)

    # 1. Ren'Py: ...\MyGame\game -> ...\MyGame（要求父目录存在 renpy/ 目录或直属主程序 .exe）
    if base == "game" and eng in ("", "renpy"):
        if _is_valid_game_parent(parent):
            has_renpy_rt = os.path.isdir(os.path.join(parent, "renpy"))
            has_parent_exe = _has_direct_game_exe(parent, "renpy")
            if has_renpy_rt or has_parent_exe:
                return parent

    # 2. RPG Maker MV: ...\MyGame\www -> ...\MyGame（要求父目录存在主程序 .exe 或 package.json）
    if base == "www" and eng in ("", "rpgmaker"):
        if _is_valid_game_parent(parent):
            has_pkg = os.path.isfile(os.path.join(parent, "package.json"))
            has_parent_exe = _has_direct_game_exe(parent, "rpgmaker")
            if has_pkg or has_parent_exe:
                # 若父目录是 resources/app，继续向上回溯至 Electron 根目录
                if os.path.basename(parent).lower() == "app":
                    return normalize_game_root_dir(parent, eng)
                return parent

    # 3. Electron 封装: ...\MyGame\resources\app（或 resources\app\src）-> ...\MyGame
    parts = [p for p in re.split(r"[\\/]+", cur) if p]
    low_parts = [p.lower() for p in parts]
    if len(low_parts) >= 3 and low_parts[-2:] == ["resources", "app"]:
        outer = os.path.dirname(os.path.dirname(cur))
        if _is_valid_game_parent(outer) and _has_direct_game_exe(outer, eng):
            return outer
    if len(low_parts) >= 4 and low_parts[-3:-1] == ["resources", "app"] and low_parts[-1] in ("www", "src"):
        outer = os.path.dirname(os.path.dirname(os.path.dirname(cur)))
        if _is_valid_game_parent(outer) and _has_direct_game_exe(outer, eng):
            return outer

    return cur
