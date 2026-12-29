"""Read-only installation audit followed by an explicit, reversible metadata migration."""
import copy
import hashlib
import json
import os
import re
import threading
import uuid
from pathlib import Path

from core.common import load_json, save_json
from .chinese_localization import FIELD, active_installation, classify, verified_official
from .project_cache import get_cache_lock
from .storage_migration import (
    PROJECT_META_SCHEMA_VERSION,
    HigherVersionDataError,
    check_json_schema_version,
    normalize_project_meta,
)

_FIELDS = ("installations", "translation_mode", "active_installation_id")
_JOURNALS = ".chinese-localization-migrations"
_LOCK = threading.RLock()
_isjunction = getattr(os.path, "isjunction", lambda _path: False)


def _root(projects_dir):
    from . import project
    return Path(projects_dir or project.PROJECTS_DIR)


def _kind(localization):
    if not localization or localization.get("has_chinese") is None:
        return "unassessed"
    if localization.get("has_chinese") is False:
        return "not_detected"
    return localization.get("source") or "unknown"


def _read(path):
    with path.open(encoding="utf-8-sig") as stream:
        meta = json.load(stream)
    if not isinstance(meta, dict) or not meta:
        raise ValueError("meta.json 不是有效的项目记录")
    check_json_schema_version(meta, "meta.json", PROJECT_META_SCHEMA_VERSION)
    return meta


def _fields(meta):
    return {key: meta[key] for key in _FIELDS if key in meta}


def _plan(projects_dir):
    from .project import validate_project_id

    root = _root(projects_dir)
    items, changes, errors = [], {}, []
    for path in sorted(root.glob("*/meta.json")):
        pid = path.parent.name
        if pid.startswith("."):
            continue
        try:
            validate_project_id(pid, projects_dir=str(root))
            if path.is_symlink() or _isjunction(path):
                raise ValueError("项目记录指向外部路径")
            raw = _read(path)
            if raw.get("trashed_at") or raw.get("deleted_at"):
                continue
            meta = normalize_project_meta(copy.deepcopy(raw))
            old_mode = raw.get("translation_mode") or "auto"
            active = active_installation(meta)
            installation_rows = []
            for inst in meta.get("installations") or []:
                before = inst.get(FIELD)
                after = classify(inst, previous=inst, refresh=True)
                installation_rows.append({
                    "installation_id": inst["id"], "game_dir": inst["game_dir"],
                    "before": before, "after": after, "before_category": _kind(before),
                    "after_category": _kind(after), "is_active": inst is active,
                })
                inst[FIELD] = after
            if old_mode == "official_zh":
                meta["translation_mode"] = "auto"
            delta = _fields(meta)
            if delta != _fields(raw):
                changes[pid] = {"before": _fields(raw), "after": delta}
            items.append({
                "project_id": pid, "name": raw.get("name") or pid, "legacy_mode": old_mode,
                "legacy_reason": raw.get("chinese_detect_reason", ""),
                "needs_review": old_mode == "official_zh" or any(
                    i["after_category"] in ("unknown", "unassessed") for i in installation_rows
                ),
                "installations": installation_rows,
                "default_automation": not verified_official(active.get(FIELD, {})),
                "has_changes": pid in changes,
            })
        except (OSError, TypeError, ValueError, KeyError, HigherVersionDataError) as exc:
            errors.append({"project_id": pid, "reason": str(exc)})
    token_payload = json.dumps([items, changes, errors], sort_keys=True, ensure_ascii=False).encode()
    report = {
        "preview_token": hashlib.sha256(token_payload).hexdigest(),
        "projects": items, "errors": errors, "project_count": len(items),
        "legacy_official_count": sum(i["legacy_mode"] == "official_zh" for i in items),
        "changed_count": len(changes),
        "review_project_ids": [i["project_id"] for i in items if i["needs_review"]],
    }
    return report, changes


def preview(projects_dir=None):
    """Read raw metadata and installations without constructing Project or writing files."""
    return _plan(projects_dir)[0]


def _transition(projects_dir, migration_id, entries, source, destination):
    from .project import validate_project_id

    root = _root(projects_dir)
    results = []
    for pid, fields in entries.items():
        try:
            validate_project_id(pid, projects_dir=str(root))
            path = root / pid / "meta.json"
            with get_cache_lock(pid):
                if path.is_symlink() or _isjunction(path):
                    raise ValueError("项目记录指向外部路径")
                meta = _read(path)
                if meta.get("trashed_at") or meta.get("deleted_at"):
                    raise ValueError("项目已在回收站")
                if path.with_name(".migration_journal.json").exists():
                    raise ValueError("项目存在待恢复的写入，请先打开该项目")
                current = _fields(meta)
                if current == fields[destination]:
                    results.append({"project_id": pid, "status": "unchanged"})
                    continue
                if current != fields[source]:
                    raise ValueError("安装或语言记录已改变，请单独复核")
                # Remove fields missing in the target snapshot while retaining unrelated edits.
                for key in _FIELDS:
                    meta.pop(key, None)
                meta.update(fields[destination])
                save_json(path, meta)
                results.append({"project_id": pid, "status": "updated"})
        except (OSError, ValueError, HigherVersionDataError) as exc:
            results.append({"project_id": pid, "status": "conflict", "reason": str(exc)})
    return {"migration_id": migration_id, "items": results,
            "updated": sum(i["status"] == "updated" for i in results),
            "conflicts": sum(i["status"] == "conflict" for i in results)}


def _journal(projects_dir, migration_id):
    if not re.fullmatch(r"[a-f0-9]{32}", migration_id):
        raise ValueError("无效的迁移记录 ID")
    root = _root(projects_dir)
    folder = root / _JOURNALS
    path = folder / (migration_id + ".json")
    if (folder.is_symlink() or _isjunction(folder) or path.is_symlink()
            or (folder.exists() and folder.resolve().parent != root.resolve())):
        raise ValueError("迁移记录路径不可用")
    return path


def apply(preview_token, projects_dir=None):
    with _LOCK:
        report, entries = _plan(projects_dir)
        if not preview_token or preview_token != report["preview_token"]:
            raise ValueError("迁移预览已过期，请重新预览")
        migration_id = uuid.uuid4().hex
        path = _journal(projects_dir, migration_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        save_json(path, {"projects": entries})
        return _transition(projects_dir, migration_id, entries, "before", "after")


def rollback(migration_id, projects_dir=None):
    with _LOCK:
        path = _journal(projects_dir, migration_id)
        record = load_json(path, {})
        if "projects" not in record:
            raise ValueError("找不到迁移记录")
        return _transition(projects_dir, migration_id, record["projects"], "after", "before")
