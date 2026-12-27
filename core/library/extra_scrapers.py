"""扩展公认译名与封面抓取渠道：社区公认译名映射表、DLsite 主标题拆分辅助、itch.io/月幕/Booth/Bing 公开检索。"""
import html
import re
import urllib.parse
import urllib.request

from core.common import APP_VERSION
from core.library.bing_image_scraper import (
    _BING_BLOCKED_HOST_SUFFIXES as _BING_BLOCKED_HOST_SUFFIXES,
    _BING_BLOCKED_PATH_TOKENS as _BING_BLOCKED_PATH_TOKENS,
    _BING_PREFERRED_HOST_SUFFIXES as _BING_PREFERRED_HOST_SUFFIXES,
    _bing_candidate_relevance as _bing_candidate_relevance,
    _host_matches_any as _host_matches_any,
    scrape_bing_images as _scrape_bing_images_impl,
)
from core.library.name_parser import normalize_title_key
from core.library.scrape_query_rules import (
    _BRACKET_PREFIX_RE as _BRACKET_PREFIX_RE,
    _CENSORED_JP_REPLACEMENTS as _CENSORED_JP_REPLACEMENTS,
    _KNOWN_COMMUNITY_ZH as _KNOWN_COMMUNITY_ZH,
    _SCRAPE_SEARCH_ALIASES as _SCRAPE_SEARCH_ALIASES,
    _SUBTITLE_SPLIT_RE as _SUBTITLE_SPLIT_RE,
    build_scrape_query_variants as build_scrape_query_variants,
    decircle_censored_jp as decircle_censored_jp,
    extract_core_query_title as extract_core_query_title,
    lookup_known_chinese_title as lookup_known_chinese_title,
)

USER_AGENT = f"KotoDeck/{APP_VERSION} (https://github.com/juezei/KotoDeck)"

_ITCH_CARD_START_RE = re.compile(
    r'<div[^>]+(?:data-game_id="(\d+)"[^>]*class="[^"]*game_cell[^"]*"|class="[^"]*game_cell[^"]*"[^>]*data-game_id="(\d+)")[^>]*>',
    re.I,
)
_ITCH_TITLE_RE = re.compile(r'<a[^>]+class="[^"]*\bgame_link\b[^"]*"[^>]*>([^<]+)<', re.I)
_ITCH_AUTHOR_RE = re.compile(r'class="[^"]*\bgame_author\b[^"]*"[^>]*>.*?<a[^>]*>([^<]+)<', re.S | re.I)
_ITCH_IMG_RE = re.compile(r'(?:data-lazy_src|src)="(https://img\.itch\.zone/[^"]+)"', re.I)

_YMGAL_CARD_RE = re.compile(
    r'<a[^>]+class="[^"]*game-view-card[^"]*"[^>]+title="([^"]*)"[^>]+href="/ga(\d+)"[^>]*>(.*?)</a>',
    re.S | re.I,
)
_YMGAL_IMG_RE = re.compile(r'(?:data-original|src)="(https?://[^"]+)"', re.I)
_YMGAL_H3_RE = re.compile(r"<h3[^>]*>(.*?)</h3>", re.S | re.I)
_YMGAL_SUBTITLE_RE = re.compile(r'<div\b[^>]*\sclass="subtitle"[^>]*>(.*?)</div>', re.S | re.I)
_YMGAL_TAG_RE = re.compile(r'<span[^>]+class="[^"]*ant-tag[^"]*"[^>]*>(.*?)</span>', re.S | re.I)

_BOOTH_CARD_RE = re.compile(r'data-product-id="(\d+)"(.*?)</li>', re.S | re.I)
_BOOTH_TITLE_RE = re.compile(r'class="item-card__title-anchor[^"]*"[^>]*>(.*?)</a>', re.S | re.I)
_BOOTH_SHOP_RE = re.compile(r'class="item-card__shop-name[^"]*"[^>]*>(.*?)</div>', re.S | re.I)
_BOOTH_IMG_RE = re.compile(r'(?:data-original|src)="(https://booth\.pximg\.net/[^"]+)"', re.I)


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
            title_zh = lookup_known_chinese_title(title)
            seen_ids.add(gid)
            out.append(
                {
                    "source": "itchio",
                    "external_id": gid,
                    "rj_code": "",
                    "title_zh": title_zh,
                    **({"title_zh_kind": "community"} if title_zh else {}),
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
            orig = attr_title or h3_title
            if not orig:
                continue
            sm = _YMGAL_SUBTITLE_RE.search(chunk)
            subtitle = html.unescape(re.sub(r"<[^>]+>", "", sm.group(1))).strip() if sm else ""
            zh = ""
            if is_real_chinese_title(subtitle) and normalize_title_key(subtitle) not in {
                normalize_title_key(orig), normalize_title_key(h3_title),
            }:
                zh = subtitle
            seen.add(gid)
            out.append(
                {
                    "source": "ymgal",
                    "external_id": f"ga{gid}",
                    "rj_code": "",
                    "title_zh": zh,
                    **({"title_zh_kind": "community"} if zh else {}),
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
            title_zh = lookup_known_chinese_title(title)
            seen.add(pid)
            out.append(
                {
                    "source": "booth",
                    "external_id": pid,
                    "rj_code": "",
                    "title_zh": title_zh,
                    **({"title_zh_kind": "community"} if title_zh else {}),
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


def scrape_bing_images(query: str, timeout: float = 6.0, limit: int = 8) -> list[dict]:
    """Bing 国内版搜图兜底（通过 _http_get_text_retry 转发以保持调用方与测试 Mock 兼容）。"""
    return _scrape_bing_images_impl(query, timeout=timeout, limit=limit, fetch_text_fn=_http_get_text_retry)
