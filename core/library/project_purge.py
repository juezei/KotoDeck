"""Permanently remove a confirmed trash record and only its owned data."""
import json
import os
from pathlib import Path
import re
import stat
import tempfile

from core.common import load_json
from core.storage_paths import get_cache_dir, get_config_dir, get_saves_dir
from core.translation.task_queue import DEFAULT_TASK_QUEUE
from .batch_scrape_history import purge_history_scope, remove_project_history
from .collections import remove_project_from_collections
from .project_cache import get_cache_lock
from .project_lifecycle import (
    INSTALLATION_OWNERSHIP_LOCK, ProjectConflict, ProjectRecord, canonical_path,
    invalidate_purged_project, iter_project_records, project_has_writes, require_trash_revision,
)
from .work_groups import plan_group_removal
from .storage_migration import HigherVersionDataError, PROJECT_META_SCHEMA_VERSION, check_json_schema_version

_PROJECT_FILES = frozenset({
    "meta.json", "extraction_undo.json", "translation_cache.json", "glossary.json", "terms.json", "rules.json",
    "failed_items.json", "google_fallback.json", "qa_report.json",
    "images_ocr.json", "ocr_regions.json", "ocr_history.json", "quality_queue.json", "polished_keys.json",
    "prompt_runs.json", "usage_ledger.json", "name_locks.json", "name_conflicts.json", "scene_summaries.json",
    ".migration_journal.json", "cache.db", "history.db", "text_coverage.json", "runtime_records.json",
})
_PROJECT_DIR_FILES = {
    "translation_packs": re.compile(r"(?:registry|pack_[a-z0-9_-]+)\.json(?:\.bak\.[a-z0-9_-]+)?"),
    "dict_snapshots": re.compile(r"snap_\d+_[a-f0-9]{8}\.ntpack"),
    "retranslate_snapshots": re.compile(r"retrans_\d+_[a-f0-9]{8}\.ntpack"),
    "image_previews": re.compile(r"[a-f0-9]{12}\.png"),
}
_EXTRACTION_FILE = re.compile(r"(?:dialogue_contexts|ui_texts|runtime_sources|extract_audit)(?:\.inst_[a-f0-9]{8})?\.json")
_COVER_FILE = re.compile(r"cover(?:\.[a-f0-9]{32})?\.(?:jpg|jpeg|png|webp|gif|bmp|ico)")
_TRANSIENT_SUFFIX = re.compile(r"\.bak\.[a-z0-9_-]+$|\.\d+\.tmp$|-(?:wal|shm|journal)$")
_PURGE_TEMP = re.compile(r"meta\.json\.purge-[a-z0-9_]+\.tmp")
_WINDOWS_DEVICE = re.compile(r"(?:con|prn|aux|nul|com[1-9]|lpt[1-9])", re.IGNORECASE)


def _unsafe(path):
    return ProjectConflict(f"路径包含链接、重解析点或已变更：{path}。请核对路径后重试", "purge_unsafe_path")


def _windows_long_path(path, existing):
    """Expand 8.3 names without resolving junctions, including for a missing leaf."""
    import ctypes

    buffer = ctypes.create_unicode_buffer(32768)
    length = ctypes.windll.kernel32.GetLongPathNameW(str(existing), buffer, len(buffer))
    if not 0 < length < len(buffer):
        raise _unsafe(path)
    return Path(buffer.value) / path.relative_to(existing)


def checked_path(path):
    """Use the lexical path for lstat and require the same final path."""
    path = Path(os.path.abspath(path))
    existing = None
    for segment in (*reversed(path.parents), path):
        try:
            info = segment.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise _unsafe(segment)
        existing = segment
    resolved = Path(os.path.realpath(path))
    expected = path
    if os.name == "nt" and existing is not None and resolved != path:
        expected = _windows_long_path(path, existing)
    if resolved != expected:
        raise _unsafe(path)
    # Match Project.dir and the active writer registry even under a short TEMP root.
    return resolved


def validate_trash_project_id(project_id):
    from .project import PROJECT_ID_RE

    if (not PROJECT_ID_RE.fullmatch(project_id) or project_id.startswith("_")
            or _WINDOWS_DEVICE.fullmatch(project_id)):
        raise ValueError("无效的项目 ID")


def _project_paths(directory, meta, root, custom_vault):
    protected = [get_saves_dir(root), get_cache_dir(root), get_config_dir(root), Path(root) / "_saves_vault", custom_vault]
    for record in (meta, *(row.meta for row in iter_project_records(root)),
                   *(row.meta for row in iter_project_records(root, trashed=True))):
        for install in (record, *(record.get("installations") or [])):
            if isinstance(install, dict):
                protected.extend((install.get("game_dir"), install.get("exe_path")))
    target = Path(canonical_path(directory))
    for raw in protected:
        if isinstance(raw, (str, os.PathLike)) and str(raw).strip():
            path = Path(canonical_path(str(raw).strip()))
            if path.is_relative_to(target) or target.is_relative_to(path):
                raise ProjectConflict(f"项目目录与游戏、存档或共享数据路径重叠：{path}。请先将数据另存到项目目录之外",
                                      "purge_protected_path")


def _owned_entry(path, is_dir):
    name = path.name.lower()
    if is_dir:
        return name in _PROJECT_DIR_FILES
    if _PURGE_TEMP.fullmatch(name):
        return True
    base = _TRANSIENT_SUFFIX.sub("", name)
    return base in _PROJECT_FILES or _EXTRACTION_FILE.fullmatch(base) or _COVER_FILE.fullmatch(base)


def _removal_plan(directory):
    """Validate the entire tree before changing anything and remove directories bottom up."""
    plan = []
    pending = [directory]
    while pending:
        path = checked_path(pending.pop())
        info = path.lstat()
        is_dir = stat.S_ISDIR(info.st_mode)
        relative = path.relative_to(directory)
        parts = relative.parts
        unknown_root_entry = len(parts) == 1 and not _owned_entry(path, is_dir)
        folder = parts[0].lower() if len(parts) > 1 else ""
        filename_pattern = _PROJECT_DIR_FILES.get(folder)
        unknown_internal_file = filename_pattern and (len(parts) != 2 or is_dir or not filename_pattern.fullmatch(path.name.lower()))
        if unknown_root_entry or unknown_internal_file:
            raise ProjectConflict(f"项目目录中有需另存的文件或目录：{path.name}。请将其移到项目目录之外后重试",
                                  "purge_unowned_file")
        if is_dir:
            pending.extend(path.iterdir())
        elif not stat.S_ISREG(info.st_mode):
            raise _unsafe(path)
        plan.append((path, info))
    return reversed(plan)


def _unchanged(path, original):
    current = checked_path(path).lstat()
    if not os.path.samestat(current, original) or stat.S_IFMT(current.st_mode) != stat.S_IFMT(original.st_mode):
        raise _unsafe(path)
    if stat.S_ISREG(original.st_mode) and (current.st_mtime_ns, current.st_size) != (
        original.st_mtime_ns, original.st_size,
    ):
        raise _unsafe(path)


def write_checked_json(path, data, *, original=None):
    path = checked_path(path)
    original = original or path.lstat()
    parent_info = path.parent.lstat()
    temp = None
    temp_info = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=f"{path.name}.purge-", suffix=".tmp",
                                         mode="w", encoding="utf-8", delete=False) as stream:
            temp = Path(stream.name)
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
            temp_info = os.fstat(stream.fileno())
        _unchanged(path.parent, parent_info)
        _unchanged(path, original)
        _unchanged(temp, temp_info)
        temp.replace(path)
    finally:
        if temp_info is not None and temp.exists():
            _unchanged(temp.parent, parent_info)
            _unchanged(temp, temp_info)
            temp.unlink()


def _remove_project_files(directory, metadata, meta, plan):
    # Keep meta.json until the last step so partial deletions remain visible and retryable.
    identities = dict(plan)
    metadata_info = identities[metadata]
    directory_info = identities[directory]
    for path, info in plan:
        _unchanged(directory, directory_info)
        if path == directory:
            break
        _unchanged(path.parent, identities[path.parent])
        _unchanged(path, info)
        if path != metadata:
            if stat.S_ISDIR(info.st_mode):
                path.rmdir()
            else:
                path.unlink()
    # Check again before deleting metadata, including external files added during cleanup.
    if set(directory.iterdir()) != {metadata}:
        raise _unsafe(directory)
    _unchanged(metadata, metadata_info)
    metadata.unlink()
    try:
        _unchanged(directory, directory_info)
        directory.rmdir()
    except OSError:
        _unchanged(directory, directory_info)
        with metadata.open("x", encoding="utf-8") as stream:
            json.dump(meta, stream, ensure_ascii=False, indent=2)
        raise


def permanently_delete_project(project_id, root, revision, *, is_running, has_running_task,
                               save_backup_dir_scope, clear_session_refs):
    validate_trash_project_id(project_id)
    lock = get_cache_lock(project_id)
    with purge_history_scope():
        if not lock.acquire(blocking=False):
            raise ProjectConflict("项目正在写入，请完成后重试", "project_busy")
        try:
            with INSTALLATION_OWNERSHIP_LOCK, save_backup_dir_scope() as custom_vault:
                directory = checked_path(Path(root) / project_id)
                metadata = checked_path(directory / "meta.json")
                try:
                    metadata_info = metadata.lstat()
                except FileNotFoundError:
                    require_trash_revision(None, revision)
                    raise
                if not stat.S_ISREG(metadata_info.st_mode):
                    raise _unsafe(metadata)
                meta = load_json(metadata)
                _unchanged(metadata, metadata_info)
                saved_id = meta.get("id") if isinstance(meta, dict) else None
                record = ProjectRecord(project_id, str(directory), meta) if isinstance(meta, dict) and meta else None
                require_trash_revision(record, revision)
                if saved_id is not None and (not isinstance(saved_id, str) or os.path.normcase(saved_id) != os.path.normcase(project_id)):
                    raise _unsafe(directory)
                pid = saved_id or project_id
                if project_has_writes(str(directory)) or has_running_task(pid) or is_running(pid, meta):
                    raise ProjectConflict("游戏或项目任务正在运行，请结束后重试", "project_busy")
                try:
                    check_json_schema_version(meta, "meta.json", PROJECT_META_SCHEMA_VERSION)
                except HigherVersionDataError as exc:
                    raise ProjectConflict(str(exc), "trash_unsupported_version") from exc
                _project_paths(directory, meta, root, custom_vault)
                plan = list(_removal_plan(directory))
                _unchanged(metadata, metadata_info)
                group_change = plan_group_removal(root, pid, check_path=checked_path)
                if not meta.get("purge_started"):
                    meta["purge_started"] = True
                    write_checked_json(metadata, meta, original=metadata_info)
                    plan = [(path, metadata.lstat() if path == metadata else info) for path, info in plan]
                try:
                    if group_change:
                        path, data, original = group_change
                        write_checked_json(path, data, original=original)
                    paths = {"check_path": checked_path, "write_json": write_checked_json}
                    DEFAULT_TASK_QUEUE.remove_project(pid, **paths)
                    remove_project_from_collections(pid, projects_dir=root, **paths)
                    remove_project_history(pid, projects_dir=root, **paths)
                    clear_session_refs(pid)
                    _remove_project_files(directory, metadata, meta, plan)
                except ProjectConflict as exc:
                    exc.data["purge_started"] = True
                    raise
                except (OSError, ValueError) as exc:
                    raise ProjectConflict("彻底删除未完成。请检查文件权限、占用或关联记录后重试",
                                          "trash_io_error", purge_started=True) from exc
                invalidate_purged_project(directory)
        finally:
            lock.release()
