"""静态中文游戏名提取与自带官方中文 / 内嵌中文语言包探测（只读零写入）。"""
from __future__ import annotations

import json
import os
import re

from core.library.name_parser import parse_release_name

_ZH_DIR_RE = re.compile(
    r"(?:官中|官方中文|简体|繁体|中文版|汉化|漢化|精翻|巴比伦|冷狐|桃子|schinese|tchinese|zh[-_]?(?:cn|hans|hant|tw)|chinese)",
    re.I,
)
_ZH_ASSET_RE = re.compile(
    r"(?:chinese\s*\((?:simplified|traditional)\)|zh[-_](?:hans|hant|cn|tw)|(?:^|[^a-z])(?:schinese|tchinese)(?:$|[^a-z]))",
    re.I,
)
_KANA_RE = re.compile(r"[\u3040-\u30ff]")
_HANZI_RE = re.compile(r"[\u4e00-\u9fff]")
_TITLE_NOISE_TAG_RE = re.compile(
    r"[\[(（【][^\]\)）】]*(?:官中|中文|汉化|漢化|中英|中日|多语|精翻|机翻|步兵|无修|無修|dl|pc|win|steam|ver\.?\s*\d|v\s*\d|rj\d+|vj\d+|bj\d+|巴比伦|冷狐|桃子)[^\]\)）】]*[\])）】]",
    re.I,
)
# 日文汉字中极少高频成串出现、而在中文句子里高频出现的纯中文特征虚词/代词
_ZH_EXCLUSIVE_CHARS = set("的了是在我你他她们这那不吗呢吧着过说看把给让很还就都也要会没被从向跟对")
_SKIP_MEDIA_EXTS = (".bank", ".ogg", ".wav", ".mp3", ".mp4", ".webm", ".acb", ".awb", ".m4a")


def is_real_chinese_title(text: str) -> bool:
    """判断标题是否为真正的中文标题（剔除【中英日韩】/[官中]等标签后仍须包含汉字，且不含日文平假名/片假名）。"""
    s = _TITLE_NOISE_TAG_RE.sub(" ", str(text or "")).strip()
    if not s or _KANA_RE.search(s):
        return False
    return bool(_HANZI_RE.search(s))


def _has_simplified_only_hanzi(text: str) -> bool:
    """检测是否包含日文 Shift-JIS (cp932) 字库无法编码的简体中文专有汉字。"""
    for ch in text:
        if "\u4e00" <= ch <= "\u9fff":
            try:
                ch.encode("cp932")
            except UnicodeEncodeError:
                return True
    return False


def _looks_like_chinese_text(text: str, min_zh_markers: int = 4) -> bool:
    if not text:
        return False
    kana_cnt = len(_KANA_RE.findall(text))
    zh_marker_cnt = sum(1 for ch in text if ch in _ZH_EXCLUSIVE_CHARS)
    if kana_cnt > max(2, zh_marker_cnt // 2):
        return False
    return zh_marker_cnt >= min_zh_markers


def extract_local_chinese_title(game_dir: str, engine: str = "") -> str:
    """从游戏内部配置（System.json / options.rpy）或目录名提取现成的中文游戏标题。"""
    if not game_dir or not os.path.isdir(game_dir):
        return ""
    norm_dir = os.path.abspath(game_dir)
    eng = (engine or "").lower()

    # 1. RPG Maker MV/MZ System.json gameTitle
    if eng.startswith("rpgmaker") or not eng:
        for sys_rel in (
            os.path.join("www", "data", "System.json"),
            os.path.join("data", "System.json"),
            os.path.join("resources", "app", "src", "data", "System.json"),
            os.path.join("resources", "app", "www", "data", "System.json"),
        ):
            sp = os.path.join(norm_dir, sys_rel)
            if os.path.isfile(sp):
                try:
                    with open(sp, "r", encoding="utf-8-sig", errors="ignore") as f:
                        raw_sys = f.read(65536)
                    gt = str((json.loads(raw_sys) or {}).get("gameTitle") or "").strip()
                    gt_clean = str(parse_release_name(gt).get("canonical_name") or gt).strip()
                    if is_real_chinese_title(gt_clean):
                        is_zh_sys = (
                            _has_simplified_only_hanzi(gt_clean)
                            or _looks_like_chinese_text(raw_sys, min_zh_markers=2)
                            or not _KANA_RE.search(raw_sys)
                        )
                        if is_zh_sys:
                            return gt_clean
                except Exception:
                    pass

    # 2. Ren'Py tl/schinese 或 options.rpy 中的 config.name
    if eng == "renpy" or not eng:
        cands = [
            os.path.join(norm_dir, "game", "tl", "schinese", "options.rpy"),
            os.path.join(norm_dir, "game", "tl", "chinese", "options.rpy"),
            os.path.join(norm_dir, "game", "options.rpy"),
        ]
        for op in cands:
            if os.path.isfile(op):
                try:
                    with open(op, "r", encoding="utf-8", errors="ignore") as f:
                        txt = f.read(16384)
                    for m in re.finditer(r'(?:config\.name\s*=\s*(?:_\()?|new\s+)["\']([^"\']{2,60})["\']', txt):
                        val = m.group(1).strip()
                        val_clean = str(parse_release_name(val).get("canonical_name") or val).strip()
                        if is_real_chinese_title(val_clean) and ("tl" in op or _has_simplified_only_hanzi(val_clean) or _looks_like_chinese_text(txt, 2)):
                            return val_clean
                except OSError:
                    pass

    # 3. 当前目录或父目录名本身已是干净的中文译名（无日文假名，且含简体特征或明确中文标识）
    for folder in (os.path.basename(norm_dir), os.path.basename(os.path.dirname(norm_dir))):
        if not folder or folder.lower() in ("games", "mygame", "game", "desktop", "downloads", "ending"):
            continue
        has_zh_tag = bool(_ZH_DIR_RE.search(folder))
        cleaned = _TITLE_NOISE_TAG_RE.sub(" ", folder)
        parsed = parse_release_name(cleaned).get("canonical_name") or cleaned
        parsed = re.sub(r"\s+", " ", parsed).strip(" -_/")
        if is_real_chinese_title(parsed) and (has_zh_tag or _has_simplified_only_hanzi(parsed) or _looks_like_chinese_text(parsed, 1)):
            return parsed

    return ""


def detect_bundled_chinese(game_dir: str, engine: str = "") -> dict:
    """静态检测游戏目录是否自带官方中文或已内嵌中文语言包（只读零写入）。"""
    if not game_dir or not os.path.isdir(game_dir):
        return {"has_chinese": False, "reason": ""}
    norm_dir = os.path.abspath(game_dir)
    eng = (engine or "").lower()

    # 1. 检查当前目录及向上 1 层父目录名中的明确中文版标识
    cur_name = os.path.basename(norm_dir)
    parent_name = os.path.basename(os.path.dirname(norm_dir))
    for folder_name in (cur_name, parent_name):
        m = _ZH_DIR_RE.search(folder_name or "")
        if m:
            return {"has_chinese": True, "reason": f"目录名称含中文标识（{m.group(0)}）"}

    # 2. 检查常见 Steam 模拟器语言配置
    for ini_rel in (
        "steam_emu.ini",
        os.path.join("steam_settings", "force_language.txt"),
        os.path.join("Engine", "Binaries", "ThirdParty", "Steamworks", "Steamv153", "Win64", "steam_emu.ini"),
    ):
        p = os.path.join(norm_dir, ini_rel)
        if os.path.isfile(p):
            try:
                with open(p, "r", encoding="utf-8", errors="ignore") as f:
                    txt = f.read(4096)
                if re.search(r"(?:Language\s*=\s*|(?:^|\s))(?:schinese|tchinese|chinese)\b", txt, re.I):
                    return {"has_chinese": True, "reason": "游戏启动配置默认启用中文（schinese）"}
            except OSError:
                pass

    # 3. 按引擎深度探测内部语言包与代码
    if eng == "unity" or not eng:
        try:
            for fn in os.listdir(norm_dir):
                if fn.lower().endswith("_data") and os.path.isdir(os.path.join(norm_dir, fn)):
                    sa = os.path.join(norm_dir, fn, "StreamingAssets")
                    if os.path.isdir(sa):
                        checked = 0
                        for _root, dirs, files in os.walk(sa):
                            for entry in (*dirs, *files):
                                checked += 1
                                if str(entry).lower().endswith(_SKIP_MEDIA_EXTS):
                                    continue
                                if _ZH_ASSET_RE.search(entry):
                                    return {"has_chinese": True, "reason": f"内置官方中文语言包（{entry}）"}
                                if checked > 600:
                                    break
                            if checked > 600:
                                break
        except OSError:
            pass
        # 非 KotoDeck 生成的现成 BepInEx/AutoTranslator 中文翻译库属于第三方补丁，保留完整工作台
        for tr_root in (
            os.path.join(norm_dir, "BepInEx", "Translation"),
            os.path.join(norm_dir, "AutoTranslator", "Translation"),
        ):
            if os.path.isdir(tr_root):
                for lang_dir in ("zh", "zh-CN", "zh-Hans", "chs"):
                    tp = os.path.join(tr_root, lang_dir, "Text")
                    if os.path.isdir(tp):
                        try:
                            other_txts = [
                                x for x in os.listdir(tp)
                                if x.lower().endswith(".txt") and x.lower() != "nexttrans.txt"
                                and os.path.getsize(os.path.join(tp, x)) > 256
                            ]
                            if other_txts:
                                return {
                                    "has_chinese": False,
                                    "third_party_patch": True,
                                    "kind": "third_party",
                                    "reason": f"检测到第三方机翻/汉化词库（{other_txts[0]}），保留完整工作台",
                                }
                        except OSError:
                            pass

    if eng == "renpy":
        tl_root = os.path.join(norm_dir, "game", "tl")
        if os.path.isdir(tl_root):
            for sub in ("chinese", "schinese", "tchinese", "zh", "chs"):
                sp = os.path.join(tl_root, sub)
                if os.path.isdir(sp):
                    for _root, _, files in os.walk(sp):
                        real_tl = [
                            f for f in files
                            if f.lower().endswith((".rpy", ".rpyc")) and not f.lower().startswith("00_nexttrans")
                        ]
                        if real_tl:
                            return {"has_chinese": True, "reason": f"内置 Ren'Py 中文语言目录（tl/{sub}）"}
        gdir = os.path.join(norm_dir, "game")
        if os.path.isdir(gdir):
            try:
                for fn in sorted(os.listdir(gdir)):
                    if fn.lower().endswith(".rpy") and not fn.lower().startswith("00_nexttrans"):
                        with open(os.path.join(gdir, fn), "r", encoding="utf-8", errors="ignore") as f:
                            sample = f.read(8192)
                        if _looks_like_chinese_text(sample, min_zh_markers=10):
                            return {"has_chinese": True, "reason": f"脚本正文已为中文（{fn}）"}
                        break
            except OSError:
                pass

    if eng.startswith("rpgmaker"):
        for sys_rel in (os.path.join("www", "data", "System.json"), os.path.join("data", "System.json")):
            sp = os.path.join(norm_dir, sys_rel)
            if os.path.isfile(sp):
                try:
                    with open(sp, "r", encoding="utf-8-sig", errors="ignore") as f:
                        data = json.load(f)
                    blob = json.dumps(
                        {"t": data.get("gameTitle", ""), "m": (data.get("terms") or {}).get("messages", {})},
                        ensure_ascii=False,
                    )
                    if _looks_like_chinese_text(blob, min_zh_markers=4):
                        return {"has_chinese": True, "reason": "System.json 界面与系统消息已为中文"}
                except Exception:
                    pass

    if eng == "tyrano":
        sc_dir = os.path.join(norm_dir, "data", "scenario")
        if os.path.isdir(sc_dir):
            try:
                for fn in ("first.ks", "scene1.ks", *sorted(os.listdir(sc_dir))[:3]):
                    fp = os.path.join(sc_dir, fn)
                    if os.path.isfile(fp) and fn.lower().endswith(".ks"):
                        with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                            sample = f.read(8192)
                        if _looks_like_chinese_text(sample, min_zh_markers=10):
                            return {"has_chinese": True, "reason": f"剧本文件已为中文（{fn}）"}
            except OSError:
                pass

    return {"has_chinese": False, "reason": ""}
