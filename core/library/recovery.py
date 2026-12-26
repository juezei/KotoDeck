"""Recover interrupted project updates only after checking every required backup."""
from contextlib import closing, contextmanager
import hashlib
from threading import local
from pathlib import Path
import sqlite3

from core.common import load_json
from .project_cache import get_cache_lock
from .storage_migration import MigrationVerificationError, restore_file_from_backup


_state = local()


@contextmanager
def importing(proj):
    with get_cache_lock(proj.id):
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


def restore_all(project_dir, backups, existed, hashes=None):
    root = Path(project_dir).resolve()
    if not backups or backups.keys() != existed.keys() or not isinstance(hashes, (dict, type(None))):
        raise MigrationVerificationError('恢复日志不完整，保留现场')
    plan = []
    for target, backup in backups.items():
        dest = Path(target)
        parent = dest.resolve().parent
        # 译文包事务只允许访问项目直属包目录内的登记表和包文件。
        pack_file = (parent == root / 'translation_packs' and hashes is not None
                     and dest.suffix == '.json' and (dest.name == 'registry.json' or dest.name.startswith('pack_')))
        if (parent != root and not pack_file) or type(existed[target]) is not bool:
            raise MigrationVerificationError('恢复目标与项目不匹配')
        if not existed[target]:
            if backup:
                raise MigrationVerificationError('恢复记录冲突')
        else:
            src = Path(backup)
            if not src.is_file() or src.resolve().parent != parent or src.resolve() == dest.resolve():
                raise MigrationVerificationError(f'备份缺失或路径不符：{dest.name}，保留现场')
            if hashes is not None and hashes.get(target) != digest(src):
                raise MigrationVerificationError(f'备份校验失败：{dest.name}')
            if dest.suffix == '.db':
                with closing(sqlite3.connect(src.resolve().as_uri() + '?mode=ro&immutable=1', uri=True)) as db:
                    if not src.stat().st_size or db.execute('PRAGMA integrity_check').fetchone() != ('ok',):
                        raise MigrationVerificationError('SQLite 备份损坏')
            elif dest.suffix == '.json':
                load_json(src)
        plan.append((target, backup))
    for target, backup in plan:
        restore_file_from_backup(target, backup, existed=existed[target])


def recover_interrupted_journal(project_dir):
    path = Path(project_dir).resolve() / '.migration_journal.json'
    with get_cache_lock(path.parent.name):
        if path.parent in getattr(_state, 'active', ()) or not path.exists():
            return {'recovered': False}
        data = load_json(path)
        if data.get('status') == 'committed':
            path.unlink()
            return {'recovered': False}
        if data.get('status') != 'in_progress':
            raise MigrationVerificationError('无法识别恢复日志，保留现场')
        backups = data.get('backups') or {}
        restore_all(path.parent, backups, data.get('existed') or {}, data.get('hashes'))
        path.unlink()
        return {'recovered': True, 'operation': data.get('operation', 'unknown'), 'restored_files': list(backups)}
