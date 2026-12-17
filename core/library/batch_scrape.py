"""C1 批量元数据刮削预览、选择性应用、保留手工字段与批量撤销。"""
import os
import time
import uuid

from core.common import load_json, save_json
from core.library.catalog import get_default_catalog
from core.library.metadata_scraper import download_cover_to_project, search_metadata
import core.library.project as project_mod
from core.library.scrape_matcher import evaluate_scrape_candidates

BATCH_SCRAPE_HISTORY_DIR = "_batch_scrape_history"
META_FIELDS = ("title_zh", "original_title", "developer", "rj_code", "aliases", "cover")


def _history_dir(projects_dir: str | None = None) -> str:
    root = projects_dir or project_mod.PROJECTS_DIR
    return os.path.join(root, BATCH_SCRAPE_HISTORY_DIR)


def compute_safe_meta_patch(proj, candidate: dict, *, apply_cover: bool = True) -> dict:
    """仅补全缺失字段，绝不覆盖用户已手工填写的非空字段或已有封面。"""
    m = proj.meta
    upd: dict = {}
    if not (m.get("title_zh") or "").strip() and (candidate.get("title_zh") or "").strip():
        upd["title_zh"] = str(candidate["title_zh"]).strip()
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
    if apply_cover and not proj.cover_path() and (candidate.get("cover_url") or "").strip():
        cover_url = str(candidate["cover_url"]).strip()

    return {"meta_updates": upd, "cover_url": cover_url}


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


def preview_batch_scrape(
    projects,
    *,
    only_missing: bool = True,
    apply_cover: bool = True,
    sources: list[str] | None = None,
    timeout: float = 8.0,
    progress_cb=None,
    stop_event=None,
    search_fn=None,
) -> dict:
    """只读预览批量刮削结果：绝不修改 meta.json、绝不下载封面。疑似冲突标为 needs_confirm。"""
    targets = []
    for p in projects:
        m = p.meta
        need_zh = not (m.get("title_zh") or "").strip()
        need_cov = apply_cover and not bool(p.cover_path())
        if not only_missing or need_zh or need_cov:
            targets.append(p)

    do_search = search_fn or search_metadata
    catalog = get_default_catalog()
    total = len(targets)
    ready = needs_confirm = skipped = failed = 0
    items = []

    for idx, proj in enumerate(targets, start=1):
        if stop_event and stop_event.is_set():
            break
        m = proj.meta
        q = (m.get("original_title") or m.get("name") or m.get("title_zh") or "").strip()
        rj = (m.get("rj_code") or "").strip().upper()
        pname = (m.get("title_zh") or m.get("name") or proj.id).strip()

        try:
            agg = do_search(query=q, rj_code=rj, sources=sources, catalog=catalog, timeout=timeout)
            ev = evaluate_scrape_candidates(m, agg.get("results") or [], has_rj=bool(rj))
            if ev["status"] == "empty":
                skipped += 1
                items.append({
                    "project_id": proj.id, "name": pname, "status": "skipped",
                    "reason": "未找到候选", "proposed": {}, "cover_url": "",
                    "candidates": [], "conflicts": [],
                })
            elif ev["status"] == "needs_confirm":
                needs_confirm += 1
                items.append({
                    "project_id": proj.id, "name": pname, "status": "needs_confirm",
                    "reason": "疑似续作/FD/重制版或开发商冲突，请人工确认",
                    "proposed": {}, "cover_url": "",
                    "candidates": ev["candidates"], "conflicts": ev["conflicts"],
                })
            else:
                best = ev["best"]
                patch = compute_safe_meta_patch(proj, best, apply_cover=apply_cover)
                if patch["meta_updates"] or patch["cover_url"]:
                    ready += 1
                    items.append({
                        "project_id": proj.id, "name": pname, "status": "ready",
                        "reason": "已验证为同一作品，可安全补齐缺失字段",
                        "selected": best,
                        "proposed": patch["meta_updates"],
                        "cover_url": patch["cover_url"],
                        "candidates": ev["candidates"],
                        "conflicts": ev["conflicts"],
                    })
                else:
                    skipped += 1
                    items.append({
                        "project_id": proj.id, "name": pname, "status": "skipped",
                        "reason": "已有手工字段或封面，无需更新",
                        "proposed": {}, "cover_url": "",
                        "candidates": ev["candidates"], "conflicts": ev["conflicts"],
                    })
        except Exception as e:
            failed += 1
            items.append({
                "project_id": proj.id, "name": pname, "status": "failed",
                "reason": str(e), "proposed": {}, "cover_url": "",
                "candidates": [], "conflicts": [],
            })

        if progress_cb:
            pct = int(round(idx / total * 100)) if total > 0 else 100
            progress_cb({
                "phase": "previewing", "done": idx, "total": total, "percent": pct,
                "current_name": pname, "ready": ready, "needs_confirm": needs_confirm,
                "skipped": skipped, "failed": failed,
            })

    return {
        "total": total,
        "ready": ready,
        "needs_confirm": needs_confirm,
        "skipped": skipped,
        "failed": failed,
        "cancelled": bool(stop_event and stop_event.is_set()),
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
