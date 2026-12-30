"""静态中文游戏名提取与安装中文语言探测（只读零写入）。"""
from __future__ import annotations

import json
import os
import re

from core.library.name_parser import normalize_title_key, parse_release_name, strip_channel_promo

_STRUCTURAL_SUBDIRS = {
    "data", "www", "game", "app", "src", "files", "bin", "win64", "win32",
    "pc", "resources", "internal", "内层", "內層", "外层", "外層", "本体",
}
_CONTAINER_DIR_EXACT = {
    "games", "game", "mygame", "mygames", "galgame", "galgames", "vn", "vns",
    "visualnovels", "ending", "playing", "backlog", "completed", "engingupdate",
    "telegram desktop", "downloads", "download", "desktop", "documents",
    "program files", "program files (x86)", "users", "temp", "tmp",
    "test", "tests", "testing", "sample", "samples", "demo", "demos",
    "kotodeck", "koto deck", "nexttrans", "backup", "backups", "archive",
    "archives", "collection", "collections", "library", "steamapps", "common",
    "dlsite", "itch", "rpg", "slg", "adv", "new folder", "新建文件夹", "新文件夹",
} | _STRUCTURAL_SUBDIRS
_CONTAINER_DIR_RE = re.compile(
    r"(?:koto\s*deck|next\s*trans|^测试$|测试(?:目录|文件夹|合集|样本|样例|用例|游戏|库|包)|样本|样例|用例|深测|实测|回归|"
    r"游戏库|游戏目录|游戏合集|合集|文件夹|下载目录|备份目录|压缩包|安装包|"
    r"待整理|已通关|待测|试玩目录|^我的游戏|^本地游戏)",
    re.I,
)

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


def is_confirmed_local_chinese_title(text: str) -> bool:
    """判断无外部来源背书的本地标题是否为确凿中文（排除纯汉字日文如「時姦勇者」「清掃員伝説」）。"""
    s = str(text or "").strip()
    if not is_real_chinese_title(s):
        return False
    clean = _TITLE_NOISE_TAG_RE.sub(" ", s).strip()
    return (
        bool(_ZH_DIR_RE.search(s))
        or _has_simplified_only_hanzi(clean)
        or _looks_like_chinese_text(clean, 1)
    )


def is_likely_japanese_title(text: str, *, rj_code: str = "") -> bool:
    """判断标题是否属于日文/DLsite 作品（含 RJ 号、日文假名，或不含简体/中文特征词的纯汉字日文）。"""
    if str(rj_code or "").strip():
        return True
    s = _TITLE_NOISE_TAG_RE.sub(" ", str(text or "")).strip()
    if not s:
        return False
    if _KANA_RE.search(s):
        return True
    return bool(_HANZI_RE.search(s)) and not is_confirmed_local_chinese_title(s)


def is_container_or_noise_dir_name(name: str) -> bool:
    """判断目录名/候选标题是否属于测试/归档/容器/工具目录名（绝不能当作游戏作品名）。"""
    raw = str(name or "").strip()
    if not raw:
        return True
    low = re.sub(r"\s+", " ", raw.lower()).strip(" -_/")
    if not low or low in _CONTAINER_DIR_EXACT or re.fullmatch(r"[a-z]:", low):
        return True
    if _CONTAINER_DIR_RE.search(raw):
        return True
    canon = str(parse_release_name(raw).get("canonical_name") or "").strip().lower()
    if canon and (canon in _CONTAINER_DIR_EXACT or _CONTAINER_DIR_RE.search(canon)):
        return True
    return False


def _is_multi_game_parent(parent_dir: str) -> bool:
    """若父目录包含 >=2 个非结构化子目录，则它是游戏总目录/合集目录，而非单个游戏的外层名。"""
    if not parent_dir or not os.path.isdir(parent_dir):
        return False
    skip = _STRUCTURAL_SUBDIRS | {"save", "saves", "saved", "logs", "cache", "__macosx"}
    count = 0
    try:
        for fn in os.listdir(parent_dir):
            if fn.startswith(".") or fn.lower() in skip:
                continue
            if os.path.isdir(os.path.join(parent_dir, fn)):
                count += 1
                if count >= 2:
                    return True
    except OSError:
        return False
    return False


def is_polluted_dir_title(title: str, game_dir: str = "") -> bool:
    """判断标题是否被容器目录名或父目录名污染（例如把父目录「KotoDeck测试」当作品名）。"""
    raw = str(title or "").strip()
    if not raw:
        return False
    if is_container_or_noise_dir_name(raw):
        return True
    if not game_dir:
        return False
    norm = os.path.abspath(game_dir).rstrip("\\/")
    cur_name = os.path.basename(norm)
    cur_is_struct = cur_name.lower() in _STRUCTURAL_SUBDIRS
    t_key = normalize_title_key(parse_release_name(raw).get("canonical_name") or raw)
    if not t_key:
        return True
    cur_key = normalize_title_key(parse_release_name(cur_name).get("canonical_name") or cur_name) if not cur_is_struct else ""
    if cur_key and t_key == cur_key:
        return False
    anc = os.path.dirname(norm)
    for level in range(1, 4):
        if not anc or anc == norm:
            break
        anc_name = os.path.basename(anc.rstrip("\\/"))
        if anc_name:
            anc_key = normalize_title_key(parse_release_name(anc_name).get("canonical_name") or anc_name)
            if anc_key and anc_key == t_key:
                # 若当前目录本身有独立作品名，或该祖先是容器/多游戏父目录，则视为父目录错名污染
                if not cur_is_struct or level >= 2 or is_container_or_noise_dir_name(anc_name) or _is_multi_game_parent(anc):
                    return True
        nxt = os.path.dirname(anc)
        if nxt == anc:
            break
        anc = nxt
    return False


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


def normalize_local_chinese_title(title: str) -> str:
    cleaned = strip_channel_promo(title)
    if cleaned != title:
        return cleaned if is_real_chinese_title(cleaned) else ''
    match = re.fullmatch(r'(?:猩红|绯红)法则(?:\s*[vV]?\s*(\d+(?:\.\d+)+))?', title.strip())
    if not match:
        return title
    return '猩红法则' + (f' v{match[1]}' if match[1] else '')


def extract_local_chinese_title(game_dir: str, engine: str = "") -> str:
    """从游戏内部配置（System.json / options.rpy）或目录名提取现成的中文游戏标题。"""
    if not game_dir or not os.path.isdir(game_dir):
        return ""
    norm_dir = os.path.abspath(game_dir)
    eng = (engine or "").lower()

    from adapters import installation_titles
    info = installation_titles(norm_dir, eng)
    title = strip_channel_promo(str(info.get('title') or '').strip())
    localized = strip_channel_promo(str(info.get('localized') or '').strip())
    if localized and is_real_chinese_title(localized):
        return normalize_local_chinese_title(localized)
    system = info.get('system', {})
    locale = str(system.get('locale') or '').lower()
    if locale and not locale.startswith('zh'):
        return ''
    messages = json.dumps(system.get('terms'), ensure_ascii=False)
    if is_real_chinese_title(title) and (locale.startswith('zh') or _has_simplified_only_hanzi(title)
                                         or _looks_like_chinese_text(messages, 3)):
        return normalize_local_chinese_title(title)

    # 3. 仅检查当前游戏目录名；仅当当前目录为 data/www/game 等结构子目录且父目录非多游戏/容器目录时才回溯一层
    cur_name = os.path.basename(norm_dir)
    parent_dir = os.path.dirname(norm_dir)
    parent_name = os.path.basename(parent_dir)
    folder_cands = [cur_name]
    if (
        cur_name.lower() in _STRUCTURAL_SUBDIRS
        and parent_name
        and not is_container_or_noise_dir_name(parent_name)
        and not _is_multi_game_parent(parent_dir)
    ):
        folder_cands.append(parent_name)

    for folder in folder_cands:
        if not folder or is_container_or_noise_dir_name(folder):
            continue
        has_zh_tag = bool(_ZH_DIR_RE.search(folder))
        cleaned = _TITLE_NOISE_TAG_RE.sub(" ", strip_channel_promo(folder))
        parsed = parse_release_name(cleaned).get("canonical_name") or cleaned
        parsed = re.sub(r"\s+", " ", parsed).strip(" -_/")
        if (
            is_real_chinese_title(parsed)
            and not is_container_or_noise_dir_name(parsed)
            and (has_zh_tag or _has_simplified_only_hanzi(parsed) or _looks_like_chinese_text(parsed, 1))
        ):
            return normalize_local_chinese_title(parsed)

    return ""


def _localization(presence, reason, hints=(), *, source="unknown"):
    return {
        "has_chinese": presence,
        "source": source,
        "verified": False,
        "reason": reason,
        "evidence": [reason, *hints],
    }


def detect_bundled_chinese(game_dir: str, engine: str = "") -> dict:
    """记录本地语言证据。文件名、目录标签和语言配置均不证明发行来源。"""
    if not game_dir or not os.path.isdir(game_dir):
        return _localization(None, "安装目录不可用")
    norm_dir = os.path.abspath(game_dir)
    eng = (engine or "").lower()

    # 1. 检查当前目录名中的明确中文版标识；仅在结构子目录或单游戏包裹目录下才参考父目录名
    cur_name = os.path.basename(norm_dir)
    parent_dir = os.path.dirname(norm_dir)
    parent_name = os.path.basename(parent_dir)
    folder_checks = [cur_name]
    if (
        parent_name
        and not is_container_or_noise_dir_name(parent_name)
        and not _is_multi_game_parent(parent_dir)
    ):
        folder_checks.append(parent_name)
    hints = []
    for folder_name in folder_checks:
        m = _ZH_DIR_RE.search(folder_name or "")
        if m:
            hints.append(f"目录名含中文标识（{m.group(0)}）")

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
                    hints.append(f"{ini_rel} 请求使用中文")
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
                            dirs.sort()
                            for entry in (*dirs, *sorted(files)):
                                checked += 1
                                if str(entry).lower().endswith(_SKIP_MEDIA_EXTS):
                                    continue
                                if _ZH_ASSET_RE.search(entry):
                                    return _localization(True, f"StreamingAssets 含中文语言资源（{entry}）", hints)
                                if checked > 600:
                                    break
                            if checked > 600:
                                break
        except OSError:
            pass
        from adapters import get_adapter
        reference = get_adapter("unity").localization_preview(norm_dir, limit=1)
        if reference["rows"]:
            row = reference["rows"][0]
            source = "machine" if row.get("machine") else "unknown"
            return _localization(True, f"中文词典（{row['file']}）", hints, source=source)

    if eng == "renpy":
        from adapters import CHINESE_LANGUAGE_KEYS, resolve_renpy_game_dir
        _, gdir = resolve_renpy_game_dir(norm_dir)
        tl_root = os.path.join(gdir, "tl")
        if os.path.isdir(tl_root):
            for sub in sorted(os.listdir(tl_root)):
                if sub.lower() not in CHINESE_LANGUAGE_KEYS:
                    continue
                sp = os.path.join(tl_root, sub)
                if os.path.isdir(sp):
                    for root, dirs, files in os.walk(sp):
                        dirs.sort()
                        real_tl = [
                            f for f in sorted(files)
                            if f.lower().endswith((".rpy", ".rpyc")) and not f.lower().startswith("00_nexttrans")
                        ]
                        if real_tl:
                            rel = os.path.relpath(os.path.join(root, real_tl[0]), gdir).replace(os.sep, "/")
                            return _localization(True, f"Ren’Py 中文语言目录含脚本（{rel}）", hints)
        if os.path.isdir(gdir):
            try:
                for fn in sorted(os.listdir(gdir)):
                    if fn.lower().endswith(".rpy") and not fn.lower().startswith("00_nexttrans"):
                        with open(os.path.join(gdir, fn), "r", encoding="utf-8", errors="ignore") as f:
                            sample = f.read(8192)
                        if _looks_like_chinese_text(sample, min_zh_markers=10):
                            return _localization(True, f"脚本抽样含中文（{fn}）", hints)
                        break
            except OSError:
                pass

    if eng.startswith("rpgmaker"):
        from adapters import installation_titles
        data = installation_titles(norm_dir, eng).get('system', {})
        locale = str(data.get('locale') or '').lower()
        blob = json.dumps(data.get('terms'), ensure_ascii=False)
        if locale.startswith('zh') or (not locale and _looks_like_chinese_text(blob, 4)):
            return _localization(True, "System.json 语种或系统消息为中文", hints)

    if eng == "tyrano":
        from adapters import resolve_tyrano_root
        sc_dir = os.path.join(resolve_tyrano_root(norm_dir), "data", "scenario")
        if os.path.isdir(sc_dir):
            try:
                for fn in ("first.ks", "scene1.ks", *sorted(os.listdir(sc_dir))[:3]):
                    fp = os.path.join(sc_dir, fn)
                    if os.path.isfile(fp) and fn.lower().endswith(".ks"):
                        with open(fp, "r", encoding="utf-8", errors="ignore") as f:
                            sample = f.read(8192)
                        if _looks_like_chinese_text(sample, min_zh_markers=10):
                            return _localization(True, f"剧本抽样含中文（{fn}）", hints)
            except OSError:
                pass

    if hints:
        return _localization(None, "仅有语言线索，未核对到中文内容", hints)
    return _localization(False, "静态检查未发现中文内容")
