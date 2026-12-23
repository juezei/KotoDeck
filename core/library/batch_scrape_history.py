"""C1 批量元数据刮削撤销历史持久化、查询与无损回滚。"""
import os
import time
import uuid

from core.common import load_json, save_json
import core.library.project as project_mod
from core.storage_paths import get_batch_scrape_history_dir

BATCH_SCRAPE_HISTORY_DIR = "batch_scrape_history"
META_FIELDS = ("title_zh", "original_title", "developer", "rj_code", "aliases", "cover")


def _history_dir(projects_dir: str | None = None) -> str:
    root = projects_dir or project_mod.PROJECTS_DIR
    return get_batch_scrape_history_dir(root)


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
