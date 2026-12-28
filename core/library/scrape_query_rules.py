"""元数据刮削离线查询规则：社区公认译名映射、伏字还原、主标题剥离与多源降级检索词生成。"""
import re

from core.library.name_parser import normalize_title_key

_BRACKET_PREFIX_RE = re.compile(r"^[\[(（【][^\]\)）】]{1,24}[\])）】]\s*")
_SUBTITLE_SPLIT_RE = re.compile(r"\s*[～〜~：:－—\-]\s*")

# 玩家社区广泛公认、且与字面机翻差异较大的高频中文译名映射（norm_key -> 公认中文译名）
_KNOWN_COMMUNITY_ZH: dict[str, str] = {
    "あまえんぼ": "夏日狂想曲",
    "summermemories": "夏日狂想曲",
    "あまえんぼ冬": "冬日狂想曲",
    "あまえんぼふゆ": "冬日狂想曲",
    "wintermemories": "冬日狂想曲",
    "lovenlifehappystudent": "爱与生活：幸福学生",
    "lovenlifeluckyteacher": "爱与生活：幸运老师",
    "peepingdormmanager": "偷窥宿管员",
    "ntraholic": "NTRaholic",
    "madisland": "疯狂岛",
    "happyislandfantasy": "快乐岛幻想",
    "blacksouls": "黑魂：黑之童话与五魔姬",
    "blacksouls2": "黑魂 II",
    "blacksoulsii": "黑魂 II",
    "livingwithsistermonochromefantasy": "与妹妹的黑白日常",
    "duskcity": "黄昏之城",
    "selfdefensedojo": "防身术道场",
    "fallenbrandnewworld": "堕落：崭新世界",
    "清掃員伝説": "清洁工传说",
    "清掃員伝説ex": "清洁工传说EX",
}

# 检索词别名扩展：把无空格粘连或冷门写法扩展为各在线库高命中率写法
_SCRAPE_SEARCH_ALIASES: dict[str, tuple[str, ...]] = {
    "blacksoulsii": ("BLACK SOULS II", "BLACKSOULS II"),
    "blacksouls2": ("BLACK SOULS II",),
    "blacksouls": ("BLACK SOULS",),
    "あまえんぼ冬": ("冬日狂想曲", "Winter Memories"),
    "あまえんぼ": ("夏日狂想曲", "Summer Memories"),
}

_GLUED_SUFFIX_RE = re.compile(r"([A-Za-z\u4e00-\u9fff\u3040-\u30ff])(II|III|IV|EX|DX|SP)$")

_CENSORED_JP_REPLACEMENTS: tuple[tuple[str, str], ...] = (
    ("催◯", "催眠"),
    ("催〇", "催眠"),
    ("催○", "催眠"),
    ("催●", "催眠"),
    ("◯眠", "催眠"),
    ("〇眠", "催眠"),
    ("○眠", "催眠"),
    ("洗◯", "洗脳"),
    ("洗〇", "洗脳"),
    ("洗○", "洗脳"),
    ("痴◯", "痴漢"),
    ("痴〇", "痴漢"),
    ("痴○", "痴漢"),
    ("◯姦", "強姦"),
    ("〇姦", "強姦"),
    ("○姦", "強姦"),
    ("調◯", "調教"),
    ("調〇", "調教"),
    ("調○", "調教"),
)

_BUNDLE_SUFFIX_RE = re.compile(r"\s+(?:premium\s+bundle|bundle|deluxe\s+edition|dx\s+edition|edition)$", re.I)


def decircle_censored_jp(text: str) -> str:
    """还原 DLsite 标题中常见的伏字（如 催◯アプリ -> 催眠アプリ），仅用于检索/机翻回退，不改原名。"""
    s = str(text or "")
    for src, dst in _CENSORED_JP_REPLACEMENTS:
        if src in s:
            s = s.replace(src, dst)
    return s


def extract_core_query_title(query: str) -> str:
    """剥离【魔改版】等前缀与 ～副标题～ 后提取核心主标题，提升 DLsite / Steam 联想命中率。"""
    s = str(query or "").strip()
    if not s:
        return ""
    s = _BRACKET_PREFIX_RE.sub("", s).strip()
    parts = [p.strip(" !！?？・") for p in _SUBTITLE_SPLIT_RE.split(s) if p.strip()]
    core = parts[0] if parts else s
    return core if len(core) >= 2 else s


from contextvars import ContextVar

_SINGLE_QUERY = ContextVar('single_query', default=False)


def build_scrape_query_variants(query: str) -> list[str]:
    """生成多源刮削降级词：原词 -> 伏字还原 -> 剥离 Premium Bundle/副标题 -> 粘连后缀拆分与高命中别名。"""
    q = str(query or "").strip()
    if not q:
        return []
    if _SINGLE_QUERY.get():
        return [q]
    out = [q]
    dec_q = decircle_censored_jp(q)
    if dec_q and dec_q not in out:
        out.append(dec_q)
    no_bundle = _BUNDLE_SUFFIX_RE.sub("", dec_q or q).strip()
    if no_bundle and len(no_bundle) >= 3 and no_bundle not in out:
        out.append(no_bundle)
    core_q = extract_core_query_title(no_bundle or dec_q or q)
    if core_q and len(core_q) >= 3 and core_q not in out:
        out.append(core_q)
    spaced = _GLUED_SUFFIX_RE.sub(r"\1 \2", core_q or q).strip()
    if spaced and spaced not in out:
        out.append(spaced)
    for cand in (core_q, no_bundle, dec_q, q):
        nk = normalize_title_key(cand)
        if nk in _SCRAPE_SEARCH_ALIASES:
            for alias in _SCRAPE_SEARCH_ALIASES[nk]:
                if alias not in out:
                    out.append(alias)
    return out


def lookup_known_chinese_title(*titles: str) -> str:
    """按标准化键查询玩家社区高频公认译名（支持剥离前缀标签与副标题后匹配）。"""
    for raw in titles:
        s = str(raw or "").strip()
        if not s:
            continue
        candidates = [s, _BRACKET_PREFIX_RE.sub("", s).strip(), extract_core_query_title(s)]
        for cand in candidates:
            nk = normalize_title_key(cand)
            if nk and nk in _KNOWN_COMMUNITY_ZH:
                return _KNOWN_COMMUNITY_ZH[nk]
    return ""
