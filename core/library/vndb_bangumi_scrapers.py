"""VNDB Kana API 与 Bangumi 番组计划搜索与结果规整子模块。"""
import urllib.parse

from core.library.extra_scrapers import build_scrape_query_variants as _query_variants
from core.library.game_inspector import is_real_chinese_title
from core.library.name_parser import normalize_title_key
from core.library.title_candidates import localized_title


def _norm_url(u: str) -> str:
    s = str(u or "").strip()
    return ("https:" + s) if s.startswith("//") else s


def fetch_vndb_candidates(query: str, *, post_json_fn, timeout: float = 8.0, limit: int = 6) -> list[dict]:
    """调用 VNDB Kana 公开 API 按标题搜索视觉小说元数据（免 Key）。"""
    variants = _query_variants(query)
    if not variants:
        return []
    items = []
    for cand_q in variants:
        payload = {
            "filters": ["search", "=", cand_q],
            "fields": "id,title,alttitle,titles.lang,titles.title,image.url,developers.name",
            "results": max(1, min(12, int(limit))),
        }
        res = post_json_fn("https://api.vndb.org/kana/vn", payload, timeout=timeout)
        items = res.get("results") if isinstance(res, dict) else []
        if items:
            break
    out = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        vid = str(it.get("id") or "").strip()
        title_en = str(it.get("title") or "").strip()
        alt = str(it.get("alttitle") or "").strip()
        titles = []
        aliases = []
        for t in it.get("titles") or []:
            if not isinstance(t, dict):
                continue
            tt = str(t.get("title") or "").strip()
            lang = str(t.get("lang") or "").strip()
            if not tt:
                continue
            if tt not in aliases:
                aliases.append(tt)
            if lang.lower() in ("zh-hans", "zh", "zh-hant", "zh-cn", "zh-tw") and is_real_chinese_title(tt):
                titles.append(localized_title(tt, source="vndb", language=lang, kind="community",
                                              edition=title_en or alt, external_id=vid))
        if title_en and title_en not in aliases:
            aliases.append(title_en)
        if alt and alt not in aliases:
            aliases.append(alt)
        devs = [
            str(d.get("name") or "").strip()
            for d in (it.get("developers") or [])
            if isinstance(d, dict) and d.get("name")
        ]
        img = it.get("image") if isinstance(it.get("image"), dict) else {}
        out.append(
            {
                "source": "vndb",
                "external_id": vid,
                "rj_code": "",
                "title_zh": titles[0]["text"] if titles else "",
                **({"title_zh_kind": "community", "title_zh_locale": titles[0]["language"],
                    "title_candidates": titles} if titles else {}),
                "original_title": alt or title_en,
                "canonical_title": title_en or alt,
                "developer": " / ".join(devs[:2]),
                "aliases": aliases[:12],
                "cover_url": _norm_url(img.get("url") or ""),
            }
        )
    return out


def fetch_bangumi_candidates(
    query: str, *, post_json_fn, get_json_fn, timeout: float = 8.0, limit: int = 6
) -> list[dict]:
    """调用 Bangumi 番组计划 v0 + 兼容 R18 旧版搜索接口（含 chii.in 备用域回退）。"""
    variants = _query_variants(query)
    if not variants:
        return []
    lim = max(1, min(12, int(limit)))
    items = []
    for cand_q in variants:
        for host in ("api.bgm.tv", "chii.in"):
            try:
                if host == "api.bgm.tv":
                    v0_url = urllib.parse.urlunsplit(("https", host, "/v0/search/subjects", f"limit={lim}", ""))
                    res = post_json_fn(v0_url, {"keyword": cand_q, "filter": {"type": [4]}}, timeout=timeout)
                    items = (res.get("data") if isinstance(res, dict) else []) or []
                if not items:
                    leg_url = urllib.parse.urlunsplit(
                        ("https", host, f"/search/subject/{urllib.parse.quote(cand_q)}", f"type=4&responseGroup=large&max_results={lim}", "")
                    )
                    leg = get_json_fn(leg_url, timeout=min(timeout, 5.0))
                    items = (leg.get("list") if isinstance(leg, dict) else []) or []
                if items:
                    break
            except Exception:
                continue
        if items:
            break
    out = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        bid = str(it.get("id") or "").strip()
        name = str(it.get("name") or "").strip()
        raw_cn = str(it.get("name_cn") or "").strip()
        name_cn = ""
        if is_real_chinese_title(raw_cn) and normalize_title_key(raw_cn) != normalize_title_key(name):
            name_cn = raw_cn
        imgs = it.get("images") if isinstance(it.get("images"), dict) else {}
        cover = _norm_url(imgs.get("large") or imgs.get("common") or imgs.get("medium") or "")
        aliases = list(dict.fromkeys([x for x in (name, raw_cn) if x]))
        out.append(
            {
                "source": "bangumi",
                "external_id": bid,
                "rj_code": "",
                "title_zh": name_cn,
                **({"title_zh_kind": "community", "title_zh_locale": "zh-CN"} if name_cn else {}),
                "original_title": name,
                "canonical_title": name or name_cn,
                "developer": "",
                "aliases": aliases,
                "cover_url": cover,
            }
        )
    return out
