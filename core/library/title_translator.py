"""Resolve verified display names, covers and hidden search titles."""
import time

from core.common import google_translate
from core.library.batch_scrape_helpers import (
    _clean_scrape_query, apply_safe_meta_patch, has_display_title, save_missing_display_title,
)
from core.library.catalog import get_default_catalog
from core.library.cover_download import InvalidCover
from core.library.cover_report import cover_download_outcome, cover_lookup_outcome, cover_outcome, lookup_failure
from core.library.scrape_report import batch_errors, batch_timings, lookup_details, measure_project, record_adoption
from core.library.cover_storage import cover_lookup_token, cover_protected, identity_snapshot
from core.library.game_inspector import (
    extract_local_chinese_title,
    is_confirmed_local_chinese_title,
)
from core.library.metadata_scraper import search_metadata
from core.library.metadata_lookup import transient
from core.library.metadata_selection import is_anchored_store_image, verified_cover_rows
from core.library.project_cache import get_cache_lock
from core.library.scrape_matcher import evaluate_scrape_candidates
from core.library.title_candidates import (
    needs_machine_review, project_title_outcome, remember_title_rows, title_is_protected, title_report, title_revision,
)
from core.library.search_title_helper import (
    fill_hidden_search_title_zh as fill_hidden_search_title_zh,
    fill_hidden_search_titles_batch as _fill_hidden_search_titles_batch,
)
from core.translation.llm import call_llm


from core.library.dlsite_cover_upgrader import (
    cover_upgrade_flags as _cover_upgrade_flags,
    upgrade_jp_covers_from_dlsite as upgrade_jp_covers_from_dlsite,
)

def _download_best_cover(proj, primary_url: str, ev: dict, timeout: float = 8.0, *, before=None, expected_identity=None, detail=None) -> bool:
    """按三轨权威封面源优先级尝试同作品候选的高清封面，并写入显式 cover_source。"""
    from core.library.metadata_scraper import download_cover_to_project

    if not primary_url or ev.get("status") != "matched":
        return False
    current = proj.meta
    if before is None:
        before = current
    if expected_identity is None:
        expected_identity = identity_snapshot(current)
    if cover_protected(current, proj.cover_path()):
        if detail is not None:
            detail.update(cover_outcome('manual_protected'))
        return False
    if identity_snapshot(current) != expected_identity:
        if detail is not None:
            detail.update(cover_outcome('needs_review'))
        return False
    layout = {**current, 'cover_portrait': ev.get('cover_portrait', False)}
    failures = []
    rows = verified_cover_rows(layout, ev['accepted'])
    for index, row in enumerate(rows):
        try:
            published = download_cover_to_project(proj, row['cover_url'], timeout=timeout, reject_low_quality=True, cover_source=row["source"],
                                      alternatives=rows[index + 1:], cover_portrait=layout['cover_portrait'],
                                      candidate=row, expected_identity=expected_identity, expected_cover=before.get('cover') or '',
                                      expected_cover_revision=before.get('cover_revision') or '')
            if detail is not None:
                current = proj.meta
                if current.get('cover') != published:
                    detail.update(cover_outcome('needs_review', '下载完成后封面已改变'))
                    return False
                record_adoption(detail, current, ['cover'])
                detail.update(cover_outcome('applied'))
            return True
        except (ValueError, OSError) as exc:
            failures.append(exc)
            message = str(exc) or type(exc).__name__
            if cover_download_outcome(proj, [exc])['cover_status'] in ('manual_protected', 'needs_review'):
                break
            if isinstance(exc, InvalidCover):
                ev.setdefault('invalid_images', []).append(message)
            elif isinstance(exc, OSError):
                ev.setdefault('network_errors', []).append(message)
            if detail is not None:
                detail.setdefault('cover_source_errors', {})[f"{row['source']} #{index + 1}"] = message
        current = proj.meta
        if current.get('cover_revision') != before.get('cover_revision') or identity_snapshot(current) != expected_identity:
            break
    if detail is not None:
        detail.update(cover_download_outcome(proj, failures))
    return False


def _fallback_bing_cover(
    proj,
    raw_title: str,
    timeout: float = 8.0,
    *,
    searched_meta=None,
    detail=None,
) -> bool:
    """通过搜图补找已知发行编号所指向的商店主图。"""
    from core.library.extra_scrapers import scrape_bing_images
    from core.library.http_client import source_circuit
    from core.library.metadata_scraper import download_cover_to_project
    from .id_evidence import conflicts, pending_sites

    q = str(raw_title or "").strip()
    meta = proj.meta if searched_meta is None else searched_meta
    if conflicts(meta) or pending_sites(meta):
        return False
    if not q or not (meta.get("rj_code") or meta.get("steam_app_id")) or source_circuit.is_open("bing_img"):
        return False
    try:
        items = scrape_bing_images(q, timeout=min(timeout, 8.0), limit=6) or []
        source_circuit.record_success("bing_img")
    except Exception as exc:
        if detail is not None:
            message = str(exc) or type(exc).__name__
            detail.setdefault('cover_source_errors', {})['bing_img'] = message
            if detail.get('cover_status') == 'no_result':
                detail.update(cover_outcome('channel_unavailable'))
        source_circuit.record_failure("bing_img")
        return False
    for it in items:
        if not isinstance(it, dict):
            continue
        url = str(it.get("cover_url") or "").strip()
        if not url or not is_anchored_store_image(meta, url):
            continue
        if detail is not None:
            choices = detail.setdefault('cover_top3', [])
            if len(choices) < 3 and all(asset['cover_url'] != url for asset in choices):
                choices.append(dict(cover_url=url, cover_source='bing_cdn'))
        try:
            download_cover_to_project(proj, url, timeout=8.0, reject_low_quality=True, cover_source="bing_cdn",
                                      expected_identity=identity_snapshot(meta), expected_cover=meta.get('cover') or '',
                                      expected_cover_revision=meta.get('cover_revision') or '')
            return True
        except Exception as exc:
            if detail is not None:
                detail.update(cover_download_outcome(proj, [exc]))
                if detail['cover_status'] in ('manual_protected', 'needs_review'):
                    break
                detail.setdefault('cover_source_errors', {})['bing_cdn'] = str(exc) or type(exc).__name__
    return False


def _try_bing_layered(proj, raw_title: str, timeout: float = 8.0, *, searched_meta=None, detail=None) -> bool:
    """仅无图/图标/低信息量本地图允许高置信度 Bing 兜底；严禁任何 Bing 搜图覆盖正常本地图。"""
    _, _, need_general_bing = _cover_upgrade_flags(proj)
    if need_general_bing:
        return _fallback_bing_cover(proj, raw_title, timeout=timeout, searched_meta=searched_meta, detail=detail)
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
    searched_meta=None,
    detail=None,
) -> tuple[bool, bool]:
    """按 手动 > 权威库 > 正常本地图 > 高置信度Bing 优先级补齐或升级封面；返回 (updated, transient_err)。"""

    if not raw_title and not rj:
        return False, False
    need_auth, is_local_cover, _ = _cover_upgrade_flags(proj, ignore_cooldown=ignore_cooldown)
    if not need_auth:
        return False, False
    target = proj.meta if searched_meta is None else searched_meta
    try:
        agg = search_metadata(
            query=raw_title, rj_code=rj, catalog=catalog, timeout=timeout, target_meta=target, tiered=True,
            include_cover_channels=bool(target.get('release_id')),
        )
        ev = evaluate_scrape_candidates(target, agg.get("results") or [], has_rj=bool(rj))
        if detail is None:
            detail = {}
        detail.update(lookup_details(target, agg, ev, True))
        detail.update(cover_lookup_outcome(proj, agg, ev, True))
        errs = detail['cover_source_errors']
        remember_title_rows(proj, target, ev["candidates"])
        best_cand = ev.get("best")
        if ev["status"] == "needs_confirm":
            return False, transient(errs)
        if best_cand:
            with get_cache_lock(proj.id):
                if identity_snapshot(proj.meta) != identity_snapshot(target):
                    return False, False
                patch, before = apply_safe_meta_patch(proj, best_cand, catalog=catalog, searched_meta=target, apply_cover=True, allow_upgrade_local=True)
                expected = identity_snapshot(proj.meta)
            downloaded = patch["cover_url"] and _download_best_cover(
                proj, patch["cover_url"], ev, timeout=8.0, before=before, expected_identity=expected, detail=detail,
            )
            if downloaded or patch["meta_updates"]:
                catalog.record_from_project(proj)
            if downloaded:
                return True, False
        if bing_cover_fallback and _try_bing_layered(proj, raw_title, timeout=timeout, searched_meta=target, detail=detail):
            return True, False
        if is_local_cover and not errs:
            proj.save_meta(auth_cover_checked_at=time.time())
        return False, transient(errs)
    except Exception as exc:
        if detail is not None and not detail.get('adopted_cover'):
            if 'cover_source_errors' not in detail:
                detail.update(lookup_failure(proj, exc, True, cover_only=True))
                if detail['cover_status'] == 'manual_protected':
                    return False, False
            elif detail.get('cover_status') == 'ready':
                detail.update(cover_outcome('needs_review', str(exc)))
        if bing_cover_fallback and _try_bing_layered(proj, raw_title, timeout=timeout, searched_meta=target, detail=detail):
            return True, False
        return False, True


def resolve_chinese_titles(
    projects: list,
    settings_cfg: dict | None = None,
    *,
    cover_portrait: bool = False,
    force: bool = False,
    use_online_db: bool = True,
    allow_machine_translate: bool = False,
    bing_cover_fallback: bool = False,
    fill_search_title_zh: bool = False,
    timeout: float = 8.0,
) -> dict:
    """为一组项目并发补全权威中文显示标题与封面（优先级：权威库 > 权威CDN型Bing > 正常本地图 > 高置信度Bing）。"""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    started = time.perf_counter()
    details = {}
    catalog = get_default_catalog()
    updated_items: list[dict] = []
    needs_confirm_items: list[dict] = []
    skipped = 0
    covers_updated = 0
    outcomes = dict(matched=0, cover_only=0, needs_confirm=0, empty=0, network=0, invalid_image=0, error=0)
    retryable_ids: list[str] = []
    l2_queue: list[tuple[object, str, str, dict]] = []
    l1_cover_queue: list[tuple[object, str, str, dict]] = []
    pending_ai: list[tuple[object, dict]] = []
    title_details = {}

    # 1. 本地文件中的中文标题
    def _local(proj):
        nonlocal skipped
        m = proj.meta
        details[proj.id].update(project_id=proj.id, name=m.get('original_title') or m.get('name') or proj.id)
        from .id_evidence import conflicts
        details[proj.id].update(cover_lookup_outcome(proj, {}, {}, use_online_db))
        if conflicts(m):
            title_details[proj.id] = project_title_outcome(proj, conflict=True)
            skipped += 1
            outcomes['needs_confirm'] += 1
            needs_confirm_items.append(dict(project_id=proj.id, name=m.get("name"), reason=conflicts(m),
                                           status="needs_confirm", candidates=[], conflicts=[], proposed={}, cover_url=""))
            return
        gdir = str(m.get("game_dir") or "").strip()
        raw_title, rj = _clean_scrape_query(m)
        if not raw_title:
            raw_title = str(m.get("original_title") or m.get("name") or proj.id).strip()
        need_cover, _, _ = _cover_upgrade_flags(proj, ignore_cooldown=force)

        if has_display_title(m) or needs_machine_review(m):
            if use_online_db and need_cover:
                l1_cover_queue.append((proj, raw_title, rj, m))
            skipped += 1
            return

        if not m.get("internal_title") and is_confirmed_local_chinese_title(raw_title) and save_missing_display_title(
            proj, raw_title, source="local_name", kind="local", searched_meta=m,
        ):
            updated_items.append({"project_id": proj.id, "title_zh": raw_title, "source": "local_name"})
            if use_online_db and need_cover:
                l1_cover_queue.append((proj, raw_title, rj, proj.meta))
            return

        local_zh = extract_local_chinese_title(gdir, m.get("engine", ""))
        if save_missing_display_title(proj, local_zh, source="game_files", kind="local", searched_meta=m):
            catalog.record_from_project(proj)
            updated_items.append({"project_id": proj.id, "title_zh": local_zh, "source": "game_files"})
            if use_online_db and need_cover:
                l1_cover_queue.append((proj, raw_title, rj, proj.meta))
            return

        if use_online_db and (raw_title or rj):
            l2_queue.append((proj, raw_title, rj, m))
        else:
            pending_ai.append(
                (
                    proj,
                    {
                        "id": proj.id,
                        "raw_title": raw_title,
                        "developer": str(m.get("developer") or "").strip(),
                        "rj_code": rj,
                        "searched_meta": m,
                    },
                )
            )

    for proj in projects:
        with measure_project(details.setdefault(proj.id, {})):
            _local(proj)

    # 2. 并发 L2 多源公开数据库检索（限制并发避免 TLS 握手风暴，并透传可重试项目 ID）
    def _run_l2(item: tuple[object, str, str, dict]):
        proj, raw_title, rj, target = item
        target = {**target, 'cover_portrait': cover_portrait}
        try:
            agg = search_metadata(
                query=raw_title, rj_code=rj, catalog=catalog, timeout=timeout, target_meta=target, tiered=True,
                include_cover_channels=bool(target.get('release_id')) and not cover_protected(target, proj.cover_path()),
            )
            ev = evaluate_scrape_candidates(target, agg.get("results") or [], has_rj=bool(rj))
            detail = details[proj.id]
            detail.update(lookup_details(target, agg, ev, True))
            detail.update(cover_lookup_outcome(proj, agg, ev, True))
            errs = {**detail['title_source_errors'], **detail['cover_source_errors']}
            remember_title_rows(proj, target, ev["candidates"])
            title_details[proj.id] = project_title_outcome(
                proj, ev["candidates"], detail['title_source_errors'], conflict=ev["status"] == "needs_confirm",
            )
            best = ev.get("best")
            if best:
                with get_cache_lock(proj.id):
                    if identity_snapshot(proj.meta) != identity_snapshot(target):
                        raise ValueError("查询期间作品或发行版已变化，请重新搜索")
                    patch, before = apply_safe_meta_patch(proj, best, catalog=catalog, searched_meta=target, apply_cover=True, allow_upgrade_local=True)
                    expected = identity_snapshot(proj.meta)
                cov_from_auth = bool(patch["cover_url"]) and _download_best_cover(
                    proj, patch["cover_url"], ev, before=before, expected_identity=expected, detail=detail,
                )
                if ev.get('invalid_images'):
                    outcomes['invalid_image'] += len(ev['invalid_images'])
                if ev.get('network_errors'):
                    errs['cover'] = str(ev['network_errors'])
                cov_ok = cov_from_auth
                if not cov_ok and bing_cover_fallback:
                    cov_ok = _try_bing_layered(proj, raw_title, timeout=timeout, searched_meta=target, detail=detail)
                cand_zh = patch["meta_updates"].get("title_zh")
                if cand_zh:
                    record_adoption(detail, patch['meta_updates'], ['title_zh'])
                if patch["meta_updates"] or cov_from_auth:
                    catalog.record_from_project(proj)
                if cand_zh:
                    title_details[proj.id] = project_title_outcome(proj, adopted=True)
                    return ("matched", proj, raw_title, rj, cand_zh, best["title_zh_source"], cov_ok, False, None)
                if not cov_from_auth and not errs and _cover_upgrade_flags(proj, ignore_cooldown=force)[1]:
                    proj.save_meta(auth_cover_checked_at=time.time())
                return ("cover_only", proj, raw_title, rj, "", "", cov_ok, transient(errs), None)
            if ev.get("status") == "needs_confirm" and ev.get("candidates"):
                for candidate in ev['candidates']:
                    candidate.update(title_revision=title_revision(target), cover_lookup_token=cover_lookup_token(target))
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
                return ("needs_confirm", proj, raw_title, rj, "", "", False, transient(errs), nc_entry)
            cov_ok = _try_bing_layered(proj, raw_title, timeout=timeout, searched_meta=target, detail=detail) if bing_cover_fallback else False
            if not cov_ok and not errs and _cover_upgrade_flags(proj, ignore_cooldown=force)[1]:
                proj.save_meta(auth_cover_checked_at=time.time())
            return ("miss", proj, raw_title, rj, "", "", cov_ok, transient(errs), None)
        except Exception as exc:
            message = str(exc) or type(exc).__name__
            detail = details[proj.id]
            if 'title_source_errors' not in detail:
                detail.update(lookup_failure(proj, exc, True))
            elif detail.get('cover_status') == 'ready':
                detail.update(cover_outcome('needs_review', message))
            title_details[proj.id] = project_title_outcome(proj, errors={'lookup': message})
            cov_ok = _try_bing_layered(proj, raw_title, timeout=timeout, searched_meta=target, detail=detail) if bing_cover_fallback else False
            return ("error", proj, raw_title, rj, "", "", cov_ok, transient({"source": exc}), None)

    def timed_lookup(pid, fn, *args, **kwargs):
        with measure_project(details[pid]):
            return fn(*args, **kwargs)

    if l2_queue or l1_cover_queue:
        workers = min(3, max(1, len(l2_queue) + len(l1_cover_queue)))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            l2_futs = {pool.submit(timed_lookup, it[0].id, _run_l2, it): it[3] for it in l2_queue}
            cov_futs = {
                pool.submit(
                    timed_lookup, p.id, _upgrade_cover_from_online,
                    p,
                    rt,
                    rj,
                    catalog,
                    timeout,
                    bing_cover_fallback=bing_cover_fallback,
                    ignore_cooldown=force,
                    searched_meta={**m, 'cover_portrait': cover_portrait}, detail=details[p.id],
                ): p.id
                for p, rt, rj, m in l1_cover_queue
            }
            for fut in as_completed(l2_futs):
                kind, proj, raw_title, rj, cand_zh, src, cov_ok, has_err, nc_entry = fut.result()
                outcomes['network' if has_err else ('empty' if kind == 'miss' else kind)] += 1
                if cov_ok:
                    details[proj.id].update(cover_outcome('applied'))
                    covers_updated += 1
                if kind == "matched":
                    updated_items.append({"project_id": proj.id, "title_zh": cand_zh, "source": src})
                else:
                    if kind == "needs_confirm" and nc_entry:
                        needs_confirm_items.append(nc_entry)
                    if has_err and proj.id not in retryable_ids:
                        retryable_ids.append(proj.id)
                    if kind == "needs_confirm" or title_details[proj.id]["status"] == "needs_confirm":
                        continue
                    meta = proj.meta
                    if (identity_snapshot(meta) != identity_snapshot(l2_futs[fut])
                            or title_revision(meta) != title_revision(l2_futs[fut])):
                        continue
                    pending_ai.append(
                        (
                            proj,
                            {
                                "id": proj.id,
                                "raw_title": raw_title,
                                "developer": str(proj.meta.get("developer") or "").strip(),
                                "rj_code": rj,
                                "searched_meta": meta,
                            },
                        )
                    )
            for fut in as_completed(cov_futs):
                pid = cov_futs[fut]
                cov_updated, cov_err = fut.result()
                if cov_updated:
                    details[pid].update(cover_outcome('applied'))
                    covers_updated += 1
                elif cov_err and pid not in retryable_ids:
                    retryable_ids.append(pid)

    # Keep accepting the legacy machine-translation flag for older clients.
    search_titles_updated = 0
    if fill_search_title_zh and pending_ai:
        search_titles_updated = _fill_hidden_search_titles_batch(
            pending_ai,
            settings_cfg,
            timeout=min(timeout, 4.0),
            call_llm_fn=call_llm,
            google_translate_fn=google_translate,
        )

    updates = {item['project_id']: item for item in updated_items}
    for proj in projects:
        meta = proj.meta
        update = updates.get(proj.id)
        adopted = bool(update and update['title_zh'] == meta.get('title_zh') and update['source'] == meta.get('title_zh_source'))
        current = project_title_outcome(proj, adopted=adopted)
        previous = title_details.get(proj.id)
        if current["status"] != "blank" or not previous or title_is_protected(proj.meta):
            title_details[proj.id] = current
        detail = details[proj.id]
        detail['title_outcome'] = title_details[proj.id]
        if adopted and not detail.get('adopted_title'):
            record_adoption(detail, meta, ['title_zh'])
        if detail.get('cover_status') == 'applied' and not detail.get('adopted_cover') and meta.get('cover_source') == 'bing_cdn':
            record_adoption(detail, meta, ['cover'])
    return {
        'details': list(details.values()),
        'timing': batch_timings(details.values(), started),
        **batch_errors(details.values()),
        "total": len(projects),
        "updated": len(updated_items),
        "covers_updated": covers_updated,
        "search_titles_updated": search_titles_updated,
        "needs_confirm": len(needs_confirm_items),
        "needs_confirm_items": needs_confirm_items,
        "skipped": skipped,
        "failed": outcomes["error"],
        "title_report": title_report([title_details[proj.id] for proj in projects]),
        "items": updated_items,
        "retryable_ids": retryable_ids, "outcomes": outcomes,
    }
