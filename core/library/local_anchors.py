"""本地游戏目录精确身份锚点提取器（只读零写入、毫秒级）。

在依赖文件夹名模糊搜索之前，先从游戏目录内挖掘精确度更高的作品标识：
1. Steam AppID（steam_appid.txt / steam_emu.ini / 快捷方式 .url）
2. DLsite 作品号 RJ/VJ/BJ（顶层 README / 説明書 / .url / .html）
3. 引擎内部真实原名与开发商（Unity app.info / RPGM System.json / Ren'Py options.rpy / Tyrano Config.tjs）
"""
from __future__ import annotations

import os
import re

from core.library.chinese_detector import is_container_or_noise_dir_name
from core.library.name_parser import strip_channel_promo

_RJ_RE = re.compile(r"(?<![a-z0-9])([RVB]J\d{6,8})(?!\d)", re.I)
_STEAM_URL_RE = re.compile(r"store\.steampowered\.com/app/(\d{3,10})\b", re.I)
_STEAM_INI_APPID_RE = re.compile(r"^\s*AppId\s*=\s*(\d{3,10})\b", re.I | re.M)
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


def store_evidence(norm_dir):
    from .installations import _make_install_id
    rows = []
    key = _make_install_id(norm_dir)

    def add(site, value, kind, path):
        if site == 'steam' and value in ('480', '0'):
            return
        row = dict(site=site, value=value.upper(), kind=kind, file=path, installation_id=key)
        if row not in rows:
            rows.append(row)

    folder = os.path.basename(norm_dir)
    for value in _RJ_RE.findall(strip_channel_promo(folder)):
        add('dlsite', value, 'directory', folder)
    for rel in ('steam_appid.txt', 'steam_settings/steam_appid.txt'):
        for line in _read_text_head(os.path.join(norm_dir, rel), 256).splitlines():
            if re.fullmatch(r'[0-9]{3,10}', line.strip()):
                add('steam', line.strip(), 'config', rel)
    for rel in ('steam_emu.ini', 'codex.ini', 'goldberg.ini', 'flt.ini', 'tenoke.ini',
                'Engine/Binaries/ThirdParty/Steamworks/Steamv153/Win64/steam_emu.ini'):
        for value in _STEAM_INI_APPID_RE.findall(_read_text_head(os.path.join(norm_dir, rel))):
            add('steam', value, 'config', rel)
    try:
        files = [f for f in os.listdir(norm_dir) if f.lower().endswith(_TEXT_HINT_EXTS)]
    except OSError:
        return rows
    files.sort(key=lambda f: (not re.search('readme|説明|说明|manual|steam|dlsite|url', f, re.I), f))
    for filename in files[:32]:
        if filename.lower() == '0.txt':
            continue
        doc = _read_text_head(os.path.join(norm_dir, filename), 512 * 1024)
        for site, pattern in [('steam', _STEAM_URL_RE), ('dlsite', _RJ_RE)]:
            for value in pattern.findall(doc):
                add(site, value, 'document', filename)
                if len(rows) >= 128:
                    return rows
    return rows


def _clean_internal_title(raw: str) -> str:
    s = strip_channel_promo(str(raw or "").strip().strip("\"' \t\r\n"))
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

    from adapters import installation_titles
    info = installation_titles(norm_dir, eng)
    return _clean_internal_title(info.get('title')), _clean_developer(info.get('developer'))


def extract_local_game_anchors(game_dir: str, engine: str = "") -> dict:
    """只读提取游戏目录内的精确作品锚点，返回 steam_app_id / rj_code / internal_title / developer。"""
    empty = {"steam_app_id": "", "rj_code": "", "internal_title": "", "developer": ""}
    if not game_dir or not os.path.isdir(game_dir):
        return empty
    norm_dir = os.path.abspath(game_dir)
    evidence = store_evidence(norm_dir)

    def unique(site):
        values = {row['value'] for row in evidence if row['site'] == site}
        return next(iter(values)) if len(values) == 1 else ''

    internal_title, developer = _extract_engine_identity(norm_dir, engine)
    return dict(steam_app_id=unique('steam'), rj_code=unique('dlsite'), id_evidence=evidence,
                internal_title=internal_title, developer=developer)
