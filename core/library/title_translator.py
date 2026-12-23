"""游戏中文显示名智能补全器：
按 本地代码提取 -> 多源权威库（Steam/DLsite/Bangumi/VNDB） -> 大模型玩家圈公认译名 -> 免 Key 在线直译 四层梯队，
将生肉日文/英文游戏标题补全为大家熟知或自然好读的中文译名（原名完整保留在副标题）。
"""
import json
import re
import time

from core.common import google_translate
from core.library.batch_scrape import _clean_scrape_query
from core.library.catalog import get_default_catalog
from core.library.game_inspector import (
    extract_local_chinese_title,
    is_confirmed_local_chinese_title,
    is_polluted_dir_title,
    is_real_chinese_title,
)
from core.library.http_client import source_circuit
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


from core.library.dlsite_cover_upgrader import (
    cover_upgrade_flags as _cover_upgrade_flags,
    pick_best_zh_title as _pick_best_zh_title,
    select_cover_priority as _select_cover_priority,
    upgrade_jp_covers_from_dlsite as upgrade_jp_covers_from_dlsite,
)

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
        # 需满足 relevance >= 2（短单词元已在 extra_scrapers 限权为 rel<=1），严防陌生/缩写游戏名错配封面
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



def _try_bing_layered(proj, raw_title: str, timeout: float = 8.0) -> bool:
    """仅无图/图标/低信息量本地图允许高置信度 Bing 兜底；严禁任何 Bing 搜图覆盖正常本地图。"""
    _, _, need_general_bing = _cover_upgrade_flags(proj)
    if need_general_bing:
        return _fallback_bing_cover(proj, raw_title, timeout=timeout, preferred_only=False)
    return False


def _upgrade_cover_from_online(
    proj,
    raw_title: str,
    rj: str,
    catalog,
    timeout: float,
    *,
    bing_cover_fallback: bool = False,
    ignore_cooldown: bool = False,
) -> tuple[bool, bool]:
    """按 手动 > 权威库 > 正常本地图 > 高置信度Bing 优先级补齐或升级封面；返回 (updated, transient_err)。"""
    from core.library.batch_scrape import compute_safe_meta_patch

    if not raw_title and not rj:
        return False, False
    need_auth, is_local_cover, _ = _cover_upgrade_flags(proj, ignore_cooldown=ignore_cooldown)
    if not need_auth:
        return False, False
    try:
        agg = search_metadata(
            query=raw_title, rj_code=rj, catalog=catalog, timeout=timeout, target_meta=proj.meta, tiered=True
        )
        errs = agg.get("errors") if isinstance(agg.get("errors"), dict) else {}
        ev = evaluate_scrape_candidates(proj.meta, agg.get("results") or [], has_rj=bool(rj))
        best_cand = ev.get("best")
        top_score = int((ev.get("candidates") or [{}])[0].get("score") or 0)
        if ev.get("status") == "matched" and best_cand and (rj or top_score >= 80):
            patch = compute_safe_meta_patch(proj, best_cand, apply_cover=True, allow_upgrade_local=True)
            if patch["meta_updates"]:
                proj.save_meta(**patch["meta_updates"])
            if patch["cover_url"] and _download_best_cover(proj, patch["cover_url"], ev, timeout=8.0):
                catalog.record_from_project(proj)
                return True, False
        if bing_cover_fallback and _try_bing_layered(proj, raw_title, timeout=timeout):
            return True, False
        if is_local_cover and not errs:
            proj.save_meta(auth_cover_checked_at=time.time())
        return False, bool(errs)
    except Exception:
        if bing_cover_fallback and _try_bing_layered(proj, raw_title, timeout=timeout):
            return True, False
        return False, True


def fill_hidden_search_title_zh(proj, raw_title: str, *, timeout: float = 4.0) -> str:
    """为无权威中文译名的作品生成隐藏式 Google 翻译检索名（写入 search_title_zh，绝不展示、不入词库）。"""
    from core.library.extra_scrapers import decircle_censored_jp

    m = proj.meta if isinstance(getattr(proj, "meta", None), dict) else {}
    gdir = str(m.get("game_dir") or "").strip()
    if is_real_chinese_title(m.get("title_zh") or ""):
        return ""
    cur_hidden = str(m.get("search_title_zh") or "").strip()
    if is_real_chinese_title(cur_hidden) and not is_polluted_dir_title(cur_hidden, gdir):
        return ""
    q = str(raw_title or m.get("original_title") or m.get("name") or "").strip()
    if not q or source_circuit.is_open("google_translate"):
        return ""
    try:
        gt = _clean_translated_title(google_translate(decircle_censored_jp(q), target="zh-CN", timeout=timeout))
        source_circuit.record_success("google_translate")
        if is_real_chinese_title(gt) and not is_polluted_dir_title(gt, gdir):
            proj.save_meta(search_title_zh=gt)
            return gt
    except Exception:
        source_circuit.record_failure("google_translate")
    return ""


def resolve_chinese_titles(
    projects: list,
    settings_cfg: dict | None = None,
    *,
    force: bool = False,
    use_online_db: bool = True,
    allow_machine_translate: bool = False,
    bing_cover_fallback: bool = False,
    fill_search_title_zh: bool = False,
    timeout: float = 8.0,
) -> dict:
    """为一组项目并发补全权威中文显示标题与封面（优先级：权威库 > 权威CDN型Bing > 正常本地图 > 高置信度Bing）。"""
    from concurrent.futures import ThreadPoolExecutor, as_completed
    from core.library.batch_scrape import compute_safe_meta_patch
    from core.library.extra_scrapers import decircle_censored_jp, lookup_known_chinese_title

    catalog = get_default_catalog()
    updated_items: list[dict] = []
    needs_confirm_items: list[dict] = []
    skipped = 0
    covers_updated = 0
    retryable_ids: list[str] = []
    l2_queue: list[tuple[object, str, str]] = []
    l1_cover_queue: list[tuple[object, str, str]] = []
    pending_ai: list[tuple[object, dict]] = []

    # 1. 本地零耗时层（L1：本地文件提取 / 社区公认译名词典）
    for proj in projects:
        m = proj.meta
        gdir = str(m.get("game_dir") or "").strip()
        cur_zh = str(m.get("title_zh") or "").strip()
        if cur_zh and is_polluted_dir_title(cur_zh, gdir):
            proj.save_meta(title_zh="")
            cur_zh = ""
        raw_title, rj = _clean_scrape_query(m)
        if not raw_title:
            raw_title = str(m.get("original_title") or m.get("name") or proj.id).strip()
        need_cover, _, _ = _cover_upgrade_flags(proj, ignore_cooldown=force)

        if not force and is_real_chinese_title(cur_zh):
            if use_online_db and need_cover:
                l1_cover_queue.append((proj, raw_title, rj))
            skipped += 1
            continue

        known_zh = lookup_known_chinese_title(raw_title, m.get("original_title", ""), m.get("name", ""))
        if known_zh and not is_polluted_dir_title(known_zh, gdir):
            proj.save_meta(title_zh=known_zh)
            catalog.record_from_project(proj)
            updated_items.append({"project_id": proj.id, "title_zh": known_zh, "source": "community_dict"})
            if use_online_db and need_cover:
                l1_cover_queue.append((proj, raw_title, rj))
            continue

        if is_confirmed_local_chinese_title(raw_title) and not is_polluted_dir_title(raw_title, gdir) and not force:
            proj.save_meta(title_zh=raw_title)
            updated_items.append({"project_id": proj.id, "title_zh": raw_title, "source": "local_name"})
            if use_online_db and need_cover:
                l1_cover_queue.append((proj, raw_title, rj))
            continue

        local_zh = extract_local_chinese_title(gdir, m.get("engine", ""))
        if is_real_chinese_title(local_zh) and not is_polluted_dir_title(local_zh, gdir):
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
            best = ev.get("best")
            top_score = int((ev.get("candidates") or [{}])[0].get("score") or 0)
            if ev.get("status") == "matched" and best and (rj or top_score >= 80):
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
                gdir = str(proj.meta.get("game_dir") or "").strip()
                if is_real_chinese_title(cand_zh) and not is_polluted_dir_title(cand_zh, gdir):
                    if proj.meta.get("title_zh") != cand_zh:
                        proj.save_meta(title_zh=cand_zh)
                    if cov_from_auth or not cov_ok:
                        catalog.record_from_project(proj)
                    return ("matched", proj, raw_title, rj, cand_zh, zh_src or "online_db", cov_ok, False, None)
                if cov_from_auth:
                    catalog.record_from_project(proj)
                elif not errs and _cover_upgrade_flags(proj, ignore_cooldown=force)[1]:
                    proj.save_meta(auth_cover_checked_at=time.time())
                return ("cover_only", proj, raw_title, rj, "", "", cov_ok, bool(errs), None)
            if ev.get("status") == "needs_confirm" and ev.get("candidates"):
                top_reasons = (ev["candidates"][0].get("reasons") or []) if ev["candidates"] else []
                nc_entry = {
                    "project_id": proj.id,
                    "name": (proj.meta.get("name") or raw_title or proj.id).strip(),
                    "status": "needs_confirm",
                    "reason": "；".join(top_reasons[:2]) if top_reasons else "低置信度或疑似冲突，请人工确认",
                    "proposed": {},
                    "cover_url": "",
                    "candidates": ev["candidates"],
                    "conflicts": ev.get("conflicts") or [],
                }
                return ("needs_confirm", proj, raw_title, rj, "", "", False, bool(errs), nc_entry)
            cov_ok = _try_bing_layered(proj, raw_title, timeout=timeout) if bing_cover_fallback else False
            if not cov_ok and not errs and _cover_upgrade_flags(proj, ignore_cooldown=force)[1]:
                proj.save_meta(auth_cover_checked_at=time.time())
            return ("miss", proj, raw_title, rj, "", "", cov_ok, bool(errs), None)
        except Exception:
            cov_ok = _try_bing_layered(proj, raw_title, timeout=timeout) if bing_cover_fallback else False
            return ("miss", proj, raw_title, rj, "", "", cov_ok, True, None)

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
                    ignore_cooldown=force,
                ): p.id
                for p, rt, rj in l1_cover_queue
            }
            for fut in as_completed(l2_futs):
                kind, proj, raw_title, rj, cand_zh, src, cov_ok, has_err, nc_entry = fut.result()
                if cov_ok:
                    covers_updated += 1
                if kind == "matched":
                    updated_items.append({"project_id": proj.id, "title_zh": cand_zh, "source": src})
                else:
                    if kind == "needs_confirm" and nc_entry:
                        needs_confirm_items.append(nc_entry)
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

    # 3. L3/L4 机翻回退默认关闭；关闭时按需生成隐藏式 search_title_zh 专供中文检索（绝不展示）
    failed = 0
    search_titles_updated = 0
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
    elif fill_search_title_zh and pending_ai:
        hidden_jobs = [(p, info["raw_title"]) for p, info in pending_ai if not is_real_chinese_title(p.meta.get("search_title_zh") or "")]
        if hidden_jobs:
            with ThreadPoolExecutor(max_workers=min(4, len(hidden_jobs))) as pool:
                for fut in as_completed([pool.submit(fill_hidden_search_title_zh, p, rt, timeout=min(timeout, 4.0)) for p, rt in hidden_jobs]):
                    if fut.result():
                        search_titles_updated += 1

    return {
        "total": len(projects),
        "updated": len(updated_items),
        "covers_updated": covers_updated,
        "search_titles_updated": search_titles_updated,
        "needs_confirm": len(needs_confirm_items),
        "needs_confirm_items": needs_confirm_items,
        "skipped": skipped,
        "failed": failed,
        "items": updated_items,
        "retryable_ids": retryable_ids,
    }

