"""多源游戏元数据刮削器（DLsite / VNDB / Bangumi）与安全封面下载器。

零第三方网络依赖，全部使用 Python 标准库 urllib 实现，默认带超时与容错降级。
"""
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from core.common import APP_VERSION
from core.library.catalog_candidates import local_candidate
from core.library.extra_scrapers import build_scrape_query_variants as _query_variants
from core.library.game_inspector import is_likely_japanese_title, is_real_chinese_title
from core.library.metadata_selection import project_steam_id
from core.library.http_client import run_source_tasks, source_circuit, urlopen_read_with_retry

_REPO_URL = urllib.parse.urlunsplit(("https", "github.com", "/juezei/KotoDeck", "", ""))
USER_AGENT = f"juezei/KotoDeck/{APP_VERSION} ({_REPO_URL})"
MAX_COVER_BYTES = 10 * 1024 * 1024
_RJ_RE = re.compile(r"\b([RVB]J\d{6,8})\b", re.I)
_DLSITE_EDITION_PREFIX = re.compile(
    r"^【(?:日文|日[语語]|日本語|简体中文|簡[体體]中文|繁[体體]中文|中文|英文|英[语語]|DLsite)版】",
    re.I,
)
_DLSITE_GEO_BLOCKED_UNTIL = 0.0
_DLSITE_FSR_LOCK = threading.Lock()
_DLSITE_LAST_FSR_TS = 0.0
_DLSITE_MIN_INTERVAL = 0.25


def _urlopen_read(req: urllib.request.Request, timeout: float = 8.0, retries: int = 2, max_bytes: int | None = None) -> tuple[bytes, str, str]:
    return urlopen_read_with_retry(req, timeout=timeout, retries=retries, max_bytes=max_bytes)

def _http_get_json(url: str, timeout: float = 8.0, headers: dict | None = None):
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs, method="GET")
    raw, ctype, final_url = _urlopen_read(req, timeout=timeout)
    if "dlsite.com" in url:
        low_f = str(final_url or "").lower()
        if (low_f and "dlsite.com" not in urllib.parse.urlparse(low_f).netloc) or "restricted-access-notice" in low_f or "text/html" in str(ctype or "").lower():
            global _DLSITE_GEO_BLOCKED_UNTIL
            _DLSITE_GEO_BLOCKED_UNTIL = time.monotonic() + 300.0
            source_circuit.trip("dlsite", 300.0)
            return None
    return json.loads(raw.decode("utf-8", errors="replace"))


def _http_post_json(url: str, payload: dict, timeout: float = 8.0, headers: dict | None = None):
    hdrs = {
        "User-Agent": USER_AGENT,
        "Accept": "application/json",
        "Content-Type": "application/json",
    }
    if headers:
        hdrs.update(headers)
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(url, data=data, headers=hdrs, method="POST")
    raw, _, _ = _urlopen_read(req, timeout=timeout)
    return json.loads(raw.decode("utf-8", errors="replace"))


def _normalize_url(u: str) -> str:
    s = str(u or "").strip()
    if s.startswith("//"):
        return "https:" + s
    return s


def scrape_dlsite(rj_code: str, timeout: float = 8.0) -> list[dict]:
    """按 DLsite 作品号（RJ/VJ/BJ）抓取官方公开 JSON 元数据。"""
    from core.library.name_parser import normalize_title_key
    from core.library.title_candidates import localized_title

    if time.monotonic() < _DLSITE_GEO_BLOCKED_UNTIL:
        return []
    m = _RJ_RE.search(str(rj_code or ""))
    if not m:
        return []
    code = m.group(1).upper()
    last_err = None
    data = None
    matched_area = "maniax"
    for area in ("maniax", "home", "pro"):
        url = f"https://www.dlsite.com/{area}/api/=/product.json?workno={urllib.parse.quote(code)}"
        try:
            res = _http_get_json(url, timeout=timeout)
            if isinstance(res, list) and res and isinstance(res[0], dict):
                data = res[0]
                matched_area = area
                break
        except Exception as e:
            last_err = e
            continue
    if not data:
        if last_err:
            raise last_err
        return []

    work_name = str(data.get("work_name") or "").strip()
    maker = str(data.get("maker_name") or "").strip()
    titles = []
    # product.json 会在没有中文标题时回退到原名。
    base_code = data.get("workno") or data.get("product_id")
    if work_name and base_code == code:
        original_key = normalize_title_key(_DLSITE_EDITION_PREFIX.sub("", work_name))
        for locale in ("zh_CN", "zh_TW"):
            try:
                loc_url = (
                    f"https://www.dlsite.com/{matched_area}/api/=/product.json"
                    f"?workno={urllib.parse.quote(code)}&locale={locale}"
                )
                loc_res = _http_get_json(loc_url, timeout=min(timeout, 4.0))
                if isinstance(loc_res, list) and loc_res and isinstance(loc_res[0], dict):
                    localized = loc_res[0]
                    if (localized.get("workno") or localized.get("product_id")) != code:
                        continue
                    cand_zh = str(localized.get("work_name") or "").strip()
                    cand_title = _DLSITE_EDITION_PREFIX.sub("", cand_zh).strip()
                    if is_real_chinese_title(cand_title) and normalize_title_key(cand_title) != original_key:
                        label = _DLSITE_EDITION_PREFIX.match(cand_zh)
                        titles.append(localized_title(cand_title, source="dlsite", kind="official",
                                                      original_text=cand_zh, language=locale.replace("_", "-"),
                                                      edition=label[0] if label else work_name, external_id=code))
            except Exception:
                continue
    img_main = data.get("image_main") if isinstance(data.get("image_main"), dict) else {}
    cover = _normalize_url(img_main.get("url") or "")
    if not cover:
        img_thumb = str(data.get("image_thumb") or "")
        cover = _normalize_url(img_thumb)

    sample_covers: list[str] = []
    for smp in data.get("image_samples") or []:
        su = _normalize_url(smp.get("url") if isinstance(smp, dict) else smp)
        if su and su != cover and su not in sample_covers:
            sample_covers.append(su)
            if len(sample_covers) >= 4:
                break

    aliases = [x for x in (code, work_name, *(title["text"] for title in titles)) if x]
    return [
        {
            "source": "dlsite",
            **({"ineligible": "商店返回编号缺失或不一致"} if base_code != code else {}),
            "external_id": code,
            "rj_code": code,
            "title_zh": titles[0]["text"] if titles else "",
            **({"title_zh_kind": "official", "title_zh_locale": titles[0]["language"],
                "title_candidates": titles} if titles else {}),
            "original_title": work_name,
            "canonical_title": work_name,
            "developer": maker,
            "aliases": list(dict.fromkeys(aliases)),
            "cover_url": cover,
            "cover_role": "主图" if img_main.get('url') else "商店缩略图",
            "cover_external_id": code,
            "cover_edition_title": work_name,
            "cover_width": img_main.get('width'),
            "cover_height": img_main.get('height'),
            "sample_covers": sample_covers,
        }
    ]


_DLSITE_RESULT_SECTION_RE = re.compile(r'id=["\']search_result_(?:list|img_box)["\']', re.I)
_DLSITE_HTML_CODE_PATS = (
    re.compile(r'data-list_item_product_id=["\']([RVB]J\d{6,8})["\']', re.I),
    re.compile(r'data-product_id=["\']([RVB]J\d{6,8})["\']', re.I),
    re.compile(r'/work/=/product_id/([RVB]J\d{6,8})\.html', re.I),
)


def _http_get_dlsite_html(url: str, timeout: float = 6.0) -> str:
    """抓取 DLsite 公开搜索页 HTML（带轻量请求间隔限速，仅检测地域封锁重定向）。"""
    global _DLSITE_LAST_FSR_TS
    with _DLSITE_FSR_LOCK:
        wait = _DLSITE_MIN_INTERVAL - (time.monotonic() - _DLSITE_LAST_FSR_TS)
        if wait > 0:
            time.sleep(wait)
        _DLSITE_LAST_FSR_TS = time.monotonic()
    hdrs = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "ja,zh-CN;q=0.9,en;q=0.7",
        "Referer": "https://www.dlsite.com/",
    }
    req = urllib.request.Request(url, headers=hdrs, method="GET")
    raw, _, final_url = _urlopen_read(req, timeout=timeout, max_bytes=384 * 1024)
    low_f = str(final_url or "").lower()
    if (low_f and "dlsite.com" not in urllib.parse.urlparse(low_f).netloc) or "restricted-access-notice" in low_f:
        global _DLSITE_GEO_BLOCKED_UNTIL
        _DLSITE_GEO_BLOCKED_UNTIL = time.monotonic() + 300.0
        source_circuit.trip("dlsite", 300.0)
        return ""
    return raw.decode("utf-8", errors="replace")


def _extract_dlsite_codes_from_html(body: str, limit: int = 4) -> list[str]:
    """从 DLsite FSR 搜索页 HTML 的结果区按顺序提取 RJ/VJ/BJ 作品号。"""
    if not body:
        return []
    m_sec = _DLSITE_RESULT_SECTION_RE.search(body)
    chunk = body[m_sec.start() :] if m_sec else body
    codes: list[str] = []
    for pat in _DLSITE_HTML_CODE_PATS:
        for m in pat.finditer(chunk):
            code = m.group(1).upper()
            if code not in codes:
                codes.append(code)
                if len(codes) >= limit:
                    return codes
        if codes:
            break
    return codes


def search_dlsite_by_keyword(query: str, timeout: float = 6.0, limit: int = 4) -> list[dict]:
    """按游戏名称关键词调用 DLsite 公开搜索页（FSR）反查 RJ/VJ 号并拉取官方高清主封面。"""
    if time.monotonic() < _DLSITE_GEO_BLOCKED_UNTIL:
        return []
    queries = _query_variants(query)
    if not queries:
        return []

    codes: list[str] = []
    fsr_ok = False
    # 1) 主路径：DLsite FSR 搜索页 HTML（/suggest/ 接口已下线返回 404）
    for cand_q in queries[:3]:
        if time.monotonic() < _DLSITE_GEO_BLOCKED_UNTIL:
            return []
        enc = urllib.parse.quote(cand_q, safe="")
        for area in ("maniax", "home"):
            if time.monotonic() < _DLSITE_GEO_BLOCKED_UNTIL:
                return []
            url = f"https://www.dlsite.com/{area}/fsr/=/keyword/{enc}/per_page/10"
            try:
                html_body = _http_get_dlsite_html(url, timeout=min(timeout, 5.0))
                if html_body:
                    fsr_ok = True
                for wno in _extract_dlsite_codes_from_html(html_body, limit=limit):
                    if wno not in codes:
                        codes.append(wno)
                        if len(codes) >= limit:
                            break
                if codes:
                    break
            except Exception:
                continue
        if codes:
            break

    # 2) 兼容回退：仅当 FSR 请求未返回页面（如离线单元测试 mock）时回退 /suggest/ JSON 接口
    if not codes and not fsr_ok:
        for cand_q in queries:
            if time.monotonic() < _DLSITE_GEO_BLOCKED_UNTIL:
                return []
            for site in ("adult-jp", "home"):
                if time.monotonic() < _DLSITE_GEO_BLOCKED_UNTIL:
                    return []
                url = (
                    f"https://www.dlsite.com/suggest/?term={urllib.parse.quote(cand_q)}"
                    f"&site={site}&time=1"
                )
                try:
                    res = _http_get_json(url, timeout=timeout, headers={"Referer": "https://www.dlsite.com/"})
                    works = res.get("work") if isinstance(res, dict) else []
                    for w in works or []:
                        if not isinstance(w, dict):
                            continue
                        wno = str(w.get("workno") or "").strip().upper()
                        if wno and _RJ_RE.fullmatch(wno) and wno not in codes:
                            codes.append(wno)
                            if len(codes) >= limit:
                                break
                    if len(codes) >= limit:
                        break
                except Exception:
                    continue
            if codes:
                break

    out: list[dict] = []
    for code in codes[:limit]:
        try:
            out.extend(scrape_dlsite(code, timeout=timeout))
        except Exception:
            continue
    return out


def scrape_vndb(query: str, timeout: float = 8.0, limit: int = 6) -> list[dict]:
    from core.library.vndb_bangumi_scrapers import fetch_vndb_candidates
    return fetch_vndb_candidates(query, post_json_fn=_http_post_json, timeout=timeout, limit=limit)


def scrape_bangumi(query: str, timeout: float = 8.0, limit: int = 6) -> list[dict]:
    from core.library.vndb_bangumi_scrapers import fetch_bangumi_candidates
    return fetch_bangumi_candidates(query, post_json_fn=_http_post_json, get_json_fn=_http_get_json, timeout=timeout, limit=limit)


def scrape_steam(query: str, timeout: float = 6.0, limit: int = 5) -> list[dict]:
    """调用 Steam Store 公开搜索接口（cc=US 规避国区锁区，l=schinese 拉取官方公认简体中文译名与高清封面）。"""
    from core.library.steam_scraper import fetch_steam_candidates
    return fetch_steam_candidates(
        query,
        get_json_fn=_http_get_json,
        header_image_fn=_fetch_steam_header_image,
        timeout=timeout,
        limit=limit,
    )


def scrape_steam_by_appid(app_id: str, timeout: float = 6.0) -> list[dict]:
    """按精确 Steam AppID 拉取官方简中译名、原名、开发商与高清封面。"""
    from core.library.steam_scraper import scrape_steam_by_appid as _by_appid
    return _by_appid(app_id, get_json_fn=_http_get_json, timeout=timeout)


def _fetch_steam_header_image(app_id: str, timeout: float = 4.0) -> str:
    """通过 Steam appdetails 接口解析带哈希路径的高清 header_image（460x215）。"""
    from core.library.steam_scraper import fetch_steam_header_image
    return fetch_steam_header_image(app_id, get_json_fn=_http_get_json, timeout=timeout)


def search_metadata(
    query: str = "", rj_code: str = "", sources: list[str] | None = None,
    catalog=None, timeout: float = 8.0, *, target_meta: dict | None = None, tiered: bool = False,
    include_cover_channels: bool = False,
) -> dict:
    """聚合本地名称库与外部多源（Steam / DLsite / VNDB / Bangumi）候选元数据。"""
    q = str(query or "").strip()
    rj = str(rj_code or "").strip().upper()
    if not rj and q:
        m = _RJ_RE.search(q)
        if m:
            rj = m.group(1).upper()

    wanted = [s.strip().lower() for s in (sources or ["local", "ymgal", "bangumi", "steam", "dlsite", "vndb", "booth", "itchio"]) if s]
    results, errors = [], {}
    steam_app_id = project_steam_id(target_meta or {})
    if "local" in wanted and catalog is not None:
        try:
            found = catalog.search(query=q, rj_code=rj, limit=8)
            if steam_app_id:
                direct = catalog.lookup_by_external_id("steam", steam_app_id)
                if direct:
                    found = [direct] + [item for item in found if item["id"] != direct["id"]]
            results.extend(local_candidate(item) for item in found)
        except Exception as e:
            errors["local"] = str(e)

    from core.library.extra_scrapers import scrape_bing_images, scrape_booth, scrape_itchio, scrape_ymgal
    tasks = {}
    if "steam" in wanted and (steam_app_id or q):
        tasks["steam"] = (
            (lambda q: scrape_steam_by_appid(steam_app_id, timeout=timeout))
            if steam_app_id
            else (lambda q: scrape_steam(q, timeout=timeout))
        )
    if "dlsite" in wanted and (rj or q):
        dl_to = max(timeout, 8.0)
        tasks["dlsite"] = (lambda q: scrape_dlsite(rj, timeout=dl_to)) if rj else (lambda q: search_dlsite_by_keyword(q, timeout=dl_to))
    if "ymgal" in wanted and q:
        tasks["ymgal"] = lambda q: scrape_ymgal(q, timeout=min(timeout, 6.0))
    if "bangumi" in wanted and q:
        tasks["bangumi"] = lambda q: scrape_bangumi(q, timeout=timeout)
    if "vndb" in wanted and q:
        tasks["vndb"] = lambda q: scrape_vndb(q, timeout=timeout)
    if "booth" in wanted and q:
        tasks["booth"] = lambda q: scrape_booth(q, timeout=min(timeout, 6.0))
    if "itchio" in wanted and q:
        tasks["itchio"] = lambda q: scrape_itchio(q, timeout=min(timeout, 6.0))
    if "bing_img" in wanted and q:
        tasks["bing_img"] = lambda q: scrape_bing_images(q, timeout=timeout)

    from .metadata_lookup import enrich, lookup
    from functools import partial
    tasks = {site: partial(lookup, fn, q, target_meta or {},
                           bool((site == 'steam' and steam_app_id) or (site == 'dlsite' and rj)))
             for site, fn in tasks.items()}
    if tasks and tiered:
        t1 = {"steam", "ymgal", "bangumi"} | ({"dlsite"} if rj else set())
        run_source_tasks({k: v for k, v in tasks.items() if k in t1}, results, errors)
        results = enrich(results, target_meta or {}, errors, timeout)
        from core.library.scrape_matcher import evaluate_scrape_candidates
        ev = evaluate_scrape_candidates(target_meta or {"name": q, "rj_code": rj}, results, has_rj=bool(rj))
        best = ev.get("best") if ev.get("status") == "matched" else None
        has_zh = is_real_chinese_title((best or {}).get("title_zh")) or is_real_chinese_title((target_meta or {}).get("title_zh"))
        if not (best and best.get("cover_url") and has_zh):
            run_source_tasks({k: v for k, v in tasks.items() if k not in t1}, results, errors)
        elif "dlsite" in tasks and "dlsite" not in t1:
            # 日文标题（含纯汉字日文）即使 Steam/Bangumi 已命中，也不短路 DLsite，确保有机会换用 DLsite 高清封面
            tm = target_meta or {}
            jp_txt = f"{q} {tm.get('original_title') or ''} {tm.get('name') or ''}".strip()
            if is_likely_japanese_title(jp_txt, rj_code=rj):
                run_source_tasks({"dlsite": tasks["dlsite"]}, results, errors)
    elif tasks:
        run_source_tasks(tasks, results, errors)
        results = enrich(results, target_meta or {}, errors, timeout)

    response = {"results": results, "errors": errors, "query": q, "rj_code": rj}
    if include_cover_channels:
        from .cover_channels import lookup_cover_channels, merge_release_art
        cover_sources = set(wanted) | ({'steamgriddb'} if sources is None else set())
        assets, cover_errors = lookup_cover_channels(target_meta or {}, cover_sources, timeout)
        response.update(results=merge_release_art(target_meta or {}, results, assets), cover_source_errors=cover_errors,
                        cover_assets=[asset for asset in assets if asset['cover_source'] == 'steamgriddb'])
    return response


def download_cover_to_project(
    proj, cover_url: str, timeout: float = 12.0, *, reject_low_quality: bool = False,
    cover_source: str = "", preserve_previous: bool = False, expected_cover: str | None = None, candidate=None,
    expected_identity=None, expected_cover_revision=None,
) -> str:
    """下载并发布唯一命名的封面，可为批量撤销保留被替换的图标文件。"""
    from core.library.cover_storage import pending_cover_download, publish_project_cover

    url = _normalize_url(cover_url)
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("封面 URL 必须为合法的 http/https 地址")
    source = str(cover_source).strip().lower() or "remote"
    from .cover_candidates import image_url, steam_image_url
    from .cover_download import InvalidCover, download_cover_bytes
    from .cover_storage import identity_snapshot, image_evidence
    from .import_hygiene import normalize_cover_bytes
    snapshot = proj.meta
    asset = candidate or {}
    asset_source = asset.get('cover_source')
    asset_id = str(asset.get('cover_external_id') or '')
    if asset_id and asset_source == 'steam' and not steam_image_url(url, asset_id):
        raise ValueError('封面地址与 Steam AppID 不一致')
    asset_domain = {'vndb': 'vndb.org', 'steamgriddb': 'steamgriddb.com'}.get(asset_source) if asset_id else None
    if asset_domain and not image_url(url, asset_domain):
        raise ValueError('封面地址与来源不一致')
    if source != 'manual' and expected_cover_revision is None:
        expected_cover_revision = snapshot.get('cover_revision') or ''
    with pending_cover_download(proj, source) as token:
        if expected_cover is None:
            expected_cover = snapshot.get("cover") or ""
        raw, ext, final_url = download_cover_bytes(
            url, timeout, reject_low_quality, read=_urlopen_read, steam_header=_fetch_steam_header_image,
            user_agent=USER_AGENT, exact_asset=bool(asset_id),
        )
        row = dict(candidate or {})
        if not asset_id:
            from .cover_candidates import store_url_fields
            row.update(store_url_fields(final_url))
        try:
            normalized, ext = normalize_cover_bytes(raw, ext)
        except ValueError as exc:
            raise InvalidCover(str(exc)) from exc
        if asset_id and asset_source == 'steam' and not steam_image_url(final_url, asset_id):
            raise ValueError('封面地址与 Steam AppID 不一致')
        if asset_domain and not image_url(final_url, asset_domain):
            raise ValueError('封面跳转地址与来源不一致')
        evidence = image_evidence(raw, source, row)
        raw = normalized
        return publish_project_cover(
            proj, raw, ext, source=source, remote_url=final_url, preserve_previous=preserve_previous,
            expected_cover=expected_cover, download_token=token, evidence=evidence,
            expected_identity=identity_snapshot(snapshot) if expected_identity is None else expected_identity,
            expected_cover_revision=expected_cover_revision,
        )
