"""Bing 国内版搜图兜底：噪声域名拦截、标题相关性评分与权威商店域名优先排序。"""
import html
import json
import re
import urllib.parse

from core.library.name_parser import normalize_title_key
from core.library.scrape_query_rules import build_scrape_query_variants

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


def scrape_bing_images(query: str, timeout: float = 6.0, limit: int = 8, *, fetch_text_fn) -> list[dict]:
    """Bing 国内版搜图兜底（免 Key、国内直连）：带噪声域名拦截、标题相关性过滤与权威域名优先排序。"""
    variants = build_scrape_query_variants(query)
    if not variants:
        return []
    q = variants[0]
    kw = f"{q} 游戏 封面" if re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", q) else f"{q} game cover"
    qs = f"q={urllib.parse.quote(kw)}&first=1&count={max(6, min(20, int(limit) * 2))}&mmasync=1"
    url = urllib.parse.urlunsplit(("https", "cn.bing.com", "/images/async", qs, ""))
    body = fetch_text_fn(url, timeout=timeout)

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
        preferred = 1 if (
            _host_matches_any(host, _BING_PREFERRED_HOST_SUFFIXES)
            or (p_host and _host_matches_any(p_host, _BING_PREFERRED_HOST_SUFFIXES))
        ) else 0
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
