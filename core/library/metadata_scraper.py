"""多源游戏元数据刮削器（DLsite / VNDB / Bangumi）与安全封面下载器。

零第三方网络依赖，全部使用 Python 标准库 urllib 实现，默认带超时与容错降级。
"""
import http.client
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from core.common import APP_VERSION
from core.library.extra_scrapers import build_scrape_query_variants as _query_variants
from core.library.game_inspector import is_real_chinese_title
from core.library.http_client import detect_image_ext as _detect_image_ext, run_source_tasks, source_circuit, urlopen_read_with_retry

_REPO_URL = urllib.parse.urlunsplit(("https", "github.com", "/juezei/KotoDeck", "", ""))
USER_AGENT = f"juezei/KotoDeck/{APP_VERSION} ({_REPO_URL})"
MAX_COVER_BYTES = 10 * 1024 * 1024
_RJ_RE = re.compile(r"\b([RVB]J\d{6,8})\b", re.I)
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
    title_zh = work_name if is_real_chinese_title(work_name) else ""
    if not title_zh:
        for loc in ("zh_CN", "zh_TW"):
            try:
                loc_url = (
                    f"https://www.dlsite.com/{matched_area}/api/=/product.json"
                    f"?workno={urllib.parse.quote(code)}&locale={loc}"
                )
                loc_res = _http_get_json(loc_url, timeout=min(timeout, 4.0))
                if isinstance(loc_res, list) and loc_res and isinstance(loc_res[0], dict):
                    cand_zh = str(loc_res[0].get("work_name") or "").strip()
                    if is_real_chinese_title(cand_zh) and cand_zh != work_name:
                        title_zh = cand_zh
                        break
            except Exception:
                continue
    img_main = data.get("image_main") if isinstance(data.get("image_main"), dict) else {}
    cover = _normalize_url(img_main.get("url") or "")
    if not cover:
        img_thumb = str(data.get("image_thumb") or "")
        cover = _normalize_url(img_thumb)

    aliases = [x for x in (code, work_name, title_zh) if x]
    return [
        {
            "source": "dlsite",
            "external_id": code,
            "rj_code": code,
            "title_zh": title_zh,
            "original_title": work_name,
            "canonical_title": work_name,
            "developer": maker,
            "aliases": list(dict.fromkeys(aliases)),
            "cover_url": cover,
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
        res = _http_post_json("https://api.vndb.org/kana/vn", payload, timeout=timeout)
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
        title_zh = ""
        aliases = []
        for t in it.get("titles") or []:
            if not isinstance(t, dict):
                continue
            tt = str(t.get("title") or "").strip()
            lang = str(t.get("lang") or "").strip().lower()
            if not tt:
                continue
            if tt not in aliases:
                aliases.append(tt)
            if not title_zh and lang in ("zh-hans", "zh", "zh-hant") and is_real_chinese_title(tt):
                title_zh = tt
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
                "title_zh": title_zh,
                "original_title": alt or title_en,
                "canonical_title": title_en or alt,
                "developer": " / ".join(devs[:2]),
                "aliases": aliases[:12],
                "cover_url": _normalize_url(img.get("url") or ""),
            }
        )
    return out


def scrape_bangumi(query: str, timeout: float = 8.0, limit: int = 6) -> list[dict]:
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
                    res = _http_post_json(v0_url, {"keyword": cand_q, "filter": {"type": [4]}}, timeout=timeout)
                    items = (res.get("data") if isinstance(res, dict) else []) or []
                if not items:
                    leg_url = urllib.parse.urlunsplit(("https", host, f"/search/subject/{urllib.parse.quote(cand_q)}", f"type=4&responseGroup=large&max_results={lim}", ""))
                    leg = _http_get_json(leg_url, timeout=min(timeout, 5.0))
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
        name_cn = raw_cn if is_real_chinese_title(raw_cn) else (name if is_real_chinese_title(name) else "")
        imgs = it.get("images") if isinstance(it.get("images"), dict) else {}
        cover = _normalize_url(imgs.get("large") or imgs.get("common") or imgs.get("medium") or "")
        aliases = list(dict.fromkeys([x for x in (name, raw_cn) if x]))
        out.append(
            {
                "source": "bangumi",
                "external_id": bid,
                "rj_code": "",
                "title_zh": name_cn,
                "original_title": name,
                "canonical_title": name or name_cn,
                "developer": "",
                "aliases": aliases,
                "cover_url": cover,
            }
        )
    return out


def scrape_steam(query: str, timeout: float = 6.0, limit: int = 5) -> list[dict]:
    """调用 Steam Store 公开搜索接口（cc=US 规避国区锁区，l=schinese 拉取官方公认简体中文译名与横版封面）。"""
    variants = _query_variants(query)
    if not variants:
        return []
    matched_q = variants[0]
    zh_items = []
    for cand_q in variants:
        enc_q = urllib.parse.quote(cand_q)
        zh_url = f"https://store.steampowered.com/api/storesearch/?term={enc_q}&l=schinese&cc=US"
        res_zh = _http_get_json(zh_url, timeout=timeout)
        zh_items = (res_zh.get("items") if isinstance(res_zh, dict) else []) or []
        if zh_items:
            matched_q = cand_q
            break
    if not zh_items:
        return []

    enc_q = urllib.parse.quote(matched_q)
    orig_lang = "japanese" if re.search(r"[\u3040-\u30ff]", matched_q) else "english"
    orig_map: dict[str, str] = {}
    try:
        orig_url = f"https://store.steampowered.com/api/storesearch/?term={enc_q}&l={orig_lang}&cc=US"
        res_orig = _http_get_json(orig_url, timeout=min(timeout, 4.0))
        for it in (res_orig.get("items") if isinstance(res_orig, dict) else []) or []:
            if isinstance(it, dict) and it.get("id"):
                orig_map[str(it["id"])] = str(it.get("name") or "").strip()
    except Exception:
        pass

    out: list[dict] = []
    for idx, it in enumerate(zh_items[: max(1, min(10, int(limit)))]):
        if not isinstance(it, dict) or not it.get("id"):
            continue
        aid = str(it["id"]).strip()
        name_sch = str(it.get("name") or "").strip()
        name_orig = orig_map.get(aid) or name_sch
        title_zh = name_sch if is_real_chinese_title(name_sch) else ""
        tiny_img = _normalize_url(it.get("tiny_image") or "")
        # 2025+ Steam 哈希路径：仅对首位候选立即解析高清 header_image，其余在下载时按需升级
        if re.search(rf"/steam/apps/{re.escape(aid)}/[0-9a-f]{{40}}/", tiny_img, re.I):
            cover = (_fetch_steam_header_image(aid, timeout=min(timeout, 4.0)) if idx == 0 else "") or tiny_img
        else:
            cover = f"https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/{aid}/header.jpg"
        aliases = list(dict.fromkeys([x for x in (name_orig, name_sch) if x]))
        out.append({
            "source": "steam", "external_id": aid, "rj_code": "", "title_zh": title_zh,
            "original_title": name_orig, "canonical_title": name_orig or name_sch,
            "developer": "", "aliases": aliases, "cover_url": cover,
        })
    return out


def _fetch_steam_header_image(app_id: str, timeout: float = 4.0) -> str:
    """通过 Steam appdetails 接口解析带哈希路径的高清 header_image（460x215）。"""
    aid = str(app_id or "").strip()
    if not aid.isdigit():
        return ""
    try:
        url = f"https://store.steampowered.com/api/appdetails?appids={aid}&l=schinese&cc=US&filters=basic"
        res = _http_get_json(url, timeout=timeout)
        entry = res.get(aid) if isinstance(res, dict) else None
        data = entry.get("data") if isinstance(entry, dict) and entry.get("success") else None
        if isinstance(data, dict):
            return _normalize_url(data.get("header_image") or data.get("capsule_image") or "")
    except Exception:
        pass
    return ""


def search_metadata(
    query: str = "", rj_code: str = "", sources: list[str] | None = None,
    catalog=None, timeout: float = 8.0, *, target_meta: dict | None = None, tiered: bool = False,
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
    if "local" in wanted and catalog is not None:
        try:
            for item in catalog.search(query=q, rj_code=rj, limit=8):
                raw_local_zh = str(item.get("title_zh", "") or "").strip()
                results.append({
                    "source": "local", "external_id": item["id"], "rj_code": item.get("rj_code", ""),
                    "title_zh": raw_local_zh if is_real_chinese_title(raw_local_zh) else "",
                    "original_title": item.get("original_title", ""), "canonical_title": item.get("canonical_title", ""),
                    "developer": item.get("developer", ""), "aliases": item.get("aliases", []), "cover_url": item.get("cover_url", ""),
                })
        except Exception as e:
            errors["local"] = str(e)

    from core.library.extra_scrapers import scrape_bing_images, scrape_booth, scrape_itchio, scrape_ymgal
    tasks = {}
    if "steam" in wanted and q:
        tasks["steam"] = lambda: scrape_steam(q, timeout=timeout)
    if "dlsite" in wanted and (rj or q):
        dl_to = max(timeout, 8.0)
        tasks["dlsite"] = (lambda: scrape_dlsite(rj, timeout=dl_to)) if rj else (lambda: search_dlsite_by_keyword(q, timeout=dl_to))
    if "ymgal" in wanted and q:
        tasks["ymgal"] = lambda: scrape_ymgal(q, timeout=min(timeout, 6.0))
    if "bangumi" in wanted and q:
        tasks["bangumi"] = lambda: scrape_bangumi(q, timeout=timeout)
    if "vndb" in wanted and q:
        tasks["vndb"] = lambda: scrape_vndb(q, timeout=timeout)
    if "booth" in wanted and q:
        tasks["booth"] = lambda: scrape_booth(q, timeout=min(timeout, 6.0))
    if "itchio" in wanted and q:
        tasks["itchio"] = lambda: scrape_itchio(q, timeout=min(timeout, 6.0))
    if "bing_img" in wanted and q:
        tasks["bing_img"] = lambda: scrape_bing_images(q, timeout=timeout)

    if tasks and tiered:
        t1 = {"steam", "ymgal", "bangumi"} | ({"dlsite"} if rj else set())
        run_source_tasks({k: v for k, v in tasks.items() if k in t1}, results, errors)
        from core.library.scrape_matcher import evaluate_scrape_candidates
        ev = evaluate_scrape_candidates(target_meta or {"name": q, "rj_code": rj}, results, has_rj=bool(rj))
        best = ev.get("best") if ev.get("status") == "matched" else None
        has_zh = is_real_chinese_title((best or {}).get("title_zh")) or is_real_chinese_title((target_meta or {}).get("title_zh"))
        if not (best and best.get("cover_url") and has_zh):
            run_source_tasks({k: v for k, v in tasks.items() if k not in t1}, results, errors)
        elif "dlsite" in tasks and "dlsite" not in t1:
            # 日文标题即使 Steam/Bangumi 已命中，也不短路 DLsite，确保有机会换用 DLsite 高清封面
            tm = target_meta or {}
            jp_txt = f"{q} {tm.get('original_title') or ''} {tm.get('name') or ''}"
            if re.search(r"[\u3040-\u30ff]", jp_txt):
                run_source_tasks({"dlsite": tasks["dlsite"]}, results, errors)
    elif tasks:
        run_source_tasks(tasks, results, errors)

    return {"results": results, "errors": errors, "query": q, "rj_code": rj}


def download_cover_to_project(proj, cover_url: str, timeout: float = 12.0, *, reject_low_quality: bool = False, cover_source: str = "") -> str:
    """安全下载远程封面图到项目目录（支持 Steam 缩略图升高清与自动质检拦截）。"""
    url = _normalize_url(cover_url)
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("封面 URL 必须为合法的 http/https 地址")
    m_tiny = re.search(r"/steam/apps/(\d+)/[^?]*capsule_(?:231x87|sm_120)", url, re.I)
    if m_tiny:
        url = _fetch_steam_header_image(m_tiny.group(1), timeout=min(timeout, 5.0)) or url
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT}, method="GET")
    try:
        raw, ctype, _ = _urlopen_read(req, timeout=timeout, max_bytes=MAX_COVER_BYTES + 1)
    except urllib.error.HTTPError as e:
        m_aid = re.search(r"/steam/apps/(\d+)/header\.jpg", url, re.I)
        alt = _fetch_steam_header_image(m_aid.group(1), timeout=min(timeout, 5.0)) if (getattr(e, "code", 0) == 404 and m_aid) else ""
        if not alt or alt == url:
            raise
        url = alt
        raw, ctype, _ = _urlopen_read(urllib.request.Request(url, headers={"User-Agent": USER_AGENT}), timeout=timeout, max_bytes=MAX_COVER_BYTES + 1)
    if len(raw) > MAX_COVER_BYTES:
        raise ValueError("远程封面体积超过 10MB 上限")
    ext = _detect_image_ext(raw, ctype, url)
    if not ext:
        raise ValueError("远程资源不是有效的图片格式")
    if reject_low_quality:
        from core.library.import_hygiene import inspect_cover_quality
        q = inspect_cover_quality(raw)
        if not q.get("usable", True):
            raise ValueError(f"远程封面质量不达标（{q.get('width')}x{q.get('height')}, {q.get('reason')}）")
    old = proj.cover_path()
    if old and os.path.isfile(old):
        try:
            os.remove(old)
        except OSError:
            pass
    fname = f"cover{ext}"
    with open(os.path.join(proj.dir, fname), "wb") as f:
        f.write(raw)
    meta_kw = {"cover": fname, "cover_is_icon": False, "cover_url_remote": url}
    if cover_source:
        meta_kw["cover_source"] = str(cover_source).strip().lower()
    proj.save_meta(**meta_kw)
    return fname
