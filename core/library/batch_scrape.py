"""C1 批量元数据刮削预览、选择性应用、保留手工字段与批量撤销。"""
from concurrent.futures import ThreadPoolExecutor, as_completed
from math import ceil
import os
import time

from core.library.batch_scrape_helpers import (
    _SCRAPE_BRACKET_NOISE_RE as _SCRAPE_BRACKET_NOISE_RE,
    _clean_scrape_query as _clean_scrape_query,
    apply_safe_meta_patch,
    compute_safe_meta_patch as compute_safe_meta_patch,
    has_display_title,
    rank_metadata_results_for_project as rank_metadata_results_for_project,
)
from core.library.batch_scrape_history import (
    BATCH_SCRAPE_HISTORY_DIR as BATCH_SCRAPE_HISTORY_DIR,
    META_FIELDS as META_FIELDS,
    _batch_record,
    _history_dir as _history_dir,
    _save_batch_history as _save_batch_history,
    _snapshot_project_meta as _snapshot_project_meta,
    batch_writer,
    list_batch_scrape_history as list_batch_scrape_history,
    undo_batch_scrape as undo_batch_scrape,
)
from core.library.catalog import get_default_catalog
from core.library.catalog_candidates import confirmed_candidate
from core.library.cover_report import cover_download_outcome, cover_lookup_outcome, cover_outcome
from core.library.cover_storage import cover_lookup_token, identity_snapshot
from core.library.http_client import count_host_requests
from core.library.metadata_scraper import download_cover_to_project, search_metadata
from core.library.project_cache import get_cache_lock
from core.library.scrape_matcher import evaluate_scrape_candidates
from core.library.title_candidates import project_title_outcome, remember_title_rows, title_report, title_revision


def auto_apply_best_online_match(proj, *, timeout: float = 5.0, cover_portrait: bool = False) -> bool:
    """无真实封面（无图或仅 EXE 图标兜底）时，后台静默检索并自动应用唯一高置信度最佳匹配。"""
    try:
        if os.environ.get("KOTODECK_DISABLE_AUTO_SCRAPE") == "1":
            return False
        from core.library.dlsite_cover_upgrader import cover_upgrade_flags
        from core.library.title_translator import _download_best_cover, fill_hidden_search_title_zh
        from .id_evidence import conflicts
        if conflicts(proj.meta):
            return False
        need_auth_cover, is_local_cover, _ = cover_upgrade_flags(proj)
        has_real_zh = has_display_title(proj.meta)
        if not need_auth_cover and has_real_zh:
            return False
        searched_meta = {**proj.meta, 'cover_portrait': cover_portrait}
        q, rj = _clean_scrape_query(searched_meta)
        if not q and not rj:
            return False
        catalog = get_default_catalog()
        agg = search_metadata(
            query=q,
            rj_code=rj,
            catalog=catalog,
            timeout=timeout,
            target_meta=searched_meta,
            include_cover_channels=bool(need_auth_cover and searched_meta.get('release_id')),
        )
        errs = agg.get("errors") if isinstance(agg.get("errors"), dict) else {}
        ev = evaluate_scrape_candidates(searched_meta, agg.get("results") or [], has_rj=bool(rj))
        remember_title_rows(proj, searched_meta, ev["candidates"])
        best = ev.get("best")
        if not best:
            if is_local_cover and not errs:
                proj.save_meta(auth_cover_checked_at=time.time())
            hidden_ok = bool(fill_hidden_search_title_zh(proj, q, timeout=min(timeout, 4.0)))
            return hidden_ok
        with get_cache_lock(proj.id):
            if identity_snapshot(proj.meta) != identity_snapshot(searched_meta):
                return False
            patch, before = apply_safe_meta_patch(proj, best, catalog=catalog, searched_meta=searched_meta, apply_cover=True, allow_upgrade_local=True)
            expected_identity = identity_snapshot(proj.meta)
        cov_ok = bool(patch["cover_url"]) and _download_best_cover(
            proj, patch["cover_url"], ev, timeout=8.0, before=before, expected_identity=expected_identity,
        )
        if not cov_ok and is_local_cover and not errs:
            proj.save_meta(auth_cover_checked_at=time.time())
        hidden_ok = bool(fill_hidden_search_title_zh(proj, q, timeout=min(timeout, 4.0))) if not has_display_title(proj.meta) else False
        catalog.record_from_project(proj)
        return bool(patch["meta_updates"] or cov_ok or hidden_ok)
    except Exception:
        return False


def _preview_timings(items, started):
    times = sorted(item['elapsed_ms'] for item in items)
    return dict(count=len(times), total_ms=round((time.perf_counter() - started) * 1000, 2),
                p50_ms=times[ceil(len(times) * .50) - 1] if times else None,
                p95_ms=times[ceil(len(times) * .95) - 1] if times else None)


def preview_batch_scrape(
    projects,
    *,
    cover_portrait: bool = False,
    only_missing: bool = True,
    apply_cover: bool = True,
    sources: list[str] | None = None,
    timeout: float = 6.0,
    progress_cb=None,
    stop_event=None,
    search_fn=None,
) -> dict:
    """只读并发预览批量刮削结果：绝不修改 meta.json、绝不下载封面。疑似冲突标为 needs_confirm。"""
    started = time.perf_counter()
    targets = []
    for p in projects:
        m = p.meta
        need_zh = not has_display_title(m)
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
        m = {**proj.meta, 'cover_portrait': cover_portrait}
        q, rj = _clean_scrape_query(m)
        pname = (m.get("title_zh") or m.get("name") or proj.id).strip()
        try:
            search_options = {"target_meta": m, 'include_cover_channels': apply_cover} if search_fn is None else {}
            agg = do_search(query=q, rj_code=rj, sources=sources, catalog=catalog, timeout=timeout, **search_options)
            errs = agg.get("errors") if isinstance(agg.get("errors"), dict) else {}
            ev = evaluate_scrape_candidates(m, agg.get("results") or [], has_rj=bool(rj))
            cover = cover_lookup_outcome(proj, agg, ev, apply_cover)
            for candidate in ev['candidates']:
                candidate['title_revision'] = title_revision(m)
                if candidate.get('cover_url'):
                    candidate['cover_lookup_token'] = cover_lookup_token(m)
            if ev["status"] == "empty":
                if errs:
                    err_summary = "；".join(f"{k}: {v}" for k, v in errs.items())
                    reason = f"未找到候选（数据源异常：{err_summary}）"
                else:
                    reason = f"未找到候选（搜索词：{q or rj or '空'}）"
                return idx, pname, errs, {
                    "project_id": proj.id, "name": pname, "status": "skipped",
                    "reason": reason, "proposed": {}, "cover_url": "",
                    "candidates": [], "conflicts": [], **cover,
                }
            if ev["status"] == "needs_confirm":
                top_reasons = (ev["candidates"][0].get("reasons") or []) if ev["candidates"] else []
                reason_txt = "；".join(top_reasons[:2]) if top_reasons else "低置信或疑似续作/开发商冲突，已转入待确认队列"
                return idx, pname, errs, {
                    "project_id": proj.id, "name": pname, "status": "needs_confirm",
                    "reason": reason_txt,
                    "proposed": {}, "cover_url": "",
                    "candidates": ev["candidates"], "conflicts": ev["conflicts"], **cover,
                }
            best = ev["best"]
            best['title_revision'] = title_revision(m)
            if best.get('cover_url'):
                best['cover_lookup_token'] = cover_lookup_token(m)
            patch = compute_safe_meta_patch(proj, best, apply_cover=apply_cover)
            if patch["meta_updates"] or patch["cover_url"]:
                return idx, pname, errs, {
                    "project_id": proj.id, "name": pname, "status": "ready",
                    "reason": "已验证为同一作品，可安全补齐缺失字段",
                    "selected": best,
                    "proposed": patch["meta_updates"],
                    "cover_url": patch["cover_url"],
                    "candidates": ev["candidates"],
                    "conflicts": ev["conflicts"], **cover,
                }
            return idx, pname, errs, {
                "project_id": proj.id, "name": pname, "status": "skipped",
                "reason": "已有手工字段或封面，无需更新",
                "proposed": {}, "cover_url": "",
                "candidates": ev["candidates"], "conflicts": ev["conflicts"], **cover,
            }
        except Exception as e:
            return idx, pname, {}, {
                "project_id": proj.id, "name": pname, "status": "failed",
                "reason": str(e), "proposed": {}, "cover_url": "",
                "candidates": [], "conflicts": [],
                **(cover_outcome('channel_unavailable', str(e)) if apply_cover else {}),
            }

    def _timed_preview(idx, proj):
        begin = time.perf_counter()
        with count_host_requests() as requests:
            result = _run_one(idx, proj)
        result[3].update(elapsed_ms=round((time.perf_counter() - begin) * 1000, 2), requests_by_host=requests)
        return result

    workers = min(4, max(1, total))
    done_cnt = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futs = []
        for idx, proj in enumerate(targets):
            if stop_event and stop_event.is_set():
                break
            futs.append(pool.submit(_timed_preview, idx, proj))
        for fut in as_completed(futs):
            idx, pname, errs, item = fut.result()
            item["title_outcome"] = project_title_outcome(
                targets[idx], item["candidates"], errs or ({"查询": item["reason"]} if item["status"] == "failed" else {}),
                conflict=item["status"] == "needs_confirm",
            )
            if item["proposed"].get("title_zh"):
                item["title_outcome"].update(status="matched", reason="已核验译名，可安全补齐")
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
        "timing": _preview_timings(items, started),
        "items": items,
        "title_report": title_report([item["title_outcome"] for item in items]),
    }


def _apply_batch_candidate(proj, candidate: dict, *, catalog, apply_cover: bool, confirmed: bool, timeout: float, download_fn=None,
                           lookup_meta=None):
    """两个批量入口共用写入和撤销快照，网络等待不占用项目锁。"""
    with get_cache_lock(proj.id):
        proj.assert_active()
        current = proj.meta
        token = candidate.get('cover_lookup_token')
        if ((lookup_meta is not None and identity_snapshot(current) != identity_snapshot(lookup_meta))
                or (token and token != cover_lookup_token(current))):
            return None, cover_outcome('needs_review', '查询期间安装或编号已改变') if apply_cover else {}
        patch, before = apply_safe_meta_patch(proj, candidate, catalog=catalog, searched_meta=lookup_meta, apply_cover=apply_cover, confirmed=confirmed)
        expected_identity = identity_snapshot(proj.meta)
        applied_at_ns = time.time_ns()
        had_cover = bool(proj.cover_path())
    updates = patch["meta_updates"]
    url = patch["cover_url"]
    added_cover = ""
    cover = cover_lookup_outcome(proj, {}, {'best': candidate}, apply_cover)
    if url:
        failures = []
        assets = [] if download_fn else candidate.get('cover_assets') or []
        # Only the verified automatic proposal carries its preview layout. A user-picked
        # alternative from the review queue keeps its explicit order.
        compare = not confirmed or 'cover_portrait' in candidate
        portrait = candidate.get('cover_portrait', (lookup_meta or {}).get('cover_portrait')) is True
        for index, asset in enumerate(assets or [candidate]):
            asset_url = asset.get('cover_url') or url
            source = str(asset.get('cover_source') or candidate.get('source') or 'online').strip().lower()
            try:
                if download_fn:
                    added_cover = download_fn(proj, asset_url, timeout=timeout)
                else:
                    added_cover = download_cover_to_project(
                        proj, asset_url, timeout=timeout, reject_low_quality=True,
                        alternatives=assets[index + 1:] if compare else (), cover_portrait=portrait,
                        cover_source=source if source and source != 'manual' else 'online', preserve_previous=True,
                        candidate=asset, expected_cover=str(before.get('cover') or ''),
                        expected_identity=expected_identity, expected_cover_revision=before.get('cover_revision') or '',
                    )
            except Exception as exc:
                # Preserve the undo record for metadata committed before downloading the cover.
                failures.append(exc)
            if added_cover:
                break
            current = proj.meta
            if current.get('cover_revision') != before.get('cover_revision') or identity_snapshot(current) != expected_identity:
                break
        cover = cover_outcome('applied') if added_cover else cover_download_outcome(proj, failures)
    if updates or added_cover:
        return _batch_record(proj, before, updates, str(added_cover or ""), applied_at_ns, had_cover), cover
    return None, cover


@batch_writer()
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
    catalog = get_default_catalog()
    updated = skipped = failed = 0
    details = []
    title_details = []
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
            searched_meta = proj.meta
            cand = confirmed_candidate(catalog, cand, searched_meta)
            record, cover = _apply_batch_candidate(
                proj, cand, catalog=catalog, apply_cover=apply_cover, confirmed=True, timeout=timeout, download_fn=download_fn, lookup_meta=searched_meta,
            )
            if record:
                undo_records.append(record)
                try:
                    catalog.record_from_project(proj)
                except Exception as exc:
                    raise ValueError(f"项目已更新，可撤销。名称库写入失败：{exc}") from exc
                updated += 1
                details.append({
                    "project_id": pid,
                    "name": proj.meta.get("title_zh") or pname,
                    "status": "updated",
                    "fields": record["applied_fields"],
                    **cover,
                })
            else:
                skipped += 1
                details.append({"project_id": pid, "name": pname, "status": "skipped", "reason": "无需更新", **cover})
            title_details.append(project_title_outcome(proj, adopted=bool(record and "title_zh" in record["applied_fields"])))
        except Exception as e:
            failed += 1
            cover = cover_outcome('needs_review', str(e)) if apply_cover else {}
            details.append({"project_id": pid, "name": pname, "status": "failed", "reason": str(e), **cover})
            title_details.append(project_title_outcome(proj, errors={"应用": str(e)}))

    batch_id = _save_batch_history(undo_records, projects_dir=projects_dir)
    return {
        "batch_id": batch_id,
        "total": len(selections or []),
        "updated": updated,
        "skipped": skipped,
        "failed": failed,
        "details": details,
        "title_report": title_report(title_details),
    }
