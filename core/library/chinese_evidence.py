"""Bounded installation hints. Do not open archives or build translation dictionaries here."""
import csv
import os
import re
from collections import deque
from itertools import islice
from pathlib import Path

_MAX_ENTRIES = 768
_MAX_SAMPLES = 24
_MAX_HINTS = 8
_SKIP = {"saves", "save", "cache", "logs", "node_modules", "renpy", "mono", "monobleedingedge",
         "movies", "music", "audio", "images", "textures", "fonts", "shaders"}
_PRIORITY = {"streamingassets", "aa", "settings", "tl", "translation", "bepinex", "autotranslator",
             "localization", "localizedata", "locales", "lang", "www", "game", "content", "paks", "resources"}
_ZH = (r"(?:zh(?:[-_]?(?:hans|hant|cn|tw|hk))?|cn|tw|chs|cht|[st]?chinese|"
       r"(?:simplified|traditional)[ _-]?chinese|简体中文|簡體中文|繁体中文|繁體中文|中文|简中|繁中)")
_LANGUAGE = re.compile(_ZH, re.I)
_ASSET = re.compile(r"(?<![a-z0-9])" + _ZH + r"(?![a-z0-9])", re.I)
_JSON_KEY = re.compile(r'"(' + _ZH + r')"\s*:', re.I)
_SETTING = re.compile(r'''(?im)(?:^\s*|[,{]\s*)["']?(?:GameLanguage|Language|Culture|locale)["']?\s*[:=]\s*["']?('''
                      + _ZH + r''')(?=["',}\s]|$)''')
_README = re.compile(r"簡体字モード|繁体字モード|简体中文|繁體中文|(?:simplified|traditional) chinese", re.I)
_isjunction = getattr(os.path, "isjunction", lambda _: False)


def _files(root):
    folders = deque([root])
    remaining = _MAX_ENTRIES
    while folders and remaining:
        folder = folders.popleft()
        try:
            with os.scandir(folder) as children:
                entries = sorted(islice(children, min(remaining, 256)), key=lambda item: item.name.lower())
        except OSError:
            continue
        remaining -= len(entries)
        for entry in entries:
            low = entry.name.lower()
            if low.startswith((".", "00_nexttrans")) or low in _SKIP:
                continue
            path = folder / entry.name
            try:
                if entry.is_symlink() or _isjunction(path):
                    continue
                if entry.is_dir(follow_symlinks=False):
                    if len(path.relative_to(root).parts) >= 6:
                        continue
                    if low == "saved":
                        config = path / "UserConfig.json"
                        if config.is_file() and not config.is_symlink():
                            yield config
                    elif low in _PRIORITY or low.endswith("_data") or _LANGUAGE.fullmatch(low):
                        folders.appendleft(path)
                    else:
                        folders.append(path)
                elif entry.is_file(follow_symlinks=False):
                    yield path
            except OSError:
                continue


def _sample(path, size):
    try:
        with path.open("rb") as stream:
            raw = stream.read(size)
    except OSError:
        return ""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="ignore")
    try:
        return raw.decode("utf-8-sig")
    except UnicodeError:
        return raw.decode("cp932" if path.name.lower().startswith("readme") else "utf-8", errors="ignore")


def _content_hint(path, low, engine):
    name = path.name.lower()
    if name.startswith("readme"):
        match = _README.search(_sample(path, 8192))
        return f"说明文件提及 {match[0]}" if match else ""
    if name.startswith("catalog"):
        sample = _sample(path, 128 * 1024)
        match = _ASSET.search(sample)
        return f"语言资产索引含 {match[0]}" if match else ""
    sample = _sample(path, 8192)
    if name in ("language.txt", "force_language.txt") and _LANGUAGE.fullmatch(sample.strip()):
        return f"语言设置 {sample.strip()}"
    if path.suffix.lower() in (".csv", ".tsv"):
        try:
            line = sample.partition("\n")[0].partition("\r")[0]
            header = next(csv.reader([line], delimiter="\t" if low.endswith(".tsv") else ","), [])
        except csv.Error:
            return ""
        for cell in header:
            if _LANGUAGE.fullmatch(cell.strip()) or _README.search(cell):
                return f"中文语言列 {cell.strip()[:48]}"
        return ""
    if match := _SETTING.search(sample):
        return f"语言设置 {match[1]}"
    if match := _JSON_KEY.search(sample):
        return f"语言字段 {match[1]}"
    if engine in ("renpy", "tyrano", "rpgmaker"):
        from .chinese_detector import _looks_like_chinese_text
        if _looks_like_chinese_text(sample, 6):
            return "文本抽样含中文线索"
    return ""


def collect_evidence(directory, engine):
    root = Path(directory)
    hints = {}
    samples = 0
    for path in _files(root):
        rel = path.relative_to(root).as_posix()
        low = rel.lower()
        name = path.name.lower()
        suffix = path.suffix.lower()
        hint = ""
        if low == "resources/app.asar" or suffix in (".xp3", ".pck", ".rpa", ".rgss3a", ".rgssad", ".rgss2a"):
            hint = "封包待对照"
        elif "/content/paks/" in "/" + low and suffix in (".utoc", ".ucas", ".pak"):
            hint = "Unreal 封包待对照"
        elif name == "resources.assets":
            hint = "Unity 资源待对照"
        elif suffix == ".txt" and "/translation/" in low and name != "nexttrans.txt" and _ASSET.search(low):
            hint = "中文目录下的 XUnity 词典"
        elif suffix in (".json", ".csv", ".tsv", ".bundle", ".asset", ".rpy", ".rpyc", ".translation", ".po",
                         ".locres", ".uasset", ".ks") and _ASSET.search(low):
            hint = "语言资源路径含中文标识"
        elif samples < _MAX_SAMPLES and (
            name in ("language.txt", "force_language.txt", "userconfig.json", "steam_emu.ini", "system.json")
            or suffix in (".csv", ".tsv", ".rpy", ".ks")
            or (suffix == ".json" and "streamingassets/" in low)
            or (name.startswith("readme") and suffix == ".txt")
        ):
            samples += 1
            hint = _content_hint(path, low, engine)
        if hint:
            hints.setdefault(hint, f"{hint}（{rel}）")
        if len(hints) >= _MAX_HINTS:
            break
    return list(hints.values())
