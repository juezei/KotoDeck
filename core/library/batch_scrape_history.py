"""C1 批量元数据刮削撤销历史持久化、查询与无损回滚。"""
from contextlib import contextmanager
import logging
import os
import threading
import time
import uuid

from core.common import load_json, save_json
import core.library.project as project_mod
from core.library.project_cache import get_cache_lock
from core.library.project_lifecycle import ProjectConflict
from core.library.store_provenance import STORE_FIELDS
from core.library.title_candidates import TITLE_FIELDS
from core.storage_paths import get_batch_scrape_history_dir

BATCH_SCRAPE_HISTORY_DIR = "batch_scrape_history"
META_FIELDS = (
    "title_zh", "original_title", "developer", "rj_code", "steam_app_id", "external_ids", "aliases", "cover",
)
_TITLE_FIELDS = (*TITLE_FIELDS, "title_zh_revision")
_RELEASE_FIELDS = ("release_id", "release_links")
META_FIELDS += ("title_candidates", "id_sources", "confirmed_store_ids", *_RELEASE_FIELDS)
_COVER_FIELDS = ("cover", "cover_source", "cover_url_remote", "cover_is_icon", "cover_evidence")
_COVER_DEFAULTS = {"cover": "", "cover_source": "", "cover_url_remote": "", "cover_is_icon": False, "cover_evidence": {}}
_UNDO_LOCK = threading.Lock()
_active_batches = 0
_LOG = logging.getLogger(__name__)


@contextmanager
def batch_writer():
    """批次写入与历史落盘之间，撤销无法判断字段归属。仅在切换状态时持锁。"""
    global _active_batches
    with _UNDO_LOCK:
        _active_batches += 1
    try:
        yield
    finally:
        with _UNDO_LOCK:
            _active_batches -= 1


def _history_dir(projects_dir: str | None = None) -> str:
    return get_batch_scrape_history_dir(projects_dir or project_mod.PROJECTS_DIR)


@contextmanager
def purge_history_scope():
    # Undo also acquires the history lock before any project lock.
    if not _UNDO_LOCK.acquire(blocking=False):
        raise ProjectConflict("批量刮削历史正在更新，请稍后重试", "purge_history_busy")
    try:
        if _active_batches:
            raise ProjectConflict("批量刮削正在写入历史，请完成后重试", "purge_history_busy")
        yield
    finally:
        _UNDO_LOCK.release()


def remove_project_history(project_id, *, projects_dir, check_path, write_json):
    directory = check_path(_history_dir(projects_dir))
    pid = os.path.normcase(project_id)
    for history in directory.glob("scrape_*.json"):
        path = check_path(history)
        batch = load_json(path)
        records = batch.get("records") if isinstance(batch, dict) and batch.get("batch_id") == path.stem else None
        if not isinstance(records, list):
            continue
        keep = [row for row in records if not isinstance(row, dict)
                or os.path.normcase(str(row.get("project_id") or "")) != pid]
        if len(keep) != len(records):
            write_json(path, {**batch, "records": keep, "count": len(keep)})


def _snapshot_project_meta(m: dict) -> dict:
    # 检索词及其手工标记独立维护，批量刮削不写入也不回滚。
    return {key: m.get(key) for key in dict.fromkeys((*META_FIELDS, *_TITLE_FIELDS, *_COVER_FIELDS))}


def _batch_record(proj, before: dict, updates: dict, added_cover: str, applied_at_ns: int, had_cover: bool) -> dict | None:
    # 等待下载期间用户可能主动清空译名。文本快照只取本次补丁，封面按唯一文件名核对。
    original = _snapshot_project_meta(before)
    after = _snapshot_project_meta({**before, **updates})
    if added_cover:
        current = proj.meta
        if current.get("cover") == added_cover:
            after.update((key, current.get(key)) for key in _COVER_FIELDS)
        else:
            added_cover = ""
        if not had_cover:
            original.update(_COVER_DEFAULTS)
    if not updates and not added_cover:
        return None
    return {
        "project_id": proj.id,
        "before": original,
        "after": after,
        "added_cover": added_cover,
        "applied_fields": list(updates) + (["cover"] if added_cover else []),
        "applied_at_ns": applied_at_ns,
    }


def _restore_id_map(key, before, after, current, restore, protected):
    old = before.get(key) or {}
    new = after.get(key) or {}
    ids = current.get(key) or {}
    if not all(isinstance(x, dict) for x in (old, new, ids)):
        return
    restored = dict(ids)
    for source, value in new.items():
        if source in protected or old.get(source) == value or ids.get(source) != value:
            continue
        if source in old:
            restored[source] = old[source]
        else:
            restored.pop(source)
    if restored != ids:
        restore[key] = restored


def _undo_record(proj, rec: dict) -> bool:
    before = rec["before"]
    added_cover = str(rec.get("added_cover") or "")
    after = rec.get("after")
    if not isinstance(after, dict):
        # 无写后快照的旧历史只能定位仍被引用的批次新图。
        after = {"cover": added_cover}
        applied = {"cover"} if added_cover else set()
    else:
        applied = set(rec.get("applied_fields") or [])

    with get_cache_lock(proj.id):
        current = _snapshot_project_meta(proj.meta)
        restore = {}
        protected = set()
        for site, field in STORE_FIELDS.items():
            decision = (current.get("confirmed_store_ids") or {}).get(site)
            origin = (current.get("id_sources") or {}).get(field)
            if (decision != (after.get("confirmed_store_ids") or {}).get(site)
                    or ("id_sources" in applied and origin != (after.get("id_sources") or {}).get(field))):
                protected.update((site, field))
        if any(current.get(k) != after.get(k) for k in _RELEASE_FIELDS if k in after):
            protected.update(("vndb", *STORE_FIELDS, *STORE_FIELDS.values()))
        if not protected and all(k in before and k in after for k in _RELEASE_FIELDS) and (
            applied.intersection(_RELEASE_FIELDS) or (current.get("release_id") and "external_ids" in applied)
        ):
            restore.update((k, before[k]) for k in _RELEASE_FIELDS)
        for key in ("original_title", "developer", "rj_code", "steam_app_id", "aliases", "title_candidates"):
            if key not in protected and key in applied and key in before and key in after and current[key] == after[key]:
                restore[key] = before[key]
        for key in ("external_ids", "id_sources"):
            if key in applied and key in before:
                _restore_id_map(key, before, after, current, restore, protected)
        if "title_zh" in applied and "title_zh" in before and "title_zh" in after:
            # 旧 analytics 快照可能误收下载期间的手工清空。
            hand_edit = current["title_zh_kind"] == "manual" and (
                not current["title_zh"] or (not rec.get("applied_at_ns") and current["title_zh_source"] == "manual")
            )
            if not hand_edit and all(current[k] == after.get(k) for k in _TITLE_FIELDS):
                restore.update((k, before.get(k)) for k in TITLE_FIELDS)

        if (
            "cover" in applied and added_cover and "cover" in before and current["cover"] == added_cover
            and str(current["cover_source"] or "").strip().lower() != "manual"
            and all(k not in after or current[k] == after[k] for k in _COVER_FIELDS)
        ):
            old = str(before["cover"] or "")
            if old and (
                os.path.basename(old) != old or os.path.normcase(old) == os.path.normcase(added_cover)
                or not os.path.isfile(os.path.join(proj.dir, old))
            ):
                # 同一项目先检查旧图再一次性保存，补回文件后可重试整条记录。
                raise ValueError("原封面不可用，请补回原文件后重试")
            restore.update((k, before.get(k, _COVER_DEFAULTS[k])) for k in _COVER_FIELDS)
            restore["cover_revision"] = uuid.uuid4().hex
        if not restore:
            return False
        proj.save_meta(**restore)
        if "cover" in restore and os.path.basename(added_cover) == added_cover:
            try:
                os.remove(os.path.join(proj.dir, added_cover))
            except FileNotFoundError:
                pass
            except OSError as exc:
                _LOG.warning("无法清理批次封面 %s：%s", added_cover, exc)
        return True


def _save_batch_history(records: list[dict], *, projects_dir: str | None = None) -> str:
    if not records:
        return ""
    hdir = _history_dir(projects_dir)
    os.makedirs(hdir, exist_ok=True)
    created_ns = max(rec.get("applied_at_ns", 0) for rec in records) or time.time_ns()
    created = created_ns // 1_000_000_000
    batch_id = f"scrape_{created}_{uuid.uuid4().hex[:8]}"
    payload = {
        "batch_id": batch_id,
        "created_at": created,
        "created_at_ns": created_ns,
        "undone": False,
        "undone_at": 0,
        "count": len(records),
        "records": records,
    }
    save_json(os.path.join(hdir, f"{batch_id}.json"), payload)
    return batch_id


def _history_batches(root: str, *, summaries_only: bool = False) -> list[dict]:
    hdir = _history_dir(root)
    if not os.path.isdir(hdir):
        return []
    rows = []
    for filename in os.listdir(hdir):
        if not filename.endswith(".json"):
            continue
        path = os.path.join(hdir, filename)
        try:
            data = load_json(path, {})
            if not isinstance(data, dict) or data.get("batch_id") != filename[:-5]:
                continue
            if not isinstance(data.get("created_at_ns"), int):
                # 旧历史仅有秒级时间，同秒批次按落盘顺序排列，不能依赖随机 ID。
                seconds = int(data.get("created_at") or 0)
                data["created_at_ns"] = seconds * 10**9 + os.stat(path).st_mtime_ns % 10**9
            if summaries_only or data.get("undone"):
                records = data.pop("records", None)
                data["count"] = data.get("count") or len(records or [])
            rows.append(data)
        except (ValueError, TypeError, OSError) as exc:
            _LOG.warning("无法读取批量刮削历史 %s：%s", filename, exc)
    rows.sort(key=lambda row: row["created_at_ns"], reverse=True)
    return rows


def list_batch_scrape_history(*, projects_dir: str | None = None, limit: int = 20) -> list[dict]:
    """列出可撤销的批量刮削历史批次（按时间倒序）。"""
    rows = _history_batches(projects_dir or project_mod.PROJECTS_DIR, summaries_only=True)
    return [{
        "batch_id": data["batch_id"],
        "created_at": int(data.get("created_at") or 0),
        "count": int(data["count"]),
        "undone": bool(data.get("undone", False)),
        "undone_at": int(data.get("undone_at") or 0),
    } for data in rows[:limit]]


def _has_newer_changes(target: dict, batches: list[dict]) -> bool:
    """后续批次的 before 可能引用本次写入，必须先撤销后续批次。"""
    affected = {}
    for rec in target["records"]:
        if not rec.get("undone"):
            affected.setdefault(rec.get("project_id"), set()).update(rec.get("applied_fields") or ["cover"])
    for batch in batches:
        if batch is target:
            break
        if batch.get("undone"):
            continue
        for rec in batch.get("records") or []:
            fields = affected.get(rec.get("project_id"))
            if fields and not rec.get("undone") and fields.intersection(rec.get("applied_fields") or ["cover"]):
                return True
    return False


def undo_batch_scrape(batch_id: str = "", *, projects_dir: str | None = None) -> dict:
    """按逆序撤销，保留后写手工字段和失败记录，重试时跳过已恢复项目。"""
    root = projects_dir or project_mod.PROJECTS_DIR
    with _UNDO_LOCK:
        batches = _history_batches(root)
        if batch_id:
            data = next((b for b in batches if b["batch_id"] == batch_id.strip()), None)
        else:
            data = next((b for b in batches if not b.get("undone")), None)
        if not data:
            raise ValueError("未找到可撤销的批量刮削记录")
        if data.get("undone"):
            raise ValueError(f"批次 {data['batch_id']} 已撤销，无需重复操作")
        if not data.get("records"):
            raise ValueError("该批次缺少可撤销的项目记录")
        result = {"ok": False, "batch_id": data["batch_id"], "restored": 0}
        if _active_batches:
            return {**result, "reason": "批量刮削正在写入，请在任务完成后重试"}
        if _has_newer_changes(data, batches):
            return {**result, "reason": "同一项目的字段已被后续批次更新，请先撤销后续批次再重试"}

        failed = set()
        path = os.path.join(_history_dir(root), f"{data['batch_id']}.json")
        for rec in reversed(data["records"]):
            pid = rec.get("project_id")
            if rec.get("undone") or pid in failed:
                continue
            try:
                if not project_mod.project_dir_exists(pid, projects_dir=root):
                    raise ValueError("项目已移除")
                proj = project_mod.Project(pid, projects_dir=root)
                if not _undo_record(proj, rec):
                    raise ValueError("当前字段已更改，已保留最新内容")
            except Exception as exc:
                failed.add(pid)
                result["reason"] = f"{pid} 撤销未完成：{exc}"
                continue
            rec["undone"] = True
            result["restored"] += 1

        if not failed:
            data["undone"] = True
            data["undone_at"] = int(time.time())
            result["ok"] = True
        if result["restored"]:
            save_json(path, data)
        return result
