"""Project trash state, installation reservations, and write guards."""
from contextlib import contextmanager
from dataclasses import dataclass
import logging
import os
import secrets
import threading
import time
import urllib.parse

from core.common import load_json, save_json
from .import_hygiene import resolve_meaningful_dir_name
from .merge_guard import AUTO_MERGE_TITLE_THRESHOLD, compute_title_path_similarity
from .name_parser import parse_release_name
from .project_cache import get_cache_lock
from .recovery import recover_interrupted_journal
from .storage_migration import PROJECT_META_SCHEMA_VERSION, check_json_schema_version

INSTALLATION_OWNERSHIP_LOCK = threading.RLock()
_LOG = logging.getLogger(__name__)
_ACTIVE_WRITES = {}
_PURGED_PROJECT_EPOCHS = {}


class ProjectConflict(RuntimeError):
    def __init__(self, error, code, **details):
        super().__init__(error)
        self.data = {"error": error, "code": code, **details}


def trashed_conflict(project_id, **details):
    return ProjectConflict("该安装已在回收站，请先恢复原项目", "project_in_trash",
                           trashed_project_id=project_id, **details)


def require_active(project_id, meta, generation=None):
    if meta.get("trashed_at"):
        raise trashed_conflict(project_id)
    if generation is not None and meta.get("lifecycle_generation", 0) != generation:
        raise ProjectConflict("项目已移出或恢复，请刷新后重试", "project_lifecycle_changed", project_id=project_id)


def canonical_path(path):
    return os.path.normcase(os.path.realpath(path))


def project_epoch(directory):
    return _PURGED_PROJECT_EPOCHS.get(canonical_path(directory), 0)


def invalidate_purged_project(directory):
    _PURGED_PROJECT_EPOCHS[canonical_path(directory)] = project_epoch(directory) + 1


def project_has_writes(directory):
    return bool(_ACTIVE_WRITES.get(directory))


def trash_revision(meta):
    return meta.get("trash_revision") or f"{meta.get('trashed_at', 0)}:{meta.get('lifecycle_generation', 0)}"


def require_trash_revision(record, revision):
    if not record or not record.meta.get("trashed_at") or trash_revision(record.meta) != revision:
        raise ProjectConflict("回收记录已变更，请刷新回收站后核对", "trash_record_changed")


@contextmanager
def project_write_activity(proj):
    """Keep a request active across network waits without holding the project lock."""
    with proj.write_scope():
        _ACTIVE_WRITES[proj.dir] = _ACTIVE_WRITES.get(proj.dir, 0) + 1
    try:
        yield
    finally:
        with get_cache_lock(proj.id):
            remaining = _ACTIVE_WRITES[proj.dir] - 1
            if remaining:
                _ACTIVE_WRITES[proj.dir] = remaining
            else:
                del _ACTIVE_WRITES[proj.dir]


def installation_paths(meta):
    paths = [meta.get("game_dir")]
    paths.extend(inst.get("game_dir") for inst in meta.get("installations") or [] if isinstance(inst, dict))
    return {canonical_path(path.strip()) for path in paths if isinstance(path, str) and path.strip()}


@dataclass(frozen=True)
class ProjectRecord:
    id: str
    directory: str
    meta: dict

    @property
    def paths(self):
        return installation_paths(self.meta)

    def hint(self):
        return {"id": self.id, "title": self.meta.get("name") or self.id,
                "title_zh": self.meta.get("title_zh") or "", "game_dir": self.meta.get("game_dir") or "",
                "trashed_at": self.meta["trashed_at"]}

    def cover_path(self):
        cover = self.meta.get("cover") or ""
        if not isinstance(cover, str) or not cover or os.path.basename(cover) != cover:
            return ""
        path = os.path.join(self.directory, cover)
        if os.path.isfile(path) and os.path.dirname(canonical_path(path)) == canonical_path(self.directory):
            return path
        return ""

    def summary(self):
        meta = self.meta
        cover = self.cover_path()
        keys = ("title_zh", "title_zh_kind", "title_zh_source", "original_title", "internal_title", "aliases",
                "installations", "active_installation_id", "cover_is_icon", "cover_contain", "cover_source",
                "cover_evidence", "created_at", "updated_at", "tags", "note", "favorite")
        return {**{key: meta[key] for key in keys if key in meta}, "id": self.id,
                "name": meta.get("name") or self.id, "engine": meta.get("engine") or "unknown",
                "game_dir": meta.get("game_dir") or "", "trashed_at": meta["trashed_at"],
                "trash_revision": trash_revision(meta), "purge_started": bool(meta.get("purge_started")),
                "has_cover": bool(cover), "cover": os.path.basename(cover),
                "cover_url": f"/api/projects/{urllib.parse.quote(self.id)}/trash-cover" if cover else ""}


def read_project_record(project_id, root):
    from .project import validate_project_id
    pid = validate_project_id(project_id, projects_dir=root)
    directory = os.path.realpath(os.path.join(root, pid))
    meta = load_json(os.path.join(directory, "meta.json"), {})
    if not isinstance(meta, dict) or not meta:
        return None
    saved_id = meta.get("id")
    if isinstance(saved_id, str) and os.path.normcase(saved_id) == os.path.normcase(pid):
        pid = saved_id
    return ProjectRecord(pid, directory, meta)


def iter_project_records(root, *, trashed=False):
    if not os.path.isdir(root):
        return
    for pid in sorted(os.listdir(root)):
        if pid.startswith("_"):
            continue
        try:
            record = read_project_record(pid, root)
        except (ValueError, OSError) as exc:
            _LOG.warning("无法读取项目 %s 元数据：%s", pid, exc)
            continue
        if record and bool(record.meta.get("trashed_at")) == trashed:
            yield record


def trash_records(root=None):
    from .project import PROJECTS_DIR
    return list(iter_project_records(root or PROJECTS_DIR, trashed=True))


def list_trash(query):
    query = query.strip().casefold()
    result = []
    for record in trash_records():
        m = record.meta
        values = [record.id, m.get("name"), m.get("original_title"), m.get("title_zh"), m.get("game_dir")]
        values.extend(inst.get("game_dir") for inst in m.get("installations") or [] if isinstance(inst, dict))
        values.extend(m.get("aliases") or [])
        if not query or any(query in str(value or "").casefold() for value in values):
            result.append(record.summary())
    return sorted(result, key=lambda item: item["trashed_at"], reverse=True)


def _similar_installation(record, path, engine, parsed):
    old_engine = record.meta.get("engine") or "unknown"
    return (engine in ("", "unknown", "generic") or old_engine in (engine, "unknown", "generic")) and (
        compute_title_path_similarity(path, parsed, record) >= AUTO_MERGE_TITLE_THRESHOLD
    )


class TrashInstallations:
    def __init__(self, records):
        self.records = records
        self.by_path = {}
        for record in records:
            for path in record.paths:
                self.by_path.setdefault(path, []).append(record)

    def match(self, path, engine="", *, exact_only=False):
        if not path or not self.records:
            return {}
        exact = self.by_path.get(canonical_path(path))
        if exact:
            return {"trash_match": "exact", "trash_projects": [record.hint() for record in exact]}
        if exact_only:
            return {}
        parsed = parse_release_name(resolve_meaningful_dir_name(path))
        similar = [record.hint() for record in self.records if _similar_installation(record, path, engine, parsed)]
        return {"trash_match": "similar", "trash_projects": similar} if similar else {}


def reject_reserved_installations(root, paths):
    if not paths:
        return
    for record in trash_records(root):
        if paths & record.paths:
            raise trashed_conflict(record.id, trash_match="exact", trash_projects=[record.hint()])


def trash_project(project_id, root, is_running, has_running_task):
    from core.ocr.runtime_observer import reset_runtime_ocr

    lock = get_cache_lock(project_id)
    if not lock.acquire(blocking=False):
        raise ProjectConflict("项目正在写入，请完成后再移出", "project_busy", project_id=project_id)
    try:
        with INSTALLATION_OWNERSHIP_LOCK:
            record = read_project_record(project_id, root)
            if not record:
                return None
            project_id = record.id
            meta = record.meta
            if meta.get("trashed_at"):
                return {"project_id": project_id, "trashed_at": meta["trashed_at"]}
            if project_has_writes(record.directory) or has_running_task(project_id) or is_running(project_id, meta):
                raise ProjectConflict("游戏或项目任务正在运行，请结束后再移出", "project_busy", project_id=project_id)
            if recover_interrupted_journal(record.directory)["recovered"]:
                record = read_project_record(project_id, root)
                if not record:
                    return None
                meta = record.meta
            check_json_schema_version(meta, "meta.json", PROJECT_META_SCHEMA_VERSION)
            meta["trashed_at"] = int(time.time())
            meta["trash_revision"] = secrets.token_hex(16)
            meta["lifecycle_generation"] = meta.get("lifecycle_generation", 0) + 1
            save_json(os.path.join(record.directory, "meta.json"), meta)
            reset_runtime_ocr(record.directory)
            return {"project_id": project_id, "trashed_at": meta["trashed_at"]}
    finally:
        lock.release()


def restore_project(project_id, root, *, confirm_similar=False, revision=None):
    from .project import validate_project_id
    pid = validate_project_id(project_id, projects_dir=root)
    with get_cache_lock(pid), INSTALLATION_OWNERSHIP_LOCK:
        record = read_project_record(pid, root)
        if revision is not None:
            require_trash_revision(record, revision)
        if not record or not record.meta.get("trashed_at"):
            return
        meta = record.meta
        if meta.get("purge_started"):
            raise ProjectConflict("该项目的彻底删除已开始，请在回收站完成删除", "purge_in_progress")
        paths = record.paths
        similar = []
        for other in iter_project_records(root):
            if paths & other.paths:
                raise ProjectConflict("已有项目使用这个安装路径，请先处理路径冲突", "restore_path_conflict",
                                      conflicting_project_id=other.id)
            same_work = any(meta.get(key) and meta.get(key) == other.meta.get(key)
                            for key in ("rj_code", "steam_app_id", "fingerprint"))
            path = meta.get("game_dir") or ""
            if same_work or (path and _similar_installation(other, path, meta.get("engine"), parse_release_name(
                    meta.get("original_title") or meta.get("name") or resolve_meaningful_dir_name(path)))):
                similar.append({"id": other.id, "name": other.meta.get("name") or other.id,
                                "game_dir": other.meta.get("game_dir") or ""})
        if similar and not confirm_similar:
            raise ProjectConflict("库中有疑似同一作品的其他安装，请核对后确认恢复", "restore_similar_conflict",
                                  conflicting_projects=similar)
        check_json_schema_version(meta, "meta.json", PROJECT_META_SCHEMA_VERSION)
        del meta["trashed_at"]
        meta.pop("trash_revision", None)
        save_json(os.path.join(record.directory, "meta.json"), meta)
