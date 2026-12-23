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
_ITCH_CARD_START_RE = re.compile(
    r'<div[^>]+(?:data-game_id="(\d+)"[^>]*class="[^"]*game_cell[^"]*"|class="[^"]*game_cell[^"]*"[^>]*data-game_id="(\d+)")[^>]*>',
    re.I,
)
_ITCH_TITLE_RE = re.compile(r'<a[^>]+class="[^"]*\bgame_link\b[^"]*"[^>]*>([^<]+)<', re.I)
_ITCH_AUTHOR_RE = re.compile(r'class="[^"]*\bgame_author\b[^"]*"[^>]*>.*?<a[^>]*>([^<]+)<', re.S | re.I)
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


def decircle_censored_jp(text: str) -> str:
    """还原 DLsite 标题中常见的伏字（如 催◯アプリ -> 催眠アプリ），仅用于检索/机翻回退，不改原名。"""
    s = str(text or "")
    for src, dst in _CENSORED_JP_REPLACEMENTS:
        if src in s:
            s = s.replace(src, dst)
    return s


_BUNDLE_SUFFIX_RE = re.compile(r"\s+(?:premium\s+bundle|bundle|deluxe\s+edition|dx\s+edition|edition)$", re.I)


def build_scrape_query_variants(query: str) -> list[str]:
    """生成多源刮削降级词：原词 -> 伏字还原 -> 剥离 Premium Bundle/副标题 -> 粘连后缀拆分与高命中别名。"""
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


def _build_https_url(host: str, path: str, query: str = "") -> str:
    return urllib.parse.urlunsplit(("https", host, path, query, ""))


def _http_get_text_retry(url: str, timeout: float = 6.0, max_bytes: int = 256 * 1024, headers: dict | None = None) -> str:
    """带按域名并发限流、直连 Keep-Alive 连接池复用与瞬时重试的 HTML 抓取辅助函数。"""
    from core.library.http_client import urlopen_read_with_retry

    hdrs = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml,application/json",
        "Accept-Language": "zh-CN,zh;q=0.9,ja;q=0.8,en;q=0.7",
    }
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs, method="GET")
    raw, _, _ = urlopen_read_with_retry(req, timeout=timeout, retries=2, max_bytes=max_bytes)
    return raw.decode("utf-8", errors="replace")


def scrape_itchio(query: str, timeout: float = 6.0, limit: int = 5) -> list[dict]:
    """调用 itch.io 公开搜索页提取独立游戏标题、作者与高清封面（免 Key，容错降级）。"""
    q = str(query or "").strip()
    if not q or re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", q):
        # itch.io 主要面向英文独立游戏/欧美 Ren'Py & Unity，纯日文/中文查询直接跳过节省耗时
        return []
    variants = build_scrape_query_variants(q)[:2]
    max_lim = max(1, min(10, int(limit)))
    out: list[dict] = []
    seen_ids: set[str] = set()
    for cand_q in variants:
        url = _build_https_url("itch.io", "/search", f"q={urllib.parse.quote(cand_q)}")
        body = _http_get_text_retry(url, timeout=timeout, max_bytes=512 * 1024)
        starts = list(_ITCH_CARD_START_RE.finditer(body))
        for idx, m in enumerate(starts):
            gid = m.group(1) or m.group(2)
            if not gid or gid in seen_ids:
                continue
            end_pos = starts[idx + 1].start() if idx + 1 < len(starts) else min(len(body), m.end() + 8192)
            chunk = body[m.end() : end_pos]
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
            if len(out) >= max_lim:
                return out
        if out:
            break
    return out


_YMGAL_CARD_RE = re.compile(
    r'<a[^>]+class="[^"]*game-view-card[^"]*"[^>]+title="([^"]*)"[^>]+href="/ga(\d+)"[^>]*>(.*?)</a>',
    re.S | re.I,
)
_YMGAL_IMG_RE = re.compile(r'(?:data-original|src)="(https?://[^"]+)"', re.I)
_YMGAL_H3_RE = re.compile(r"<h3[^>]*>(.*?)</h3>", re.S | re.I)
_YMGAL_TAG_RE = re.compile(r'<span[^>]+class="[^"]*ant-tag[^"]*"[^>]*>(.*?)</span>', re.S | re.I)


def scrape_ymgal(query: str, timeout: float = 6.0, limit: int = 6) -> list[dict]:
    """月幕 Galgame（国内免梯子直连）：检索游戏档案提取中文译名、原名、社团与高清封面。"""
    from core.library.game_inspector import is_real_chinese_title

    variants = build_scrape_query_variants(query)
    if not variants:
        return []
    out: list[dict] = []
    seen: set[str] = set()
    for cand_q in variants:
        url = _build_https_url("www.ymgal.games", "/search", f"type=ga&keyword={urllib.parse.quote(cand_q)}&page=1")
        body = _http_get_text_retry(url, timeout=timeout)
        for m in _YMGAL_CARD_RE.finditer(body):
            gid = m.group(2)
            if gid in seen:
                continue
            attr_title = html.unescape(m.group(1)).strip()
            chunk = m.group(3)
            h3m = _YMGAL_H3_RE.search(chunk)
            h3_title = html.unescape(re.sub(r"<[^>]+>", "", h3m.group(1))).strip() if h3m else ""
            im = _YMGAL_IMG_RE.search(chunk)
            cover = html.unescape(im.group(1)).strip() if im else ""
            dev = ""
            for tm in _YMGAL_TAG_RE.finditer(chunk):
                tag_txt = html.unescape(re.sub(r"<[^>]+>", "", tm.group(1))).strip()
                if tag_txt and "发行" not in tag_txt and "中文" not in tag_txt and "全年龄" not in tag_txt:
                    dev = tag_txt
                    break
            zh = h3_title if is_real_chinese_title(h3_title) else (attr_title if is_real_chinese_title(attr_title) else "")
            orig = attr_title or h3_title
            if not orig:
                continue
            seen.add(gid)
            out.append(
                {
                    "source": "ymgal",
                    "external_id": f"ga{gid}",
                    "rj_code": "",
                    "title_zh": zh,
                    "original_title": orig,
                    "canonical_title": orig,
                    "developer": dev,
                    "aliases": list(dict.fromkeys([x for x in (orig, h3_title, zh) if x])),
                    "cover_url": cover,
                }
            )
            if len(out) >= max(1, min(10, int(limit))):
                return out
        if out:
            break
    return out


_BOOTH_CARD_RE = re.compile(r'data-product-id="(\d+)"(.*?)</li>', re.S | re.I)
_BOOTH_TITLE_RE = re.compile(r'class="item-card__title-anchor[^"]*"[^>]*>(.*?)</a>', re.S | re.I)
_BOOTH_SHOP_RE = re.compile(r'class="item-card__shop-name[^"]*"[^>]*>(.*?)</div>', re.S | re.I)
_BOOTH_IMG_RE = re.compile(r'(?:data-original|src)="(https://booth\.pximg\.net/[^"]+)"', re.I)


def scrape_booth(query: str, timeout: float = 6.0, limit: int = 5) -> list[dict]:
    """Booth.pm（Pixiv 同人平台，无地域强跳转）：检索日系同人游戏与封面。"""
    variants = build_scrape_query_variants(query)
    if not variants:
        return []
    out: list[dict] = []
    seen: set[str] = set()
    for cand_q in variants:
        url = _build_https_url("booth.pm", f"/ja/search/{urllib.parse.quote(cand_q)}")
        body = _http_get_text_retry(url, timeout=timeout)
        for m in _BOOTH_CARD_RE.finditer(body):
            pid, chunk = m.group(1), m.group(2)
            if pid in seen:
                continue
            tm = _BOOTH_TITLE_RE.search(chunk)
            if not tm:
                continue
            title = html.unescape(re.sub(r"<[^>]+>", "", tm.group(1))).strip()
            if not title:
                continue
            sm = _BOOTH_SHOP_RE.search(chunk)
            dev = html.unescape(re.sub(r"<[^>]+>", "", sm.group(1))).strip() if sm else ""
            im = _BOOTH_IMG_RE.search(chunk)
            cover = html.unescape(im.group(1)).strip() if im else ""
            seen.add(pid)
            out.append(
                {
                    "source": "booth",
                    "external_id": pid,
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
                return out
        if out:
            break
    return out


_BING_M_RE = re.compile(r'\bm="(\{[^"]*?murl[^"]*?\})"', re.I)

# Bing 搜图明确拦截的噪声/非封面图域名（Steam 社区公告图、短视频/动态缩略图、图库/PPT 模板、无关站等）
_BING_BLOCKED_HOST_SUFFIXES = (
    "clan.fastly.steamstatic.com",
    "clan.akamai.steamstatic.com",
    "chess.com",
    "imgdouyin.com",
    "douyinpic.com",
    "tiktokcdn.com",
    "hdslb.com",
    "img.cdn.nimg.jp",
    "zmoyun.com",
    "megainformatic.ru",
    "58pic.com",
    "ibaotu.com",
    "699pic.com",
    "veer.com",
    "vcg.com",
    "shutterstock.com",
    "istockphoto.com",
    "dreamstime.com",
    "123rf.com",
    "freepik.com",
    "vecteezy.com",
    "pinterest.com",
    "pinimg.com",
    "scribdassets.com",
    "scribd.com",
)

# 通用非封面 URL 路径特征（社交头像/横幅、动态缩略图等）
_BING_BLOCKED_PATH_TOKENS = (
    "/profile_images/",
    "/profile_banners/",
    "/new_dyn/",
    "/avatars/",
    "/avatar/",
    "/emoji/",
    "/stickers/",
)

# 游戏商店与权威资料库域名优先加权
_BING_PREFERRED_HOST_SUFFIXES = (
    "img.dlsite.jp",
    "dlsite.com",
    "shared.akamai.steamstatic.com",
    "shared.fastly.steamstatic.com",
    "cdn.akamai.steamstatic.com",
    "vndb.org",
    "lain.bgm.tv",
    "pics.dmm.co.jp",
    "booth.pximg.net",
    "ymgal.games",
    "images.igdb.com",
)


def _host_matches_any(host: str, suffixes: tuple[str, ...]) -> bool:
    h = (host or "").strip().lower()
    return any(h == s or h.endswith("." + s) for s in suffixes)


def _bing_candidate_relevance(variants: list[str], murl: str, caption: str, purl: str) -> int:
    """计算 Bing 图片候选与目标游戏标题的相关度得分（0 表示完全无关）。"""
    haystack_raw = f"{caption} {purl} {murl}"
    haystack_norm = normalize_title_key(haystack_raw)
    if not haystack_norm:
        return 0
    best = 0
    for v in variants:
        nk = normalize_title_key(v)
        if len(nk) >= 3 and nk in haystack_norm:
            best = max(best, 3)
            continue
        # 按词元拆解（英文词 >=3 字符，中日文连续片段 >=2 字符）
        toks = re.findall(r"[a-z0-9]{3,}|[\u3040-\u30ff\u4e00-\u9fff]{2,}", v.lower())
        toks = [t for t in toks if t not in ("the", "and", "for", "with", "game", "cover", "ver")]
        if not toks:
            continue
        # 剔除通用词后仅剩 1 个短词元（如 "Ria game" -> ["ria"]）时，不给高置信度，避免误配同名无关游戏
        if len(toks) == 1 and len(toks[0]) <= 4:
            if toks[0] in haystack_norm:
                best = max(best, 1)
            continue
        hits = sum(1 for t in toks if t in haystack_norm)
        if hits == len(toks):
            best = max(best, 2)
        elif hits >= max(1, (len(toks) + 1) // 2):
            best = max(best, 1)
    return best


def scrape_bing_images(query: str, timeout: float = 6.0, limit: int = 8) -> list[dict]:
    """Bing 国内版搜图兜底（免 Key、国内直连）：带噪声域名拦截、标题相关性过滤与权威域名优先排序。"""
    import json

    variants = build_scrape_query_variants(query)
    if not variants:
        return []
    q = variants[0]
    kw = f"{q} 游戏 封面" if re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", q) else f"{q} game cover"
    qs = f"q={urllib.parse.quote(kw)}&first=1&count={max(6, min(20, int(limit) * 2))}&mmasync=1"
    url = _build_https_url("cn.bing.com", "/images/async", qs)
    body = _http_get_text_retry(url, timeout=timeout)

    scored: list[tuple[int, int, int, dict]] = []
    seen_urls: set[str] = set()
    for idx, m in enumerate(_BING_M_RE.finditer(body)):
        try:
            obj = json.loads(html.unescape(m.group(1)))
        except Exception:
            continue
        murl = str(obj.get("murl") or "").strip()
        if not murl or not murl.startswith(("http://", "https://")) or murl in seen_urls:
            continue
        parsed_m = urllib.parse.urlparse(murl)
        host = parsed_m.netloc.lower()
        m_path = parsed_m.path.lower()
        if not host or _host_matches_any(host, _BING_BLOCKED_HOST_SUFFIXES):
            continue
        if any(tok in m_path for tok in _BING_BLOCKED_PATH_TOKENS):
            continue
        purl = str(obj.get("purl") or "").strip()
        parsed_p = urllib.parse.urlparse(purl) if purl else None
        p_host = parsed_p.netloc.lower() if parsed_p else ""
        p_path = parsed_p.path.lower() if parsed_p else ""
        if p_host and _host_matches_any(p_host, _BING_BLOCKED_HOST_SUFFIXES):
            continue
        if p_path and any(tok in p_path for tok in _BING_BLOCKED_PATH_TOKENS):
            continue
        caption = str(obj.get("t") or "").strip()[:80]
        preferred = 1 if (_host_matches_any(host, _BING_PREFERRED_HOST_SUFFIXES) or (p_host and _host_matches_any(p_host, _BING_PREFERRED_HOST_SUFFIXES))) else 0
        rel = _bing_candidate_relevance(variants, murl, caption, purl)
        # 严格置信度过滤：非权威域名要求完整命中（rel >= 2）；权威 CDN 域名也至少要命中相关词（rel >= 1），避免仅因域名匹配抓错无关游戏
        if (preferred and rel < 1) or (not preferred and rel < 2):
            continue
        seen_urls.add(murl)
        scored.append(
            (
                -preferred,
                -rel,
                idx,
                {
                    "source": "bing_img",
                    "external_id": f"bing_{idx}",
                    "rj_code": "",
                    "title_zh": "",
                    "original_title": caption or q,
                    "canonical_title": caption or q,
                    "developer": "",
                    "aliases": [],
                    "cover_url": murl,
                    "preferred": bool(preferred),
                    "relevance": rel,
                },
            )
        )
    scored.sort(key=lambda x: x[:3])
    return [x[3] for x in scored[: max(1, min(12, int(limit)))]]
