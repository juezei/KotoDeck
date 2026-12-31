"""Steam 商店元数据刮削与高清封面解析子模块（支持 AppID 精准直查与 616x353 高清封面优先）。"""
from __future__ import annotations

import re
import urllib.parse

from core.library.extra_scrapers import build_scrape_query_variants as _query_variants
from core.library.cover_candidates import steam_cover_assets, steam_image_url
from core.library.game_inspector import is_real_chinese_title
from core.library.name_parser import normalize_title_key
from core.library.title_candidates import localized_title


def _is_distinct_chinese_name(name_sch: str, comparison_name: str) -> bool:
    return (
        bool(comparison_name)
        and is_real_chinese_title(name_sch)
        and normalize_title_key(name_sch) != normalize_title_key(comparison_name)
    )


def _localized_title_fields(aid: str, edition: str, localized: dict, original: str, other: str) -> dict:
    # Steam 的简中接口可能回退到日文原名，即使同一 AppID 有独立的英文标题。
    titles = [localized_title(text, source="steam", kind="official", language=locale,
                              edition=edition, external_id=aid)
              for locale, text in localized.items()
              if _is_distinct_chinese_name(text, original) and _is_distinct_chinese_name(text, other)]
    if titles:
        return {"title_zh": titles[0]["text"], "title_zh_kind": "official",
                "title_zh_locale": titles[0]["language"], "title_candidates": titles}
    return {"title_zh": ""}


def _norm_url(u: str) -> str:
    s = str(u or "").strip()
    return ("https:" + s) if s.startswith("//") else s


def _fetch_app_name(app_id: str, lang: str, *, get_json_fn, timeout: float, errors) -> str:
    url = f"https://store.steampowered.com/api/appdetails?appids={app_id}&l={lang}&cc=US&filters=basic"
    try:
        res = get_json_fn(url, timeout=timeout)
        entry = res.get(app_id) if isinstance(res, dict) else None
        data = entry.get("data") if isinstance(entry, dict) and entry.get("success") else None
        if (isinstance(data, dict) and data.get("type", "game") == "game"
                and str(data.get("steam_appid", app_id)) == app_id):
            return str(data.get("name") or "").strip()
        return ""
    except Exception as exc:
        errors[f"steam:{app_id}:{lang}"] = str(exc) or type(exc).__name__
        return ""


def fetch_steam_header_image(app_id: str, *, get_json_fn, timeout: float = 4.0) -> str:
    """通过 Steam appdetails 接口解析高清 header_image / capsule_image。"""
    aid = str(app_id or "").strip()
    if not aid.isdigit():
        return ""
    try:
        url = f"https://store.steampowered.com/api/appdetails?appids={aid}&l=schinese&cc=US&filters=basic"
        res = get_json_fn(url, timeout=timeout)
        entry = res.get(aid) if isinstance(res, dict) else None
        data = entry.get("data") if isinstance(entry, dict) and entry.get("success") else None
        if isinstance(data, dict):
            if str(data.get('steam_appid', aid)) == aid:
                url = _norm_url(data.get("header_image") or data.get("capsule_image") or "")
                return url if steam_image_url(url, aid) else ""
    except Exception:
        pass
    return ""


def scrape_steam_by_appid(app_id: str, *, get_json_fn, timeout: float = 6.0) -> list[dict]:
    """按本地提取到的精确 Steam AppID 直查官方简中译名、原名、开发商与高清封面。"""
    aid = str(app_id or "").strip()
    if not aid.isdigit():
        return []
    zh_url = f"https://store.steampowered.com/api/appdetails?appids={aid}&l=schinese&cc=US&filters=basic,developers"
    res_zh = get_json_fn(zh_url, timeout=timeout)
    entry_zh = res_zh.get(aid) if isinstance(res_zh, dict) else None
    data_zh = entry_zh.get("data") if isinstance(entry_zh, dict) and entry_zh.get("success") else None
    if (not isinstance(data_zh, dict) or data_zh.get('type', 'game') != 'game'
            or str(data_zh.get('steam_appid', aid)) != aid):
        return []

    name_sch = str(data_zh.get("name") or "").strip()
    title_errors = {}
    comparison_timeout = min(timeout, 4.0)
    name_en = _fetch_app_name(aid, "english", get_json_fn=get_json_fn, timeout=comparison_timeout, errors=title_errors)
    name_tch = _fetch_app_name(aid, "tchinese", get_json_fn=get_json_fn, timeout=comparison_timeout, errors=title_errors)
    name_ja = ""
    if any(_is_distinct_chinese_name(name, name_en) for name in (name_sch, name_tch)):
        name_ja = _fetch_app_name(aid, "japanese", get_json_fn=get_json_fn, timeout=comparison_timeout, errors=title_errors)
    name_orig = name_en or name_sch

    devs = [str(d).strip() for d in (data_zh.get("developers") or []) if str(d or "").strip()]
    header_img = _norm_url(data_zh.get("header_image") or data_zh.get("capsule_image") or "")
    if not steam_image_url(header_img, aid):
        header_img = ""
    assets = steam_cover_assets(aid, header_img, _norm_url(data_zh.get('capsule_image')), edition=name_orig)
    if header_img and not re.search(rf"/steam/apps/{re.escape(aid)}/[0-9a-f]{{40}}/", header_img, re.I):
        cover = f"https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/{aid}/capsule_616x353.jpg"
    else:
        cover = header_img or f"https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/{aid}/capsule_616x353.jpg"

    names = _localized_title_fields(aid, name_orig, {"zh-CN": name_sch, "zh-TW": name_tch}, name_en, name_ja)
    aliases = list(dict.fromkeys(x for x in (name_orig, name_sch, *(v["text"] for v in names.get("title_candidates", []))) if x))
    return [{
        "source": "steam",
        "external_id": aid,
        "steam_app_id": aid,
        "rj_code": "",
        **names,
        **({"title_source_errors": title_errors} if title_errors else {}),
        "original_title": name_orig,
        "canonical_title": name_orig or name_sch,
        "developer": " / ".join(devs[:2]),
        "aliases": aliases,
        "cover_url": cover,
        "cover_assets": assets,
    }]


def _search_app_names(encoded_query: str, lang: str, *, get_json_fn, timeout: float, errors) -> dict[str, str]:
    url = f"https://store.steampowered.com/api/storesearch/?term={encoded_query}&l={lang}&cc=US"
    try:
        res = get_json_fn(url, timeout=timeout)
        items = (res.get("items") if isinstance(res, dict) else []) or []
        return {str(it["id"]): str(it.get("name") or "").strip() for it in items if isinstance(it, dict) and it.get("id")}
    except Exception as exc:
        errors[f"steam:{lang}"] = str(exc) or type(exc).__name__
        return {}


def fetch_steam_candidates(
    query: str,
    *,
    get_json_fn,
    header_image_fn,
    timeout: float = 6.0,
    limit: int = 5,
) -> list[dict]:
    """调用 Steam Store 公开搜索接口（cc=US 规避国区锁区，l=schinese 拉取官方公认简体中文译名与高清封面）。"""
    variants = _query_variants(query)
    if not variants:
        return []
    matched_q = variants[0]
    zh_items = []
    for cand_q in variants:
        enc_q = urllib.parse.quote(cand_q)
        zh_url = f"https://store.steampowered.com/api/storesearch/?term={enc_q}&l=schinese&cc=US"
        res_zh = get_json_fn(zh_url, timeout=timeout)
        zh_items = (res_zh.get("items") if isinstance(res_zh, dict) else []) or []
        if zh_items:
            matched_q = cand_q
            break
    if not zh_items:
        return []

    enc_q = urllib.parse.quote(matched_q)
    orig_lang = "japanese" if re.search(r"[\u3040-\u30ff]", matched_q) else "english"
    title_errors = {}
    comparison_timeout = min(timeout, 4.0)
    orig_map = _search_app_names(enc_q, orig_lang, get_json_fn=get_json_fn, timeout=comparison_timeout, errors=title_errors)
    trad_map = _search_app_names(enc_q, "tchinese", get_json_fn=get_json_fn, timeout=comparison_timeout, errors=title_errors)
    candidates = zh_items[: max(1, min(10, int(limit)))]
    other_map: dict[str, str] = {}
    if any(
        any(_is_distinct_chinese_name(name, orig_map.get(str(it.get("id")), "")) for name in
            (str(it.get("name") or "").strip(), trad_map.get(str(it.get("id")), "")))
        for it in candidates if isinstance(it, dict)
    ):
        other_lang = "english" if orig_lang == "japanese" else "japanese"
        other_map = _search_app_names(enc_q, other_lang, get_json_fn=get_json_fn, timeout=comparison_timeout, errors=title_errors)

    out: list[dict] = []
    for idx, it in enumerate(candidates):
        if not isinstance(it, dict) or not it.get("id"):
            continue
        if it.get('type', 'app') not in ('game', 'app'):
            continue
        aid = str(it["id"]).strip()
        if not aid.isascii() or not aid.isdigit():
            continue
        name_sch = str(it.get("name") or "").strip()
        name_orig = orig_map.get(aid) or name_sch
        tiny_img = _norm_url(it.get("tiny_image") or "")
        if not steam_image_url(tiny_img, aid):
            tiny_img = ""
        # 2025+ Steam 哈希路径：仅对首位候选立即解析高清 header_image，其余在下载时按需升级；
        # 非哈希标准路径优先使用 616x353 高清封面（下载遇 404 时自动回退 header.jpg）
        if re.search(rf"/steam/apps/{re.escape(aid)}/[0-9a-f]{{40}}/", tiny_img, re.I):
            cover = (header_image_fn(aid, timeout=min(timeout, 4.0)) if idx == 0 else "") or tiny_img
        else:
            cover = f"https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/{aid}/capsule_616x353.jpg"
        names = _localized_title_fields(aid, name_orig, {"zh-CN": name_sch, "zh-TW": trad_map.get(aid, "")},
                                        orig_map.get(aid, ""), other_map.get(aid, ""))
        aliases = list(dict.fromkeys(x for x in (name_orig, name_sch, *(v["text"] for v in names.get("title_candidates", []))) if x))
        out.append({
            "source": "steam",
            "external_id": aid,
            "steam_app_id": aid,
            "rj_code": "",
            **names,
            **({"title_source_errors": title_errors} if title_errors else {}),
            "original_title": name_orig,
            "canonical_title": name_orig or name_sch,
            "developer": "",
            "aliases": aliases,
            "cover_url": cover,
            "cover_assets": steam_cover_assets(aid, cover, tiny_img, edition=name_orig),
        })
    return out
