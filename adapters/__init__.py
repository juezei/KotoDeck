"""引擎插件注册表与自动识别。"""
from adapters.generic.adapter import GenericAdapter
from adapters.renpy.adapter import RenPyAdapter
from adapters.rpgmaker.adapter import RPGMakerAdapter
from adapters.tyrano.adapter import TyranoAdapter
from adapters.unity.adapter import UnityAdapter

ADAPTERS = [
    RenPyAdapter(),
    RPGMakerAdapter(),
    TyranoAdapter(),
    UnityAdapter(),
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
