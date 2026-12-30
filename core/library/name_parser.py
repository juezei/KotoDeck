"""游戏目录名多段标准化与版本/渠道/平台解析器（专项 B 第一期）。

示例：
- "ScarletLaw-standard-0.4.2-pc" -> canonical="Scarlet Law", key="scarletlaw", version="0.4.2", edition="standard", platform="pc"
- "ScarletLaw-0.4.1-pc"          -> canonical="Scarlet Law", key="scarletlaw", version="0.4.1", platform="pc"
- "【PC】Scarlet Law"             -> canonical="Scarlet Law", key="scarletlaw", version="", platform="pc"
- "Scarlet Law 2"                -> canonical="Scarlet Law 2", key="scarletlaw2"（保留独立续作编号，避免误合并）
"""
import re

_RE_NORM = re.compile(r"[^a-z0-9\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]+")
_RE_RJ = re.compile(r"\b([RVB]J\d{6,8})\b", re.I)
_RE_BRACKET = re.compile(r"[\[\(【（]([^\]\)】）]{1,64})[\]\)】）]")
_RE_CAMEL_1 = re.compile(r"([a-z0-9])([A-Z])")
# 仅当连续大写前缀 >= 2 字符时拆分（如 HSTutor -> HS Tutor），避免误拆 SIster -> S Ister
_RE_CAMEL_2 = re.compile(r"([A-Z]{2,})([A-Z][a-z])")
# 剔除末尾 6~8 位构建日期戳（如 苍色之光与魔剑锻造师 25120703 / 20251207）
_RE_BUILD_DATE = re.compile(r"(?:^|[\s_\-])(?:20)?[12]\d(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])(?:\d{2})?(?=$|[\s_\-\[\(【（\]\)】）])")
# 常见游戏/ACG 缩写直接拼接小写后缀时（如 NTRaholic），不把缩写末字母切到后缀里
_RE_PROTECTED_ACRONYM = re.compile(
    r"\b(?:NTR|RPG|SLG|NSFW|BDSM|DLC|OST|VN|VR|AR|HD|DX|EX|PC|AI|CG|AV|JK|OL)([a-z]{2,})\b"
)

_RE_VER_EXPLICIT = re.compile(
    r"(?:^|[\s_\-\.]|(?<=[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]))(?:v(?:er(?:sion)?)?[\s_\-\.]*)(\d+(?:\.\d+){1,3}[a-z]?)(?=$|[\s_\-\[\(【（\]\)】）]|(?:\.(?!\d)))",
    re.I,
)
_RE_VER_DOTTED = re.compile(
    r"(?:^|[\s_\-]|(?<=[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]))(\d+\.\d+(?:\.\d+){0,2}[a-z]?)(?=$|[\s_\-\[\(【（\]\)】）]|(?:\.(?!\d)))",
    re.I,
)
_RE_TRAILING_LAYER_NOISE = re.compile(r"(?:\.\d+)?\s*[\(（]\s*(?:内层|內層|外层|外層)\s*[\)）]\s*$")
_RE_VER_SINGLE_V = re.compile(
    r"(?:^|[\s_\-\.])(?:v(?:er(?:sion)?)?[\s_\-\.]*)(\d+[a-z]?)(?=$|[\s_\-\[\(【（\]\)】）]|(?:\.(?!\d)))",
    re.I,
)

_PLATFORMS = {
    "pc": "PC",
    "win": "PC",
    "win32": "PC",
    "win64": "PC",
    "windows": "PC",
    "mac": "Mac",
    "macos": "Mac",
    "osx": "Mac",
    "linux": "Linux",
    "android": "Android",
    "apk": "Android",
    "ios": "iOS",
    "web": "Web",
}

_EDITIONS = {
    "standard": "Standard",
    "deluxe": "Deluxe",
    "complete": "Complete",
    "ultimate": "Ultimate",
    "patreon": "Patreon",
    "steam": "Steam",
    "gog": "GOG",
    "itch": "itch.io",
    "dlsite": "DLsite",
    "fanza": "FANZA",
    "public": "Public",
    "earlyaccess": "EarlyAccess",
    "beta": "Beta",
    "alpha": "Alpha",
    "demo": "Demo",
    "trial": "Trial",
    "full": "Full",
    "final": "Final",
    "uncensored": "Uncensored",
    "censored": "Censored",
    "compressed": "Compressed",
    "repack": "Repack",
    "portable": "Portable",
    "premium": "Premium",
    "bundle": "Bundle",
}

_NOISE_TOKENS = {
    "chs", "cht", "cn", "zh", "en", "eng", "jp", "jpn", "kr", "kor", "multi",
    "fix", "hotfix", "patch", "mod", "release", "build", "dl",
    "汉化", "漢化", "官中", "中文", "中文版", "汉化版", "漢化版",
    "精翻", "机翻", "機翻", "ai汉化", "云翻", "去码", "步兵", "无修", "無修",
    "完整版", "正式版", "试玩版", "体验版", "硬盘版", "免安装", "内层", "外层", "本体",
}


_CHANNEL_PROMO = re.compile(
    r"(?:(?<![-—－_|｜])[-—－_|｜]{2,}|[|｜【\[]|(?<!\s)\s)\s*更多(?:精彩)?(?:游戏|遊戲)"
    r"(?=\s*(?:[，,：:！!。…]|欢迎?|歡迎|请|請|关注|關注|加群|$))"
)
_LANGUAGE_BEFORE_PROMO = re.compile(r"(?:简体|簡體|繁体|繁體)?中文版\s*$")


def strip_channel_promo(title: str) -> str:
    """在拆分目录分隔符前移除渠道招揽语，保留作品本身的副标题。"""
    match = _CHANNEL_PROMO.search(title)
    if not match:
        return title
    prefix = title[:match.start()].rstrip()
    return _LANGUAGE_BEFORE_PROMO.sub('', prefix).rstrip(' -_—－')


def normalize_title_key(text: str) -> str:
    """将游戏标题/别名规整为用于精确比对的键（保留数字续作号，去除空格与符号）。"""
    if not isinstance(text, str):
        return ""
    return _RE_NORM.sub("", text.strip().lower())


def split_camel_case(text: str) -> str:
    tokens = []
    for tok in str(text or "").split():
        if _RE_PROTECTED_ACRONYM.fullmatch(tok):
            tokens.append(tok)
            continue
        t = _RE_CAMEL_1.sub(r"\1 \2", tok)
        t = _RE_CAMEL_2.sub(r"\1 \2", t)
        tokens.append(t)
    return re.sub(r"\s+", " ", " ".join(tokens)).strip()


def _is_bracket_noise(inner: str) -> tuple[bool, str, str, str]:
    """判断括号内文本是否为平台/版本/渠道/语言/RJ号噪声，并提取对应元信息。"""
    s = inner.strip()
    if not s:
        return True, "", "", ""
    low = s.lower()
    if _RE_RJ.fullmatch(s):
        return True, "", "", ""
    if low in _PLATFORMS:
        return True, "", "", _PLATFORMS[low]
    if low in _EDITIONS:
        return True, "", _EDITIONS[low], ""
    if low in _NOISE_TOKENS:
        return True, "", "", ""
    # 括号内全是版本/平台/语言/渠道词的组合，如 "PC/汉化"、"v0.4.2 PC"
    parts = [p for p in re.split(r"[\s/+,_\-|]+", low) if p]
    if not parts:
        return True, "", "", ""
    ver, ed, plat = "", "", ""
    all_noise = True
    for p in parts:
        if p in _PLATFORMS:
            plat = plat or _PLATFORMS[p]
        elif p in _EDITIONS:
            ed = ed or _EDITIONS[p]
        elif p in _NOISE_TOKENS or _RE_RJ.fullmatch(p):
            continue
        elif re.fullmatch(r"v?(?:er)?\d+(?:\.\d+){0,3}[a-z]?", p):
            ver = ver or re.sub(r"^v(?:er)?", "", p)
        elif re.fullmatch(r"(?:fix|patch|build)\d+", p):
            continue
        else:
            all_noise = False
            break
    return all_noise, ver, ed, plat


def parse_release_name(raw_name: str) -> dict:
    """解析游戏文件夹/压缩包名称，抽离标准化作品名、版本号、渠道与平台。"""
    original = str(raw_name or "").strip()
    if not original:
        return {
            "raw_name": "",
            "canonical_name": "",
            "normalized_key": "",
            "version": "",
            "edition": "",
            "platform": "",
            "rj_code": "",
        }

    rj_code = ""
    work = strip_channel_promo(original)
    m_rj = _RE_RJ.search(work)
    if m_rj:
        rj_code = m_rj.group(1).upper()

    version = ""
    edition = ""
    platform = ""

    # 1. 处理各类括号标签（[PC]、【PC】、(Win)、[RJ123456]、[汉化] 等）
    def _repl_bracket(m):
        nonlocal version, edition, platform
        inner = m.group(1)
        is_noise, v, e, p = _is_bracket_noise(inner)
        if is_noise:
            if v and not version:
                version = v
            if e and not edition:
                edition = e
            if p and not platform:
                platform = p
            return " "
        return m.group(0)

    work = _RE_BRACKET.sub(_repl_bracket, work)
    work = _RE_TRAILING_LAYER_NOISE.sub(" ", work)
    if rj_code:
        work = _RE_RJ.sub(" ", work)

    # 2. 抽取版本号与末尾构建日期戳（优先带 v/ver 前缀与带小数点的语义化版本，不误伤独立续作号如 "Game 2"）
    for pat in (_RE_VER_EXPLICIT, _RE_VER_DOTTED, _RE_VER_SINGLE_V):
        m = pat.search(work)
        if m:
            if not version:
                version = m.group(1)
            work = work[: m.start()] + " " + work[m.end() :]
            break
    work = _RE_BUILD_DATE.sub(" ", work)

    # 3. 按分隔符拆分并剔除平台/渠道/语言等已知噪声 token（至少保留 1 个核心词）
    tokens = [t for t in re.split(r"[\s_\-]+", work.strip()) if t]
    kept = []
    for tok in tokens:
        low = tok.lower()
        if low in _PLATFORMS:
            if not platform:
                platform = _PLATFORMS[low]
            continue
        if low in _EDITIONS:
            if not edition:
                edition = _EDITIONS[low]
            continue
        if low in _NOISE_TOKENS or re.fullmatch(r"(?:fix|patch|build)\d+", low):
            continue
        kept.append(tok)

    if not kept:
        kept = tokens or [original]

    canonical = split_camel_case(" ".join(kept))
    norm_key = normalize_title_key(canonical) or normalize_title_key(original)
    return {
        "raw_name": original,
        "canonical_name": canonical or original,
        "normalized_key": norm_key,
        "version": version,
        "edition": edition,
        "platform": platform,
        "rj_code": rj_code,
    }
