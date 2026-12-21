"""游戏中文显示名智能补全器：
按 本地代码提取 -> 多源权威库（Steam/DLsite/Bangumi/VNDB） -> 大模型玩家圈公认译名 -> 免 Key 在线直译 四层梯队，
将生肉日文/英文游戏标题补全为大家熟知或自然好读的中文译名（原名完整保留在副标题）。
"""
import json
import re

from core.common import google_translate
from core.library.batch_scrape import _clean_scrape_query
from core.library.catalog import get_default_catalog
from core.library.game_inspector import extract_local_chinese_title, is_real_chinese_title
from core.library.metadata_scraper import search_metadata
from core.library.scrape_matcher import evaluate_scrape_candidates
from core.translation.llm import call_llm


def _has_usable_llm(cfg: dict | None) -> bool:
    if not isinstance(cfg, dict):
        return False
    key = str(cfg.get("api_key") or "").strip()
    base = str(cfg.get("api_base") or "").strip()
    protocol = str(cfg.get("protocol") or "openai").strip().lower()
    if protocol == "ollama":
        return bool(base or cfg.get("model"))
    return bool(key and "*" not in key)


def _clean_translated_title(raw: str) -> str:
    s = str(raw or "").strip().strip("《》「」『』\"' \t\r\n")
    s = re.sub(r"\s+", " ", s)
    return s[:80]


def _llm_translate_titles_batch(items: list[dict], cfg: dict) -> dict[str, str]:
    """一次请求批量请大模型给出玩家圈公认中文译名（无公认名则给出简洁信达雅中文标题）。"""
    if not items:
        return {}
    payload_lines = []
    for it in items:
        dev_hint = f"（开发商/社团：{it['developer']}）" if it.get("developer") else ""
        rj_hint = f" [{it['rj_code']}]" if it.get("rj_code") else ""
        payload_lines.append({"id": it["id"], "title": f"{it['raw_title']}{dev_hint}{rj_hint}"})

    sys_prompt = (
        "你是资深 Galgame、Steam 与 DLsite 游戏本地化命名顾问。\n"
        "请为输入的每款日文/英文游戏返回简体中文显示名称，严格遵守以下规则：\n"
        "1. 若当前接口支持联网搜索（如 Google Search），请主动检索「<游戏原名> 中文译名」，优先采用豆瓣游戏、Steam、Bangumi 或国内玩家社区普遍认可的通用中文译名（例如 Fallen / Brand New World -> 堕落 / 崭新世界，Winter Memories -> 冬日狂想曲）。\n"
        "2. 若无现成公认译名，请将日文/英文原名准确、自然、信达雅地翻译为简洁的简体中文游戏标题（例如 Self Defense Dojo -> 防身术道场）。\n"
        "3. 输出必须包含中文汉字，不得原样返回纯英文或带日文假名的字符串，不要加书名号《》，不要附加社团名或版本号。\n"
        "4. 仅输出严格的 JSON 对象，格式为 {\"<id>\": \"<中文译名>\"}，不要输出任何解释。"
    )
    user_prompt = json.dumps(payload_lines, ensure_ascii=False)
    search_cfg = {**cfg, "enable_web_search": True}
    text = call_llm(
        search_cfg,
        [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": user_prompt},
        ],
    )
    s = str(text or "").strip()
    m = re.search(r"\{[\s\S]*\}", s)
    if not m:
        return {}
    parsed = json.loads(m.group(0))
    if not isinstance(parsed, dict):
        return {}
    out: dict[str, str] = {}
    for k, v in parsed.items():
        cleaned = _clean_translated_title(str(v or ""))
        if is_real_chinese_title(cleaned):
            out[str(k)] = cleaned
    return out


_COVER_SOURCE_PRIORITY_JP = {
    "dlsite": 1,
    "steam": 2,
    "bangumi": 3,
    "vndb": 4,
    "ymgal": 5,
    "booth": 6,
    "itchio": 7,
}

_COVER_SOURCE_PRIORITY_EN = {
    "steam": 1,
    "itchio": 2,
    "vndb": 3,
    "dlsite": 4,
    "bangumi": 5,
    "ymgal": 6,
    "booth": 7,
}

_COVER_SOURCE_PRIORITY_DEFAULT = {
    "steam": 1,
    "dlsite": 2,
    "bangumi": 3,
    "vndb": 4,
    "itchio": 5,
    "ymgal": 6,
    "booth": 7,
}

_ZH_TITLE_SOURCE_PRIORITY = {
    "steam": 1,
    "dlsite": 2,
    "bangumi": 3,
    "vndb": 4,
    "ymgal": 5,
    "booth": 6,
    "itchio": 7,
}


def _select_cover_priority(meta: dict) -> dict[str, int]:
    """按语种/作品特征选择三轨权威封面源优先级（与中文标题源解耦）。"""
    rj = str(meta.get("rj_code") or "").strip()
    orig_txt = f"{meta.get('original_title') or ''} {meta.get('name') or ''}".strip()
    if rj or re.search(r"[\u3040-\u30ff]", orig_txt):
        return _COVER_SOURCE_PRIORITY_JP
    has_cjk = bool(re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", orig_txt))
    has_latin = bool(re.search(r"[A-Za-z]", orig_txt))
    if has_latin and not has_cjk:
        return _COVER_SOURCE_PRIORITY_EN
    return _COVER_SOURCE_PRIORITY_DEFAULT


def _pick_best_zh_title(ev: dict, fallback_best: dict | None = None) -> tuple[str, str]:
    """按独立中文标题源优先级，从同作品候选中选出最权威的中文译名。"""
    zh_cands: list[tuple[int, int, str, str]] = []
    for idx, c in enumerate(ev.get("candidates") or []):
        if not isinstance(c, dict) or c.get("relation") != "same":
            continue
        t = str(c.get("title_zh") or "").strip()
        if not is_real_chinese_title(t):
            continue
        src = str(c.get("source") or "").strip().lower()
        zh_cands.append((_ZH_TITLE_SOURCE_PRIORITY.get(src, 9), idx, t, src))
    if zh_cands:
        zh_cands.sort(key=lambda x: (x[0], x[1]))
        return zh_cands[0][2], zh_cands[0][3]
    if isinstance(fallback_best, dict):
        t = str(fallback_best.get("title_zh") or "").strip()
        if is_real_chinese_title(t):
            return t, str(fallback_best.get("source") or "online_db").strip().lower()
    return "", ""


def _download_best_cover(proj, primary_url: str, ev: dict, timeout: float = 8.0) -> bool:
    """按三轨权威封面源优先级尝试同作品候选的高清封面，并写入显式 cover_source。"""
    from core.library.metadata_scraper import download_cover_to_project

    m = proj.meta if isinstance(getattr(proj, "meta", None), dict) else {}
    prio = _select_cover_priority(m)

    same_cands: list[tuple[int, int, str, str]] = []
    for idx, c in enumerate(ev.get("candidates") or []):
        if isinstance(c, dict) and c.get("relation") == "same":
            u = str(c.get("cover_url") or "").strip()
            src = str(c.get("source") or "").strip().lower()
            if u:
                same_cands.append((prio.get(src, 9), idx, u, src))
    same_cands.sort(key=lambda x: (x[0], x[1]))

    best_src = str((ev.get("best") or {}).get("source") or "").strip().lower()
    pairs: list[tuple[str, str]] = []
    seen_urls: set[str] = set()
    for _, _, u, src in same_cands:
        if u not in seen_urls:
            seen_urls.add(u)
            pairs.append((u, src))
    if primary_url and primary_url not in seen_urls:
        pairs.append((primary_url, best_src))

    for u, src in pairs:
        try:
            download_cover_to_project(proj, u, timeout=timeout, reject_low_quality=True, cover_source=src)
            return True
        except Exception:
            continue
    return False


def _fallback_bing_cover(
    proj,
    raw_title: str,
    timeout: float = 8.0,
    *,
    preferred_only: bool = False,
) -> bool:
    """权威库未命中时用高置信度 Bing 搜图兜底（preferred_only=True 仅允许权威 CDN 域名且 rel>=2 覆盖正常本地图）。"""
    from core.library.extra_scrapers import scrape_bing_images
    from core.library.http_client import source_circuit
    from core.library.metadata_scraper import download_cover_to_project

    q = str(raw_title or "").strip()
    if not q or source_circuit.is_open("bing_img"):
        return False
    try:
        items = scrape_bing_images(q, timeout=min(timeout, 8.0), limit=6) or []
        source_circuit.record_success("bing_img")
    except Exception:
        source_circuit.record_failure("bing_img")
        return False
    for it in items:
        if not isinstance(it, dict):
            continue
        url = str(it.get("cover_url") or "").strip()
        if not url:
            continue
        is_pref = bool(it.get("preferred", False))
        # 无论是否权威 CDN 域名，均需完整匹配标题词元 rel >= 2
        if "relevance" in it or "preferred" in it:
            if int(it.get("relevance") or 0) < 2:
                continue
        if preferred_only and not is_pref:
            continue
        c_src = "bing_cdn" if is_pref else "bing_img"
        try:
            download_cover_to_project(proj, url, timeout=8.0, reject_low_quality=True, cover_source=c_src)
            return True
        except Exception:
            continue
    return False


def _cover_upgrade_flags(proj) -> tuple[bool, bool, bool]:
    """返回 (need_auth_cover, is_local_cover, need_general_bing)：
    权威库(same) > 权威CDN型Bing(preferred+rel>=2) > 正常本地标题图 > 高置信度Bing(补无图/图标/低信息量本地图) > EXE图标。
    """
    from core.library.import_hygiene import is_low_info_local_cover

    m = proj.meta
    cov_path = proj.cover_path()
    has_cov = bool(cov_path)
    is_icon = bool(m.get("cover_is_icon", False))
    has_remote = bool(str(m.get("cover_url_remote") or "").strip())
    is_local_cover = has_cov and (not is_icon) and (not has_remote)
    low_info_local = is_local_cover and is_low_info_local_cover(cov_path)
    need_general_bing = (not has_cov) or is_icon or low_info_local
    need_auth = (not has_cov) or is_icon or is_local_cover
    return need_auth, is_local_cover, need_general_bing


def _try_bing_layered(proj, raw_title: str, timeout: float = 8.0) -> bool:
    """按分层规则执行 Bing 兜底：正常本地图仅允许权威 CDN 型 Bing 覆盖；无图/图标/低信息量本地图允许高置信度 Bing。"""
    _, is_local_cover, need_general_bing = _cover_upgrade_flags(proj)
    if need_general_bing:
        return _fallback_bing_cover(proj, raw_title, timeout=timeout, preferred_only=False)
    if is_local_cover:
        return _fallback_bing_cover(proj, raw_title, timeout=timeout, preferred_only=True)
    return False


def _upgrade_cover_from_online(
    proj,
    raw_title: str,
    rj: str,
    catalog,
    timeout: float,
    *,
    bing_cover_fallback: bool = False,
) -> tuple[bool, bool]:
    """按 权威库 > 权威CDN型Bing > 正常本地图 > 高置信度Bing 优先级补齐或升级封面；返回 (updated, transient_err)。"""
    from core.library.batch_scrape import compute_safe_meta_patch

    if not raw_title and not rj:
        return False, False
    need_auth, _, _ = _cover_upgrade_flags(proj)
    if not need_auth:
        return False, False
    try:
        agg = search_metadata(
            query=raw_title, rj_code=rj, catalog=catalog, timeout=timeout, target_meta=proj.meta, tiered=True
        )
        errs = agg.get("errors") if isinstance(agg.get("errors"), dict) else {}
        ev = evaluate_scrape_candidates(proj.meta, agg.get("results") or [], has_rj=bool(rj))
        if ev.get("status") == "matched" and ev.get("best"):
            patch = compute_safe_meta_patch(proj, ev["best"], apply_cover=True, allow_upgrade_local=True)
            if patch["meta_updates"]:
                proj.save_meta(**patch["meta_updates"])
            if patch["cover_url"] and _download_best_cover(proj, patch["cover_url"], ev, timeout=8.0):
                catalog.record_from_project(proj)
                return True, False
        if bing_cover_fallback and _try_bing_layered(proj, raw_title, timeout=timeout):
            return True, False
        return False, bool(errs)
    except Exception:
        if bing_cover_fallback and _try_bing_layered(proj, raw_title, timeout=timeout):
            return True, False
        return False, True


def resolve_chinese_titles(
    projects: list,
    settings_cfg: dict | None = None,
    *,
    force: bool = False,
    use_online_db: bool = True,
    allow_machine_translate: bool = False,
    bing_cover_fallback: bool = False,
    timeout: float = 8.0,
) -> dict:
    """为一组项目并发补全权威中文显示标题与封面（优先级：权威库 > 权威CDN型Bing > 正常本地图 > 高置信度Bing）。"""
    from concurrent.futures import ThreadPoolExecutor, as_completed
    from core.library.batch_scrape import compute_safe_meta_patch
    from core.library.extra_scrapers import decircle_censored_jp, lookup_known_chinese_title

    catalog = get_default_catalog()
    updated_items: list[dict] = []
    skipped = 0
    covers_updated = 0
    retryable_ids: list[str] = []
    l2_queue: list[tuple[object, str, str]] = []
    l1_cover_queue: list[tuple[object, str, str]] = []
    pending_ai: list[tuple[object, dict]] = []

    # 1. 本地零耗时层（L1：本地文件提取 / 社区公认译名词典）
    for proj in projects:
        m = proj.meta
        cur_zh = str(m.get("title_zh") or "").strip()
        raw_title, rj = _clean_scrape_query(m)
        if not raw_title:
            raw_title = str(m.get("original_title") or m.get("name") or proj.id).strip()
        need_cover, _, _ = _cover_upgrade_flags(proj)

        if not force and is_real_chinese_title(cur_zh):
            if use_online_db and need_cover:
                l1_cover_queue.append((proj, raw_title, rj))
            skipped += 1
            continue

        known_zh = lookup_known_chinese_title(raw_title, m.get("original_title", ""), m.get("name", ""))
        if known_zh:
            proj.save_meta(title_zh=known_zh)
            catalog.record_from_project(proj)
            updated_items.append({"project_id": proj.id, "title_zh": known_zh, "source": "community_dict"})
            if use_online_db and need_cover:
                l1_cover_queue.append((proj, raw_title, rj))
            continue

        if is_real_chinese_title(raw_title) and not force:
            proj.save_meta(title_zh=raw_title)
            updated_items.append({"project_id": proj.id, "title_zh": raw_title, "source": "local_name"})
            if use_online_db and need_cover:
                l1_cover_queue.append((proj, raw_title, rj))
            continue

        local_zh = extract_local_chinese_title(m.get("game_dir", ""), m.get("engine", ""))
        if is_real_chinese_title(local_zh):
            proj.save_meta(title_zh=local_zh)
            catalog.record_from_project(proj)
            updated_items.append({"project_id": proj.id, "title_zh": local_zh, "source": "game_files"})
            if use_online_db and need_cover:
                l1_cover_queue.append((proj, raw_title, rj))
            continue

        if use_online_db and (raw_title or rj):
            l2_queue.append((proj, raw_title, rj))
        else:
            pending_ai.append(
                (
                    proj,
                    {
                        "id": proj.id,
                        "raw_title": raw_title,
                        "developer": str(m.get("developer") or "").strip(),
                        "rj_code": rj,
                    },
                )
            )

    # 2. 并发 L2 多源公开数据库检索（限制并发避免 TLS 握手风暴，并透传可重试项目 ID）
    def _run_l2(item: tuple[object, str, str]):
        proj, raw_title, rj = item
        try:
            agg = search_metadata(
                query=raw_title, rj_code=rj, catalog=catalog, timeout=timeout, target_meta=proj.meta, tiered=True
            )
            errs = agg.get("errors") if isinstance(agg.get("errors"), dict) else {}
            ev = evaluate_scrape_candidates(proj.meta, agg.get("results") or [], has_rj=bool(rj))
            if ev.get("status") == "matched" and ev.get("best"):
                best = ev["best"]
                patch = compute_safe_meta_patch(proj, best, apply_cover=True, allow_upgrade_local=True)
                cov_ok = False
                cov_from_auth = False
                if patch["meta_updates"]:
                    proj.save_meta(**patch["meta_updates"])
                if patch["cover_url"]:
                    cov_ok = _download_best_cover(proj, patch["cover_url"], ev, timeout=8.0)
                    cov_from_auth = cov_ok
                if not cov_ok and bing_cover_fallback:
                    cov_ok = _try_bing_layered(proj, raw_title, timeout=timeout)
                cand_zh, zh_src = _pick_best_zh_title(ev, best)
                if is_real_chinese_title(cand_zh):
                    if proj.meta.get("title_zh") != cand_zh:
                        proj.save_meta(title_zh=cand_zh)
                    if cov_from_auth or not cov_ok:
                        catalog.record_from_project(proj)
                    return ("matched", proj, raw_title, rj, cand_zh, zh_src or "online_db", cov_ok, False)
                if cov_from_auth:
                    catalog.record_from_project(proj)
                return ("cover_only", proj, raw_title, rj, "", "", cov_ok, bool(errs))
            cov_ok = _try_bing_layered(proj, raw_title, timeout=timeout) if bing_cover_fallback else False
            return ("miss", proj, raw_title, rj, "", "", cov_ok, bool(errs))
        except Exception:
            cov_ok = _try_bing_layered(proj, raw_title, timeout=timeout) if bing_cover_fallback else False
            return ("miss", proj, raw_title, rj, "", "", cov_ok, True)

    if l2_queue or l1_cover_queue:
        workers = min(3, max(1, len(l2_queue) + len(l1_cover_queue)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            l2_futs = [pool.submit(_run_l2, it) for it in l2_queue]
            cov_futs = {
                pool.submit(
                    _upgrade_cover_from_online,
                    p,
                    rt,
                    rj,
                    catalog,
                    timeout,
                    bing_cover_fallback=bing_cover_fallback,
                ): p.id
                for p, rt, rj in l1_cover_queue
            }
            for fut in as_completed(l2_futs):
                kind, proj, raw_title, rj, cand_zh, src, cov_ok, has_err = fut.result()
                if cov_ok:
                    covers_updated += 1
                if kind == "matched":
                    updated_items.append({"project_id": proj.id, "title_zh": cand_zh, "source": src})
                else:
                    if has_err and proj.id not in retryable_ids:
                        retryable_ids.append(proj.id)
                    pending_ai.append(
                        (
                            proj,
                            {
                                "id": proj.id,
                                "raw_title": raw_title,
                                "developer": str(proj.meta.get("developer") or "").strip(),
                                "rj_code": rj,
                            },
                        )
                    )
            for fut in as_completed(cov_futs):
                pid = cov_futs[fut]
                cov_updated, cov_err = fut.result()
                if cov_updated:
                    covers_updated += 1
                elif cov_err and pid not in retryable_ids:
                    retryable_ids.append(pid)

    # 3. L3/L4 机翻回退默认关闭：仅当调用方显式传 allow_machine_translate=True 时才启用
    failed = 0
    if allow_machine_translate and pending_ai:
        ai_map: dict[str, str] = {}
        if _has_usable_llm(settings_cfg):
            try:
                ai_map = _llm_translate_titles_batch([info for _, info in pending_ai], settings_cfg or {})
            except Exception:
                ai_map = {}

        gt_queue: list[tuple[object, dict]] = []
        for proj, info in pending_ai:
            zh = ai_map.get(proj.id, "")
            if is_real_chinese_title(zh):
                proj.save_meta(title_zh=zh)
                catalog.record_from_project(proj)
                updated_items.append({"project_id": proj.id, "title_zh": zh, "source": "llm"})
            else:
                gt_queue.append((proj, info))

        def _run_gt(item: tuple[object, dict]):
            proj, info = item
            try:
                gt_input = decircle_censored_jp(info["raw_title"])
                gt = _clean_translated_title(google_translate(gt_input, target="zh-CN", timeout=8))
                if is_real_chinese_title(gt):
                    return proj, gt
            except Exception:
                pass
            return proj, ""

        if gt_queue:
            with ThreadPoolExecutor(max_workers=min(6, len(gt_queue))) as pool:
                for fut in as_completed([pool.submit(_run_gt, it) for it in gt_queue]):
                    proj, gt = fut.result()
                    if is_real_chinese_title(gt):
                        proj.save_meta(title_zh=gt)
                        updated_items.append({"project_id": proj.id, "title_zh": gt, "source": "google_fallback"})
                    else:
                        failed += 1

    return {
        "total": len(projects),
        "updated": len(updated_items),
        "covers_updated": covers_updated,
        "skipped": skipped,
        "failed": failed,
        "items": updated_items,
        "retryable_ids": retryable_ids,
    }


def upgrade_jp_covers_from_dlsite(
    projects: list,
    *,
    timeout: float = 10.0,
    cooldown_seconds: float = 7 * 86400,
    force: bool = False,
) -> dict:
    """二次升级通道：先用 Steam/Bangumi/Bing 快速兜底展示，随后对日文/RJ 作品补充查询 DLsite，命中精确 same 匹配即无感换用 DLsite 高清封面（跳过手动封面，并对未命中项做 7 天冷却）。"""
    import time
    from core.library.metadata_scraper import download_cover_to_project, scrape_dlsite, search_dlsite_by_keyword

    catalog = get_default_catalog()
    checked = 0
    upgraded = 0
    skipped_manual = 0
    skipped_cooldown = 0
    upgraded_ids: list[str] = []
    now_ts = time.time()

    for proj in projects:
        m = proj.meta if isinstance(getattr(proj, "meta", None), dict) else {}
        cur_src = str(m.get("cover_source") or "").strip().lower()
        if cur_src == "manual":
            skipped_manual += 1
            continue
        if cur_src == "dlsite":
            continue
        if not force and cooldown_seconds > 0:
            try:
                last_checked = float(m.get("dlsite_upgrade_checked_at") or 0.0)
            except (TypeError, ValueError):
                last_checked = 0.0
            if last_checked > 0 and (now_ts - last_checked) < cooldown_seconds:
                skipped_cooldown += 1
                continue
        raw_title, rj = _clean_scrape_query(m)
        if not raw_title:
            raw_title = str(m.get("original_title") or m.get("name") or "").strip()
        jp_txt = f"{raw_title} {m.get('original_title') or ''} {m.get('name') or ''}"
        is_jp = bool(rj) or bool(re.search(r"[\u3040-\u30ff]", jp_txt))
        if not is_jp:
            continue
        checked += 1
        try:
            dl_items = scrape_dlsite(rj, timeout=timeout) if rj else search_dlsite_by_keyword(raw_title, timeout=timeout)
        except Exception:
            proj.save_meta(dlsite_upgrade_checked_at=now_ts)
            continue
        if not dl_items:
            proj.save_meta(dlsite_upgrade_checked_at=now_ts)
            continue
        ev = evaluate_scrape_candidates(m, dl_items, has_rj=bool(rj))
        best_dl = None
        for c in ev.get("candidates") or []:
            if isinstance(c, dict) and c.get("source") == "dlsite" and c.get("relation") == "same" and c.get("cover_url"):
                best_dl = c
                break
        if not best_dl:
            proj.save_meta(dlsite_upgrade_checked_at=now_ts)
            continue
        try:
            download_cover_to_project(proj, str(best_dl["cover_url"]), timeout=timeout, reject_low_quality=True, cover_source="dlsite")
            updates = {"dlsite_upgrade_checked_at": now_ts}
            rj_new = str(best_dl.get("rj_code") or "").strip().upper()
            if rj_new and not str(m.get("rj_code") or "").strip():
                updates["rj_code"] = rj_new
            if not is_real_chinese_title(str(m.get("title_zh") or "")):
                t_zh = str(best_dl.get("title_zh") or "").strip()
                if is_real_chinese_title(t_zh):
                    updates["title_zh"] = t_zh
            proj.save_meta(**updates)
            catalog.record_from_project(proj)
            upgraded += 1
            upgraded_ids.append(proj.id)
        except Exception:
            proj.save_meta(dlsite_upgrade_checked_at=now_ts)
            continue

    return {
        "checked": checked,
        "upgraded": upgraded,
        "skipped_manual": skipped_manual,
        "skipped_cooldown": skipped_cooldown,
        "upgraded_ids": upgraded_ids,
    }
