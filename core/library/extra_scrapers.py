"""扩展公认译名与封面抓取渠道：社区公认译名映射表、DLsite 主标题拆分辅助、itch.io 公开检索。"""
import html
import re
import urllib.parse
import urllib.request

from core.common import APP_VERSION
from core.library.name_parser import normalize_title_key

USER_AGENT = f"KotoDeck/{APP_VERSION} (https://github.com/juezei/KotoDeck)"

_BRACKET_PREFIX_RE = re.compile(r"^[\[(（【][^\]\)）】]{1,24}[\])）】]\s*")
_SUBTITLE_SPLIT_RE = re.compile(r"\s*[～〜~：:－—\-]\s*")
_ITCH_CARD_RE = re.compile(
    r'<div[^>]+class="[^"]*game_cell[^"]*"[^>]*data-game_id="(\d+)"[^>]*>(.*?)</div>\s*</div>',
    re.S | re.I,
)
_ITCH_TITLE_RE = re.compile(r'class="title game_link"[^>]*>([^<]+)<', re.I)
_ITCH_AUTHOR_RE = re.compile(r'class="game_author"[^>]*>.*?<a[^>]*>([^<]+)<', re.S | re.I)
_ITCH_IMG_RE = re.compile(r'(?:data-lazy_src|src)="(https://img\.itch\.zone/[^"]+)"', re.I)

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
}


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


def decircle_censored_jp(text: str) -> str:
    """还原 DLsite 标题中常见的伏字（如 催◯アプリ -> 催眠アプリ），仅用于检索/机翻回退，不改原名。"""
    s = str(text or "")
    for src, dst in _CENSORED_JP_REPLACEMENTS:
        if src in s:
            s = s.replace(src, dst)
    return s


_BUNDLE_SUFFIX_RE = re.compile(r"\s+(?:premium\s+bundle|bundle|deluxe\s+edition|dx\s+edition|edition)$", re.I)


def build_scrape_query_variants(query: str) -> list[str]:
    """生成多源刮削降级词：原词 -> 伏字还原 -> 剥离 Premium Bundle/副标题后的主标题。"""
    q = str(query or "").strip()
    if not q:
        return []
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
    return out


def extract_core_query_title(query: str) -> str:
    """剥离【魔改版】等前缀与 ～副标题～ 后提取核心主标题，提升 DLsite / Steam 联想命中率。"""
    s = str(query or "").strip()
    if not s:
        return ""
    s = _BRACKET_PREFIX_RE.sub("", s).strip()
    parts = [p.strip(" !！?？・") for p in _SUBTITLE_SPLIT_RE.split(s) if p.strip()]
    core = parts[0] if parts else s
    return core if len(core) >= 2 else s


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


def scrape_itchio(query: str, timeout: float = 6.0, limit: int = 5) -> list[dict]:
    """调用 itch.io 公开搜索页提取独立游戏标题、作者与高清封面（免 Key，容错降级）。"""
    q = str(query or "").strip()
    if not q or re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", q):
        # itch.io 主要面向英文独立游戏/欧美 Ren'Py & Unity，纯日文/中文查询直接跳过节省耗时
        return []
    url = f"https://itch.io/search?q={urllib.parse.quote(q)}"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"},
        method="GET",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read(256 * 1024).decode("utf-8", errors="replace")

    out: list[dict] = []
    seen_ids: set[str] = set()
    for m in _ITCH_CARD_RE.finditer(body):
        gid, chunk = m.group(1), m.group(2)
        if gid in seen_ids:
            continue
        tm = _ITCH_TITLE_RE.search(chunk)
        if not tm:
            continue
        title = html.unescape(tm.group(1)).strip()
        if not title:
            continue
        am = _ITCH_AUTHOR_RE.search(chunk)
        dev = html.unescape(am.group(1)).strip() if am else ""
        im = _ITCH_IMG_RE.search(chunk)
        cover = html.unescape(im.group(1)).strip() if im else ""
        seen_ids.add(gid)
        out.append(
            {
                "source": "itchio",
                "external_id": gid,
                "rj_code": "",
                "title_zh": lookup_known_chinese_title(title),
                "original_title": title,
                "canonical_title": title,
                "developer": dev,
                "aliases": [title],
                "cover_url": cover,
            }
        )
        if len(out) >= max(1, min(10, int(limit))):
            break
    return out
