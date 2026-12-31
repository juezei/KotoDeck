"""引擎插件注册表与自动识别。"""
from adapters.base import CHINESE_LANGUAGE_KEYS as CHINESE_LANGUAGE_KEYS
from adapters.generic.adapter import GenericAdapter
from adapters.godot.adapter import GodotAdapter
from adapters.kirikiri.adapter import KirikiriAdapter
from adapters.nscripter.adapter import NScripterAdapter
from adapters.renpy.adapter import RenPyAdapter, resolve_renpy_game_dir as resolve_renpy_game_dir
from adapters.renpy.builtin_ui import RENPY_BUILTIN_ZH as RENPY_BUILTIN_ZH
from adapters.renpy.menu_layers import renpy_menu_composites as renpy_menu_composites
from adapters.renpy.rpyc_reader import IMG_EXTS as IMG_EXTS, list_rpa_images as list_rpa_images, read_rpa_member as read_rpa_member
from adapters.rpgmaker.adapter import RPGMakerAdapter, resolve_rm_dirs as resolve_rm_dirs
from adapters.rpgmaker_rgss.adapter import RPGMakerRGSSAdapter
from adapters.tyrano.adapter import TyranoAdapter, resolve_tyrano_root as resolve_tyrano_root
from adapters.unity.adapter import UnityAdapter, _resolve_xunity_layout as resolve_xunity_layout  # noqa: F401
from adapters.wolf.adapter import WolfAdapter
from adapters.wolf.report import directory_language as wolf_directory_language  # noqa: F401

ADAPTERS = [
    RenPyAdapter(),
    RPGMakerAdapter(),
    TyranoAdapter(),
    UnityAdapter(),
    GodotAdapter(),
    RPGMakerRGSSAdapter(),
    WolfAdapter(),
    KirikiriAdapter(),
    NScripterAdapter(),
    GenericAdapter(),
]
BY_NAME = {a.name: a for a in ADAPTERS}

def detect_adapter(game_dir: str):
    for a in ADAPTERS:
        if a.detect(game_dir):
            return a
    return None


def get_adapter(name: str):
    if name not in BY_NAME:
        raise ValueError(f"未知引擎插件：{name}（可用：{list(BY_NAME)}）")
    return BY_NAME[name]

from .titles import installation_titles as installation_titles
