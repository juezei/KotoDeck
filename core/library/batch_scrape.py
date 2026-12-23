"""C1 批量元数据刮削预览、选择性应用、保留手工字段与批量撤销。"""
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
import time

from core.library.batch_scrape_helpers import (
    _SCRAPE_BRACKET_NOISE_RE as _SCRAPE_BRACKET_NOISE_RE,
    _clean_scrape_query as _clean_scrape_query,
    compute_safe_meta_patch as compute_safe_meta_patch,
    rank_metadata_results_for_project as rank_metadata_results_for_project,
)
from core.library.batch_scrape_history import (
    BATCH_SCRAPE_HISTORY_DIR as BATCH_SCRAPE_HISTORY_DIR,
    META_FIELDS as META_FIELDS,
    _history_dir as _history_dir,
    _save_batch_history as _save_batch_history,
    _snapshot_project_meta as _snapshot_project_meta,
    list_batch_scrape_history as list_batch_scrape_history,
    undo_batch_scrape as undo_batch_scrape,
)
from core.library.catalog import get_default_catalog
from core.library.game_inspector import is_polluted_dir_title, is_real_chinese_title
from core.library.metadata_scraper import download_cover_to_project, search_metadata
from core.library.scrape_matcher import evaluate_scrape_candidates


def auto_apply_best_online_match(proj, *, timeout: float = 5.0) -> bool:
    """无真实封面（无图或仅 EXE 图标兜底）时，后台静默检索并自动应用唯一高置信度最佳匹配。"""
    try:
        if os.environ.get("KOTODECK_DISABLE_AUTO_SCRAPE") == "1":
            return False
        from core.library.extra_scrapers import lookup_known_chinese_title
        known_zh = lookup_known_chinese_title(
            proj.meta.get("original_title", ""),
            proj.meta.get("name", ""),
        )
        known_updated = False
        if known_zh and proj.meta.get("title_zh") != known_zh and not is_real_chinese_title(proj.meta.get("title_zh") or ""):
            proj.save_meta(title_zh=known_zh)
            known_updated = True
        from core.library.dlsite_cover_upgrader import cover_upgrade_flags, pick_best_zh_title
        from core.library.title_translator import _download_best_cover, fill_hidden_search_title_zh
        need_auth_cover, is_local_cover, _ = cover_upgrade_flags(proj)
        has_real_zh = bool(known_zh) or is_real_chinese_title(proj.meta.get("title_zh") or "")
        if not need_auth_cover and has_real_zh:
            return known_updated
        q, rj = _clean_scrape_query(proj.meta)
        if not q and not rj:
            return known_updated
        catalog = get_default_catalog()
        agg = search_metadata(
            query=q,
            rj_code=rj,
            catalog=catalog,
            timeout=timeout,
            target_meta=proj.meta if proj.meta.get("steam_app_id") else None,
        )
        errs = agg.get("errors") if isinstance(agg.get("errors"), dict) else {}
        ev = evaluate_scrape_candidates(proj.meta, agg.get("results") or [], has_rj=bool(rj))
        best = ev.get("best")
        top_score = int((ev.get("candidates") or [{}])[0].get("score") or 0)
        if ev.get("status") != "matched" or not best or (not rj and top_score < 80):
            if is_local_cover and not errs:
                proj.save_meta(auth_cover_checked_at=time.time())
            hidden_ok = bool(fill_hidden_search_title_zh(proj, q, timeout=min(timeout, 4.0)))
            return bool(known_updated or hidden_ok)
        patch = compute_safe_meta_patch(proj, best, apply_cover=True, allow_upgrade_local=True)
        cand_zh, _ = pick_best_zh_title(ev, best)
        if cand_zh and not is_real_chinese_title(proj.meta.get("title_zh") or "") and not is_polluted_dir_title(cand_zh, str(proj.meta.get("game_dir") or "")):
            patch["meta_updates"]["title_zh"] = cand_zh
        if patch["meta_updates"]:
            proj.save_meta(**patch["meta_updates"])
        cov_ok = bool(patch["cover_url"]) and _download_best_cover(proj, patch["cover_url"], ev, timeout=8.0)
        if not cov_ok and is_local_cover and not errs:
            proj.save_meta(auth_cover_checked_at=time.time())
        hidden_ok = bool(fill_hidden_search_title_zh(proj, q, timeout=min(timeout, 4.0))) if not is_real_chinese_title(proj.meta.get("title_zh") or "") else False
        catalog.record_from_project(proj)
        return bool(known_updated or patch["meta_updates"] or cov_ok or hidden_ok)
    except Exception:
        return False


def preview_batch_scrape(
    projects,
    *,
    only_missing: bool = True,
    apply_cover: bool = True,
    sources: list[str] | None = None,
    timeout: float = 6.0,
    progress_cb=None,
    stop_event=None,
    search_fn=None,
) -> dict:
    """只读并发预览批量刮削结果：绝不修改 meta.json、绝不下载封面。疑似冲突标为 needs_confirm。"""
    targets = []
    for p in projects:
        m = p.meta
        need_zh = not is_real_chinese_title(m.get("title_zh") or "")
        need_cov = apply_cover and (not bool(p.cover_path()) or bool(m.get("cover_is_icon", False)))
        if not only_missing or need_zh or need_cov:
            targets.append(p)

    do_search = search_fn or search_metadata
    catalog = get_default_catalog()
    total = len(targets)
    ready = needs_confirm = skipped = failed = 0
    source_errors: dict[str, str] = {}
    ordered_items: list[dict | None] = [None] * total

    def _run_one(idx: int, proj):
        m = proj.meta
        q, rj = _clean_scrape_query(m)
        pname = (m.get("title_zh") or m.get("name") or proj.id).strip()
        try:
            agg = do_search(query=q, rj_code=rj, sources=sources, catalog=catalog, timeout=timeout)
            errs = agg.get("errors") if isinstance(agg.get("errors"), dict) else {}
            ev = evaluate_scrape_candidates(m, agg.get("results") or [], has_rj=bool(rj))
            if ev["status"] == "empty":
                if errs:
                    err_summary = "；".join(f"{k}: {v}" for k, v in errs.items())
                    reason = f"未找到候选（数据源异常：{err_summary}）"
                else:
                    reason = f"未找到候选（搜索词：{q or rj or '空'}）"
                return idx, pname, errs, {
                    "project_id": proj.id, "name": pname, "status": "skipped",
                    "reason": reason, "proposed": {}, "cover_url": "",
                    "candidates": [], "conflicts": [],
                }
            if ev["status"] == "needs_confirm":
                top_reasons = (ev["candidates"][0].get("reasons") or []) if ev["candidates"] else []
                reason_txt = "；".join(top_reasons[:2]) if top_reasons else "低置信或疑似续作/开发商冲突，已转入待确认队列"
                return idx, pname, errs, {
                    "project_id": proj.id, "name": pname, "status": "needs_confirm",
                    "reason": reason_txt,
                    "proposed": {}, "cover_url": "",
                    "candidates": ev["candidates"], "conflicts": ev["conflicts"],
                }
            best = ev["best"]
            patch = compute_safe_meta_patch(proj, best, apply_cover=apply_cover)
            if patch["meta_updates"] or patch["cover_url"]:
                return idx, pname, errs, {
                    "project_id": proj.id, "name": pname, "status": "ready",
                    "reason": "已验证为同一作品，可安全补齐缺失字段",
                    "selected": best,
                    "proposed": patch["meta_updates"],
                    "cover_url": patch["cover_url"],
                    "candidates": ev["candidates"],
                    "conflicts": ev["conflicts"],
                }
            return idx, pname, errs, {
                "project_id": proj.id, "name": pname, "status": "skipped",
                "reason": "已有手工字段或封面，无需更新",
                "proposed": {}, "cover_url": "",
                "candidates": ev["candidates"], "conflicts": ev["conflicts"],
            }
        except Exception as e:
            return idx, pname, {}, {
                "project_id": proj.id, "name": pname, "status": "failed",
                "reason": str(e), "proposed": {}, "cover_url": "",
                "candidates": [], "conflicts": [],
            }

    workers = min(4, max(1, total))
    done_cnt = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = []
        for idx, proj in enumerate(targets):
            if stop_event and stop_event.is_set():
                break
            futs.append(pool.submit(_run_one, idx, proj))
        for fut in as_completed(futs):
            idx, pname, errs, item = fut.result()
            ordered_items[idx] = item
            for sk, sv in (errs or {}).items():
                source_errors.setdefault(sk, str(sv))
            st = item["status"]
            if st == "ready":
                ready += 1
            elif st == "needs_confirm":
                needs_confirm += 1
            elif st == "failed":
                failed += 1
            else:
                skipped += 1
            done_cnt += 1
            if progress_cb:
                pct = int(round(done_cnt / total * 100)) if total > 0 else 100
                progress_cb({
                    "phase": "previewing", "done": done_cnt, "total": total, "percent": pct,
                    "current_name": pname, "ready": ready, "needs_confirm": needs_confirm,
                    "skipped": skipped, "failed": failed,
                })

    items = [it for it in ordered_items if it is not None]
    return {
        "total": total,
        "ready": ready,
        "needs_confirm": needs_confirm,
        "skipped": skipped,
        "failed": failed,
        "cancelled": bool(stop_event and stop_event.is_set()),
        "source_errors": source_errors,
        "items": items,
    }


def apply_batch_scrape_plan(
    projects_by_id: dict,
    selections: list[dict],
    *,
    apply_cover: bool = True,
    timeout: float = 8.0,
    download_fn=None,
    projects_dir: str | None = None,
) -> dict:
    """应用用户预览/确认后的批量刮削方案，严格保留手工字段并记录可撤销批次快照。"""
    do_dl = download_fn or download_cover_to_project
    catalog = get_default_catalog()
    updated = skipped = failed = 0
    details = []
    undo_records = []

    for sel in selections or []:
        if not isinstance(sel, dict):
            continue
        pid = str(sel.get("project_id") or "").strip()
        cand = sel.get("candidate") if isinstance(sel.get("candidate"), dict) else sel.get("selected")
        proj = projects_by_id.get(pid)
        if not proj or not isinstance(cand, dict):
            skipped += 1
            continue

        pname = (proj.meta.get("title_zh") or proj.meta.get("name") or proj.id).strip()
        try:
            patch = compute_safe_meta_patch(proj, cand, apply_cover=apply_cover)
            upd = patch["meta_updates"]
            cov_url = patch["cover_url"]
            if not upd and not cov_url:
                skipped += 1
                details.append({"project_id": pid, "name": pname, "status": "skipped", "reason": "已有手工字段或封面，无需更新"})
                continue

            before = _snapshot_project_meta(proj)
            if upd:
                proj.save_meta(**upd)
            added_cover = ""
            if cov_url:
                try:
                    added_cover = str(do_dl(proj, cov_url, timeout=timeout) or "")
                except Exception:
                    added_cover = ""

            if upd or added_cover:
                updated += 1
                undo_records.append({
                    "project_id": pid,
                    "before": before,
                    "added_cover": added_cover,
                    "applied_fields": list(upd.keys()) + (["cover"] if added_cover else []),
                })
                try:
                    catalog.record_from_project(proj)
                except Exception:
                    pass
                details.append({
                    "project_id": pid,
                    "name": proj.meta.get("title_zh") or pname,
                    "status": "updated",
                    "fields": list(upd.keys()) + (["cover"] if added_cover else []),
                })
            else:
                skipped += 1
                details.append({"project_id": pid, "name": pname, "status": "skipped", "reason": "封面下载失败且无文本变更"})
        except Exception as e:
            failed += 1
            details.append({"project_id": pid, "name": pname, "status": "failed", "reason": str(e)})

    batch_id = _save_batch_history(undo_records, projects_dir=projects_dir)
    return {
        "batch_id": batch_id,
        "total": len(selections or []),
        "updated": updated,
        "skipped": skipped,
        "failed": failed,
        "details": details,
    }
