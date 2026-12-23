"""C1 批量元数据刮削预览、选择性应用、保留手工字段与批量撤销。"""
from concurrent.futures import ThreadPoolExecutor, as_completed
import os
import re
import time
import uuid

from core.common import load_json, save_json
from core.library.catalog import get_default_catalog
from core.library.game_inspector import is_polluted_dir_title, is_real_chinese_title
from core.library.metadata_scraper import download_cover_to_project, search_metadata
from core.library.name_parser import parse_release_name
import core.library.project as project_mod
from core.library.scrape_matcher import evaluate_scrape_candidates

from core.storage_paths import get_batch_scrape_history_dir

BATCH_SCRAPE_HISTORY_DIR = "batch_scrape_history"
META_FIELDS = ("title_zh", "original_title", "developer", "rj_code", "aliases", "cover")


def _history_dir(projects_dir: str | None = None) -> str:
    root = projects_dir or project_mod.PROJECTS_DIR
    return get_batch_scrape_history_dir(root)


def compute_safe_meta_patch(
    proj,
    candidate: dict,
    *,
    apply_cover: bool = True,
    allow_upgrade_local: bool = False,
) -> dict:
    """仅补全缺失字段，绝不覆盖用户已手工填写的非空字段；默认不覆盖本地已有封面（权威库自动升级时可显式开启）。"""
    m = proj.meta
    gdir = str(m.get("game_dir") or "").strip()
    upd: dict = {}
    cand_zh = str(candidate.get("title_zh") or "").strip()
    cur_zh = str(m.get("title_zh") or "").strip()
    has_valid_cur_zh = is_real_chinese_title(cur_zh) and not is_polluted_dir_title(cur_zh, gdir)
    if not has_valid_cur_zh and is_real_chinese_title(cand_zh) and not is_polluted_dir_title(cand_zh, gdir):
        upd["title_zh"] = cand_zh
    if not (m.get("original_title") or "").strip() and (candidate.get("original_title") or "").strip():
        upd["original_title"] = str(candidate["original_title"]).strip()
    if not (m.get("developer") or "").strip() and (candidate.get("developer") or "").strip():
        upd["developer"] = str(candidate["developer"]).strip()
    if not (m.get("rj_code") or "").strip() and (candidate.get("rj_code") or "").strip():
        upd["rj_code"] = str(candidate["rj_code"]).strip().upper()

    existing_aliases = list(m.get("aliases") or [])
    new_aliases = list(existing_aliases)
    added_alias = False
    for al in candidate.get("aliases") or []:
        s = str(al or "").strip()
        if s and s not in new_aliases:
            new_aliases.append(s)
            added_alias = True
    if added_alias:
        upd["aliases"] = new_aliases

    cover_url = ""
    has_cov = bool(proj.cover_path())
    is_manual_cover = has_cov and str(m.get("cover_source") or "").strip().lower() == "manual"
    is_local_cover = (
        has_cov and not is_manual_cover and not bool(m.get("cover_is_icon", False))
        and not str(m.get("cover_url_remote") or "").strip()
    )
    need_better_cover = (not is_manual_cover) and (
        not has_cov or bool(m.get("cover_is_icon", False)) or (allow_upgrade_local and is_local_cover)
    )
    if apply_cover and need_better_cover and (candidate.get("cover_url") or "").strip():
        cover_url = str(candidate["cover_url"]).strip()

    return {"meta_updates": upd, "cover_url": cover_url}


def rank_metadata_results_for_project(meta: dict, results: list[dict]) -> list[dict]:
    """按与当前项目的同一性得分对在线搜索候选重新排序，让精确匹配排在第一位。"""
    from core.library.scrape_matcher import classify_work_relation, extract_work_identity
    target_id = extract_work_identity(meta) if isinstance(meta, dict) else None
    rel_order = {"same": 0, "uncertain": 1, "conflict": 2}
    scored = []
    for idx, raw in enumerate(results or []):
        if not isinstance(raw, dict):
            continue
        item = dict(raw)
        if target_id and target_id.get("bases"):
            rel = classify_work_relation(target_id, extract_work_identity(item))
            item["relation"] = rel["relation"]
            item["match_score"] = rel["score"]
        else:
            item["relation"] = "uncertain"
            item["match_score"] = 50
        has_cov = 1 if (item.get("cover_url") or "").strip() else 0
        has_zh = 1 if is_real_chinese_title(item.get("title_zh") or "") else 0
        scored.append((rel_order.get(item["relation"], 9), -item["match_score"], -has_cov, -has_zh, idx, item))
    scored.sort(key=lambda x: x[:5])
    return [x[5] for x in scored]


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


def _snapshot_project_meta(proj) -> dict:
    m = proj.meta
    return {
        "title_zh": m.get("title_zh", ""),
        "original_title": m.get("original_title", ""),
        "developer": m.get("developer", ""),
        "rj_code": m.get("rj_code", ""),
        "aliases": list(m.get("aliases") or []),
        "cover": m.get("cover", ""),
    }


def _save_batch_history(records: list[dict], *, projects_dir: str | None = None) -> str:
    if not records:
        return ""
    hdir = _history_dir(projects_dir)
    os.makedirs(hdir, exist_ok=True)
    batch_id = f"scrape_{int(time.time())}_{uuid.uuid4().hex[:8]}"
    payload = {
        "batch_id": batch_id,
        "created_at": int(time.time()),
        "undone": False,
        "undone_at": 0,
        "count": len(records),
        "records": records,
    }
    save_json(os.path.join(hdir, f"{batch_id}.json"), payload)
    return batch_id


_SCRAPE_BRACKET_NOISE_RE = re.compile(
    r"[\[(（【][^\]\)）】]*(?:dl|汉化|漢化|中文|官中|机翻|精翻|无修|無修|步兵|修正|魔改|整合|完整版|正式版|体験版|体验版|pc|win|steam|patch|ver\.?\d|v\d)[^\]\)）】]*[\])）】]",
    re.I,
)


def _clean_scrape_query(meta: dict) -> tuple[str, str]:
    gdir = str(meta.get("game_dir") or "").strip()
    raw_q = ""
    for k in ("original_title", "name", "title_zh"):
        v = str(meta.get(k) or "").strip()
        if v and not is_polluted_dir_title(v, gdir):
            raw_q = v
            break
    rj = (meta.get("rj_code") or "").strip().upper()
    parsed = parse_release_name(raw_q) if raw_q else {}
    if not rj and parsed.get("rj_code"):
        rj = str(parsed["rj_code"]).upper()
    clean_q = (parsed.get("canonical_name") or raw_q).strip()
    stripped = re.sub(r"\s+", " ", _SCRAPE_BRACKET_NOISE_RE.sub(" ", clean_q)).strip()
    return (stripped or clean_q or raw_q), rj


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


def list_batch_scrape_history(*, projects_dir: str | None = None, limit: int = 20) -> list[dict]:
    """列出可撤销的批量刮削历史批次（按时间倒序）。"""
    hdir = _history_dir(projects_dir)
    if not os.path.isdir(hdir):
        return []
    rows = []
    for fn in sorted(os.listdir(hdir), reverse=True):
        if not fn.endswith(".json"):
            continue
        p = os.path.join(hdir, fn)
        try:
            data = load_json(p, {})
        except Exception:
            continue
        if not isinstance(data, dict) or not data.get("batch_id"):
            continue
        rows.append({
            "batch_id": data["batch_id"],
            "created_at": int(data.get("created_at") or 0),
            "count": int(data.get("count") or len(data.get("records") or [])),
            "undone": bool(data.get("undone", False)),
            "undone_at": int(data.get("undone_at") or 0),
        })
    rows.sort(key=lambda x: x["created_at"], reverse=True)
    return rows[:limit]


def undo_batch_scrape(batch_id: str = "", *, projects_dir: str | None = None) -> dict:
    """撤销指定（或最近一次未撤销的）批量刮削：还原各项目原有手工字段并清理新增封面。"""
    root = projects_dir or project_mod.PROJECTS_DIR
    hdir = _history_dir(root)
    target_path = ""
    if batch_id:
        safe_id = os.path.basename(batch_id.strip())
        cand = os.path.join(hdir, f"{safe_id}.json")
        if os.path.isfile(cand):
            target_path = cand
    else:
        for row in list_batch_scrape_history(projects_dir=root, limit=50):
            if not row["undone"]:
                target_path = os.path.join(hdir, f"{row['batch_id']}.json")
                break
    if not target_path or not os.path.isfile(target_path):
        raise ValueError("未找到可撤销的批量刮削记录")

    data = load_json(target_path, {})
    if data.get("undone"):
        raise ValueError(f"批次 {data.get('batch_id')} 已撤销，无需重复操作")

    restored = 0
    for rec in data.get("records") or []:
        pid = rec.get("project_id")
        before = rec.get("before")
        if not pid or not isinstance(before, dict):
            continue
        try:
            proj = project_mod.Project(pid, projects_dir=root)
        except Exception:
            continue
        added_cover = str(rec.get("added_cover") or "").strip()
        if added_cover and added_cover != before.get("cover"):
            cov_p = os.path.join(proj.dir, added_cover)
            if os.path.isfile(cov_p):
                try:
                    os.remove(cov_p)
                except OSError:
                    pass
        proj.save_meta(**{k: before.get(k) for k in META_FIELDS if k in before})
        restored += 1

    data["undone"] = True
    data["undone_at"] = int(time.time())
    save_json(target_path, data)
    return {
        "ok": True,
        "batch_id": data.get("batch_id", ""),
        "restored": restored,
    }
