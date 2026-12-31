"""Recover interrupted project updates only after checking every required backup."""
from contextlib import ExitStack, closing, contextmanager
import hashlib
import os
from threading import local
from pathlib import Path
import shutil
import sqlite3
import uuid

from core.common import load_json
from .project_cache import get_cache_lock
from .storage_migration import MigrationVerificationError


_state = local()


@contextmanager
def importing(proj):
    with proj.write_scope():
        path = Path(proj.dir).resolve()
        active = getattr(_state, 'active', set())
        if path in active:
            raise MigrationVerificationError('同一项目正在导入')
        recover_interrupted_journal(path)
        _state.active = active | {path}
        try:
            yield
        finally:
            _state.active = active


def digest(path):
    with open(path, 'rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _verify_sqlite(staged, dest, *, verified_hash):
    if not staged.stat().st_size:
        raise MigrationVerificationError(f'SQLite 备份为空：{dest.name}')
    with closing(sqlite3.connect(staged.as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
        if db.execute('PRAGMA integrity_check').fetchone() != ('ok',):
            raise MigrationVerificationError(f'SQLite 备份损坏：{dest.name}')
        version = db.execute('PRAGMA user_version').fetchone()[0]
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        # A fresh v0 database can have no tables yet. Only trust its recorded pre-write digest.
        if version == 0 and not tables and verified_hash:
            return
        required = set()
        if dest.name == 'cache.db':
            required = {'entries'}
            if version >= 2:
                required.add('context_entries')
        elif dest.name == 'game_catalog.db':
            required = {'catalog_games', 'catalog_aliases', 'catalog_external_ids'}
        if not required.issubset(tables):
            raise MigrationVerificationError(f'SQLite 备份缺少关键表：{dest.name}')


def _verify_snapshot(staged, dest, expected_hash):
    if expected_hash is not None and digest(staged) != expected_hash:
        raise MigrationVerificationError(f'备份校验失败：{dest.name}')
    try:
        if dest.suffix == '.db':
            _verify_sqlite(staged, dest, verified_hash=expected_hash is not None)
        elif dest.suffix == '.json':
            data = load_json(staged)
            if dest.name == 'glossary.json':
                if not isinstance(data, list) or not all(isinstance(card, dict) for card in data):
                    raise MigrationVerificationError('人设备份格式异常')
            elif not isinstance(data, dict):
                raise MigrationVerificationError(f'备份格式异常：{dest.name}')
    except (ValueError, sqlite3.DatabaseError) as exc:
        raise MigrationVerificationError(f'备份损坏：{dest.name}，保留现场') from exc


@contextmanager
def stage_restore(dest, backup, existed, expected_hash=None):
    """Verify the exact bytes to publish, including copies made for a single migration rollback."""
    if dest.is_symlink() or (dest.exists() and not dest.is_file()):
        raise MigrationVerificationError(f'恢复目标异常：{dest.name}')
    if not existed:
        if backup:
            raise MigrationVerificationError('恢复记录冲突')
        yield None
        return
    if not backup or not Path(backup).is_file() or Path(backup).is_symlink():
        raise MigrationVerificationError(f'缺少恢复备份，保留当前文件：{dest.name}')
    dest.parent.mkdir(parents=True, exist_ok=True)
    staged = dest.with_name(f'{dest.name}.restore.{uuid.uuid4().hex}')
    try:
        shutil.copy2(backup, staged)
        _verify_snapshot(staged, dest, expected_hash)
        yield staged
    finally:
        staged.unlink(missing_ok=True)


def publish_restore(dest, staged):
    # Keep WAL pages recoverable if Windows refuses to replace the main file.
    parked = []
    with ExitStack() as rollback:
        if dest.suffix == '.db':
            for suffix in ('-wal', '-shm', '-journal'):
                sidecar = dest.with_name(dest.name + suffix)
                if sidecar.is_file():
                    saved = sidecar.replace(sidecar.with_name(f'{sidecar.name}.restore.{uuid.uuid4().hex}'))
                    parked.append(saved)
                    rollback.callback(saved.replace, sidecar)
        if staged is None:
            dest.unlink(missing_ok=True)
        else:
            staged.replace(dest)
        rollback.pop_all()
    for saved in parked:
        saved.unlink()


def _journal_path(value):
    path = Path(value)
    if not path.is_absolute() or '..' in path.parts:
        raise MigrationVerificationError('恢复日志路径异常，保留现场')
    if path.resolve() == path:
        return path
    if os.name == 'nt':
        # Older journals can mix a short TEMP directory with a long project path.
        # Expand 8.3 aliases only after checking every component for reparse points.
        from .project_purge import ProjectConflict, checked_path
        try:
            return checked_path(path)
        except ProjectConflict as exc:
            raise MigrationVerificationError('恢复日志路径异常，保留现场') from exc
    raise MigrationVerificationError('恢复日志路径异常，保留现场')


def _restore_plan(root, backups, existed, hashes):
    if (not isinstance(backups, dict) or not backups or not isinstance(existed, dict)
            or backups.keys() != existed.keys()):
        raise MigrationVerificationError('恢复日志不完整，保留现场')
    if hashes is not None and (not isinstance(hashes, dict)
                               or hashes.keys() != {k for k, present in existed.items() if present}
                               or not all(isinstance(value, str) for value in hashes.values())):
        raise MigrationVerificationError('恢复日志校验信息异常，保留现场')
    plan = {}
    sources = set()
    for target, backup in backups.items():
        if not isinstance(target, str) or not isinstance(backup, str) or type(existed[target]) is not bool:
            raise MigrationVerificationError('恢复记录格式异常')
        dest = _journal_path(target)
        pack_file = (dest.parent == root / 'translation_packs' and hashes is not None
                     and dest.suffix == '.json' and (dest.name == 'registry.json' or dest.name.startswith('pack_')))
        if (dest.parent != root and not pack_file) or dest in plan:
            raise MigrationVerificationError('恢复目标与项目不匹配')
        if dest.name.lower() == '.migration_journal.json' or dest.suffix not in ('.json', '.db'):
            raise MigrationVerificationError('恢复目标异常，保留现场')
        if backup:
            src = _journal_path(backup)
            if (src.parent != dest.parent or src in sources
                    or src.name.lower() == '.migration_journal.json'):
                raise MigrationVerificationError(f'备份路径不符：{dest.name}，保留现场')
            sources.add(src)
            backup = str(src)
        plan[dest] = (backup, existed[target], hashes.get(target) if hashes is not None else None)
    if plan.keys() & sources:
        raise MigrationVerificationError('恢复目标与备份重叠，保留现场')
    return plan


def restore_all(project_dir, backups, existed, hashes=None):
    plan = _restore_plan(Path(project_dir).resolve(), backups, existed, hashes)
    # A full disk or a damaged last backup must leave even the first target untouched.
    with ExitStack() as stack:
        staged = {dest: stack.enter_context(stage_restore(dest, *args)) for dest, args in plan.items()}
        for dest, snapshot in staged.items():
            publish_restore(dest, snapshot)


def recover_interrupted_journal(project_dir):
    path = Path(project_dir).resolve() / '.migration_journal.json'
    with get_cache_lock(path.parent.name):
        if path.parent in getattr(_state, 'active', ()) or not path.exists():
            return {'recovered': False}
        try:
            data = load_json(path)
        except ValueError as exc:
            raise MigrationVerificationError('恢复日志损坏，保留现场') from exc
        if not isinstance(data, dict) or data.get('status') not in ('committed', 'in_progress'):
            raise MigrationVerificationError('无法识别恢复日志，保留现场')
        if data['status'] == 'committed':
            path.unlink()
            return {'recovered': False}
        if 'hashes' in data and data['hashes'] is None:
            raise MigrationVerificationError('恢复日志校验信息异常，保留现场')
        backups = data.get('backups')
        restore_all(path.parent, backups, data.get('existed'), data.get('hashes'))
        path.unlink()
        return {'recovered': True, 'operation': data.get('operation', 'unknown'), 'restored_files': list(backups)}
