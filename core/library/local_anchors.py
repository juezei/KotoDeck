"""本地游戏目录精确身份锚点提取器（只读零写入、毫秒级）。

在依赖文件夹名模糊搜索之前，先从游戏目录内挖掘精确度更高的作品标识：
1. Steam AppID（steam_appid.txt / steam_emu.ini / 快捷方式 .url）
2. DLsite 作品号 RJ/VJ/BJ（顶层 README / 説明書 / .url / .html）
3. 引擎内部真实原名与开发商（Unity app.info / RPGM System.json / Ren'Py options.rpy / Tyrano Config.tjs）
"""
from __future__ import annotations

import json
import os
import re

from core.library.chinese_detector import is_container_or_noise_dir_name

_RJ_RE = re.compile(r"\b([RVB]J\d{6,8})\b", re.I)
_STEAM_URL_RE = re.compile(r"store\.steampowered\.com/app/(\d{3,10})\b", re.I)
_STEAM_INI_APPID_RE = re.compile(r"^\s*AppId\s*=\s*(\d{3,10})\b", re.I | re.M)
_RENPY_CONFIG_NAME_RE = re.compile(r'config\.name\s*=\s*(?:_\()?\s*["\']([^"\']{2,80})["\']')
_TYRANO_TITLE_RE = re.compile(r"^\s*;System\.title\s*=\s*(.+?)\s*$", re.M)

_PLACEHOLDER_DEVS = {
    "defaultcompany", "company", "unity", "unitytechnologies", "my company",
    "developer", "author", "unknown", "test", "none", "n/a",
}
_PLACEHOLDER_TITLES = {
    "game", "mygame", "my game", "new project", "project1", "untitled",
    "tyranoscript", "renpy", "rpgmaker", "unity", "default",
}
_TEXT_HINT_EXTS = (".txt", ".url", ".html", ".htm", ".md", ".nfo", ".ini")


def _read_text_head(path: str, max_bytes: int = 16384) -> str:
    try:
        if not os.path.isfile(path) or os.path.getsize(path) <= 0:
            return ""
        with open(path, "rb") as f:
            raw = f.read(max_bytes)
    except OSError:
        return ""
    for enc in ("utf-8-sig", "utf-8", "cp932", "gbk"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="ignore")


def _extract_steam_appid(norm_dir: str) -> str:
    for rel in (
        "steam_appid.txt",
        os.path.join("steam_settings", "steam_appid.txt"),
    ):
        txt = _read_text_head(os.path.join(norm_dir, rel), max_bytes=256).strip()
        m = re.match(r"^(\d{3,10})\b", txt)
        if m and m.group(1) not in ("480", "0"):
            return m.group(1)

    for rel in (
        "steam_emu.ini",
        "codex.ini",
        "goldberg.ini",
        "flt.ini",
        "tenoke.ini",
        os.path.join("Engine", "Binaries", "ThirdParty", "Steamworks", "Steamv153", "Win64", "steam_emu.ini"),
    ):
        txt = _read_text_head(os.path.join(norm_dir, rel), max_bytes=8192)
        if not txt:
            continue
        m = _STEAM_INI_APPID_RE.search(txt)
        if m and m.group(1) not in ("480", "0"):
            return m.group(1)

    return ""


def _scan_top_level_docs(norm_dir: str) -> tuple[str, str]:
    """扫描目录顶层少量说明文档与快捷方式，提取 RJ 号与 Steam 商店链接 AppID。"""
    found_rj = ""
    found_appid = ""
    try:
        entries = sorted(os.listdir(norm_dir))
    except OSError:
        return "", ""

    prioritized: list[str] = []
    others: list[str] = []
    for fn in entries:
        low = fn.lower()
        if not low.endswith(_TEXT_HINT_EXTS):
            continue
        fp = os.path.join(norm_dir, fn)
        if not os.path.isfile(fp):
            continue
        try:
            if os.path.getsize(fp) > 512 * 1024:
                continue
        except OSError:
            continue
        if any(k in low for k in ("readme", "説明", "说明", "dlsite", "steam", "manual", "info")) or low.endswith(".url"):
            prioritized.append(fp)
        else:
            others.append(fp)

    for fp in (prioritized + others)[:8]:
        txt = _read_text_head(fp, max_bytes=16384)
        if not txt:
            continue
        if not found_rj:
            m_rj = _RJ_RE.search(txt)
            if m_rj:
                found_rj = m_rj.group(1).upper()
        if not found_appid:
            m_st = _STEAM_URL_RE.search(txt)
            if m_st and m_st.group(1) not in ("480", "0"):
                found_appid = m_st.group(1)
        if found_rj and found_appid:
            break
    return found_rj, found_appid


def _clean_internal_title(raw: str) -> str:
    s = str(raw or "").strip().strip("\"' \t\r\n")
    if not s or len(s) < 2 or len(s) > 100:
        return ""
    if s.lower() in _PLACEHOLDER_TITLES or is_container_or_noise_dir_name(s):
        return ""
    return s


def _clean_developer(raw: str) -> str:
    s = str(raw or "").strip().strip("\"' \t\r\n")
    if not s or len(s) < 2 or len(s) > 60:
        return ""
    if re.sub(r"[\s_\-]+", "", s.lower()) in _PLACEHOLDER_DEVS:
        return ""
    return s


def _extract_engine_identity(norm_dir: str, engine: str) -> tuple[str, str]:
    """从引擎内部配置提取 (internal_title, developer)。"""
    eng = (engine or "").strip().lower()

    if eng == "unity" or not eng:
        try:
            for fn in sorted(os.listdir(norm_dir)):
                if fn.lower().endswith("_data") and os.path.isdir(os.path.join(norm_dir, fn)):
                    app_info = os.path.join(norm_dir, fn, "app.info")
                    if os.path.isfile(app_info):
                        lines = [x.strip() for x in _read_text_head(app_info, 1024).splitlines() if x.strip()]
                        dev = _clean_developer(lines[0]) if len(lines) >= 1 else ""
                        title = _clean_internal_title(lines[1]) if len(lines) >= 2 else ""
                        if title or dev:
                            return title, dev
        except OSError:
            pass

    if eng.startswith("rpgmaker") or not eng:
        for rel in (
            os.path.join("www", "data", "System.json"),
            os.path.join("data", "System.json"),
            os.path.join("resources", "app", "src", "data", "System.json"),
            os.path.join("resources", "app", "www", "data", "System.json"),
        ):
            sp = os.path.join(norm_dir, rel)
            if os.path.isfile(sp):
                try:
                    raw = _read_text_head(sp, max_bytes=65536)
                    data = json.loads(raw) if raw else {}
                    title = _clean_internal_title(data.get("gameTitle") if isinstance(data, dict) else "")
                    if title:
                        return title, ""
                except Exception:
                    pass

    if eng == "renpy" or not eng:
        op = os.path.join(norm_dir, "game", "options.rpy")
        if os.path.isfile(op):
            txt = _read_text_head(op, max_bytes=16384)
            m = _RENPY_CONFIG_NAME_RE.search(txt)
            if m:
                title = _clean_internal_title(m.group(1))
                if title:
                    return title, ""

    if eng == "tyrano" or not eng:
        cfg_txt = _read_text_head(os.path.join(norm_dir, "data", "system", "Config.tjs"), max_bytes=16384)
        if not cfg_txt:
            from core.library.asar_probe import read_asar_tyrano_config
            cfg_txt = read_asar_tyrano_config(norm_dir)
        if cfg_txt:
            m = _TYRANO_TITLE_RE.search(cfg_txt)
            if m:
                title = _clean_internal_title(m.group(1))
                if title:
                    return title, ""

    return "", ""


def extract_local_game_anchors(game_dir: str, engine: str = "") -> dict:
    """只读提取游戏目录内的精确作品锚点，返回 steam_app_id / rj_code / internal_title / developer。"""
    empty = {"steam_app_id": "", "rj_code": "", "internal_title": "", "developer": ""}
    if not game_dir or not os.path.isdir(game_dir):
        return empty
    norm_dir = os.path.abspath(game_dir)
    steam_app_id = _extract_steam_appid(norm_dir)
    doc_rj, doc_appid = _scan_top_level_docs(norm_dir)
    if not steam_app_id and doc_appid:
        steam_app_id = doc_appid
    internal_title, developer = _extract_engine_identity(norm_dir, engine)
    return {
        "steam_app_id": steam_app_id,
        "rj_code": doc_rj,
        "internal_title": internal_title,
        "developer": developer,
    }
