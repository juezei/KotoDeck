"""版本化存储迁移、升级前一致性备份、跨介质中断恢复与高版本写保护（F5）。"""
from __future__ import annotations

import hashlib
import os
import shutil
import sqlite3
import threading
import time
import uuid
from typing import Callable

from core.common import load_json, save_json

CACHE_DB_SCHEMA_VERSION = 2
CATALOG_DB_SCHEMA_VERSION = 3
_CATALOG_MIGRATION_LOCK = threading.Lock()
PROJECT_META_SCHEMA_VERSION = 2
RULES_SCHEMA_VERSION = 2
NTPACK_FORMAT_VERSION = 2


class HigherVersionDataError(RuntimeError):
    """遇到高于当前软件支持版本的数据格式时抛出，阻止降级写入造成损坏。"""

    def __init__(self, target: str, found_version: int, supported_version: int):
        self.target = target
        self.found_version = int(found_version)
        self.supported_version = int(supported_version)
        super().__init__(
            f"检测到高版本数据格式（{target}：数据版本 v{self.found_version} > 当前支持 v{self.supported_version}），"
            "已停止写入以保护数据完整性，请升级 KotoDeck 后重试。"
        )


class MigrationVerificationError(RuntimeError):
    """迁移后一致性校验失败时抛出，触发自动回滚。"""


def _ts_tag() -> str:
    return f"{time.time_ns()}_{uuid.uuid4().hex}"


def backup_sqlite_consistent(db_path: str, from_version: int) -> str:
    """使用 SQLite 在线备份 API 创建一致性快照（安全包含 WAL 数据）。"""
    if not os.path.isfile(db_path):
        return ""
    bak_path = f"{db_path}.bak.v{from_version}_{_ts_tag()}"
    os.makedirs(os.path.dirname(os.path.abspath(bak_path)), exist_ok=True)
    src_conn = sqlite3.connect(db_path, timeout=30.0)
    dst_conn = sqlite3.connect(bak_path, timeout=30.0)
    try:
        src_conn.backup(dst_conn)
        dst_conn.commit()
    finally:
        dst_conn.close()
        src_conn.close()
    return bak_path


def backup_file_consistent(file_path: str, tag: str = "pre") -> str:
    """创建外部 JSON/二进制文件的一致性备份。"""
    if not os.path.isfile(file_path):
        return ""
    bak_path = f"{file_path}.bak.{tag}_{_ts_tag()}"
    os.makedirs(os.path.dirname(os.path.abspath(bak_path)), exist_ok=True)
    shutil.copy2(file_path, bak_path)
    return bak_path


def restore_file_from_backup(target_path: str, backup_path: str, *, existed=True) -> None:
    if existed and (not backup_path or not os.path.isfile(backup_path)):
        raise MigrationVerificationError(f"缺少恢复备份，保留当前文件：{target_path}")
    staged = target_path + '.restore.' + uuid.uuid4().hex
    try:
        if existed:
            os.makedirs(os.path.dirname(os.path.abspath(target_path)), exist_ok=True)
            shutil.copy2(backup_path, staged)
        if target_path.endswith('.db'):
            for suffix in ('-wal', '-shm'):
                if os.path.exists(target_path + suffix):
                    os.remove(target_path + suffix)
        if existed:
            os.replace(staged, target_path)
        elif os.path.isfile(target_path):
            os.remove(target_path)
    finally:
        if os.path.isfile(staged):
            os.remove(staged)


def check_json_schema_version(data: dict, target: str, max_version: int) -> int:
    """校验 JSON 对象的 schema_version / format_version；若高于支持版本则立即拒绝。"""
    if not isinstance(data, dict):
        return 0
    raw_ver = data.get("schema_version") if data.get("schema_version") is not None else data.get("format_version")
    if raw_ver is None:
        return 0
    try:
        ver = int(raw_ver)
    except (TypeError, ValueError):
        return 0
    if ver > max_version:
        raise HigherVersionDataError(target, ver, max_version)
    return ver


def _record_schema_migration(conn: sqlite3.Connection, from_ver: int, to_ver: int, note: str) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_migrations (
            id           INTEGER PRIMARY KEY AUTOINCREMENT,
            from_version INTEGER NOT NULL,
            to_version   INTEGER NOT NULL,
            note         TEXT NOT NULL DEFAULT '',
            applied_at   INTEGER NOT NULL
        )
        """
    )
    conn.execute(
        "INSERT INTO schema_migrations (from_version, to_version, note, applied_at) VALUES (?, ?, ?, ?)",
        (int(from_ver), int(to_ver), note, int(time.time())),
    )


def _run_sqlite_migration(
    db_path: str,
    target_version: int,
    required_tables: tuple[str, ...],
    migrate_fn: Callable[[sqlite3.Connection, int], None],
    force: bool = False,
) -> dict:
    """通用 SQLite 版本预检、一致性备份、分步迁移、校验与失败自动回滚框架。"""
    os.makedirs(os.path.dirname(os.path.abspath(db_path)), exist_ok=True)
    existed_before = os.path.isfile(db_path)
    if existed_before:
        probe = sqlite3.connect(db_path, timeout=30.0)
        try:
            cur_ver = int(probe.execute("PRAGMA user_version").fetchone()[0])
        finally:
            probe.close()
        if cur_ver > target_version:
            raise HigherVersionDataError(os.path.basename(db_path), cur_ver, target_version)
        if cur_ver == target_version and not force:
            return {"migrated": False, "from_version": cur_ver, "version": cur_ver, "backup_path": ""}
    else:
        cur_ver = 0

    backup_path = backup_sqlite_consistent(db_path, cur_ver) if existed_before else ""
    try:
        conn = sqlite3.connect(db_path, timeout=30.0)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            migrate_fn(conn, cur_ver)
            integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
            if str(integrity).lower() != "ok":
                raise MigrationVerificationError(f"SQLite integrity_check 失败：{integrity}")
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()}
            for req in required_tables:
                if req not in tables:
                    raise MigrationVerificationError(f"迁移后缺少关键数据表：{req}")
            final_ver = int(conn.execute("PRAGMA user_version").fetchone()[0])
            if final_ver != target_version:
                raise MigrationVerificationError(f"迁移后 user_version 异常：{final_ver}")
        finally:
            conn.close()
    except Exception:
        restore_file_from_backup(db_path, backup_path, existed=existed_before)
        raise

    return {
        "migrated": cur_ver < target_version,
        "from_version": cur_ver,
        "version": target_version,
        "backup_path": backup_path,
    }


def ensure_cache_db_migrated(
    db_path: str,
    legacy_json_path: str | None = None,
    step_hook: Callable[[str], None] | None = None,
) -> dict:
    """检查并按版本迁移项目 cache.db（PRAGMA user_version 0 -> 1 -> 2），失败自动回滚。"""
    ctx_ddl = """
        CREATE TABLE IF NOT EXISTS context_entries (
            context_hash TEXT PRIMARY KEY,
            engine       TEXT NOT NULL DEFAULT '',
            source_lang  TEXT NOT NULL DEFAULT '',
            target_lang  TEXT NOT NULL DEFAULT 'zh-CN',
            src          TEXT NOT NULL,
            speaker      TEXT NOT NULL DEFAULT '',
            scene_id     TEXT NOT NULL DEFAULT '',
            prev_src     TEXT NOT NULL DEFAULT '',
            next_src     TEXT NOT NULL DEFAULT '',
            dst          TEXT NOT NULL,
            source       TEXT NOT NULL DEFAULT 'llm',
            status       TEXT NOT NULL DEFAULT 'auto',
            updated_at   INTEGER NOT NULL
        )
    """

    def _migrate(conn: sqlite3.Connection, cur_ver: int) -> None:
        if cur_ver < 1:
            with conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS entries (
                        src        TEXT PRIMARY KEY,
                        dst        TEXT NOT NULL,
                        source     TEXT NOT NULL DEFAULT 'imported',
                        status     TEXT NOT NULL DEFAULT 'auto',
                        updated_at INTEGER NOT NULL
                    )
                    """
                )
                conn.execute(ctx_ddl)
                conn.execute("CREATE INDEX IF NOT EXISTS idx_context_entries_src ON context_entries(src)")
                cnt = int(conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0])
                if cnt == 0 and legacy_json_path and os.path.isfile(legacy_json_path):
                    legacy = load_json(legacy_json_path, {})
                    if isinstance(legacy, dict) and legacy:
                        now = int(time.time())
                        rows = [
                            (k, v, "imported", "auto", now)
                            for k, v in legacy.items()
                            if isinstance(k, str) and isinstance(v, str)
                        ]
                        if rows:
                            conn.executemany(
                                "INSERT OR REPLACE INTO entries (src, dst, source, status, updated_at) VALUES (?, ?, ?, ?, ?)",
                                rows,
                            )
                _record_schema_migration(conn, 0, 1, "init entries & context_entries + import legacy json")
                conn.execute("PRAGMA user_version = 1")
            if step_hook:
                step_hook("cache_db:v1")

        if cur_ver < 2:
            with conn:
                conn.execute(ctx_ddl)
                conn.execute("CREATE INDEX IF NOT EXISTS idx_context_entries_src ON context_entries(src)")
                conn.execute("UPDATE entries SET source = 'imported' WHERE source IS NULL OR TRIM(source) = ''")
                conn.execute("UPDATE entries SET status = 'auto' WHERE status IS NULL OR TRIM(status) = ''")
                _record_schema_migration(conn, max(cur_ver, 1), 2, "add schema_migrations & normalize metadata")
                conn.execute(f"PRAGMA user_version = {CACHE_DB_SCHEMA_VERSION}")
            if step_hook:
                step_hook("cache_db:v2")

    return _run_sqlite_migration(
        db_path,
        CACHE_DB_SCHEMA_VERSION,
        ("entries", "context_entries", "schema_migrations"),
        _migrate,
        force=step_hook is not None,
    )


def ensure_catalog_db_migrated(db_path: str, step_hook: Callable[[str], None] | None = None) -> dict:
    """检查并迁移本地游戏名称库 game_catalog.db（0 -> 1 -> 2 -> 3）。"""

    def _migrate(conn: sqlite3.Connection, cur_ver: int) -> None:
        if cur_ver < 1:
            with conn:
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS catalog_games (
                        id              TEXT PRIMARY KEY,
                        canonical_title TEXT NOT NULL,
                        title_zh        TEXT NOT NULL DEFAULT '',
                        developer       TEXT NOT NULL DEFAULT '',
                        engine          TEXT NOT NULL DEFAULT '',
                        rj_code         TEXT NOT NULL DEFAULT '',
                        cover_url       TEXT NOT NULL DEFAULT '',
                        source          TEXT NOT NULL DEFAULT 'user',
                        updated_at      INTEGER NOT NULL
                    )
                    """
                )
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS catalog_aliases (
                        norm_key   TEXT NOT NULL,
                        alias      TEXT NOT NULL,
                        game_id    TEXT NOT NULL,
                        alias_type TEXT NOT NULL DEFAULT 'alias',
                        PRIMARY KEY (norm_key, game_id)
                    )
                    """
                )
                conn.execute("CREATE INDEX IF NOT EXISTS idx_catalog_aliases_norm ON catalog_aliases(norm_key)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_catalog_aliases_gid ON catalog_aliases(game_id)")
                conn.execute(
                    """
                    CREATE TABLE IF NOT EXISTS catalog_external_ids (
                        source      TEXT NOT NULL,
                        external_id TEXT NOT NULL,
                        game_id     TEXT NOT NULL,
                        PRIMARY KEY (source, external_id)
                    )
                    """
                )
                conn.execute("CREATE INDEX IF NOT EXISTS idx_catalog_games_rj ON catalog_games(rj_code)")
                _record_schema_migration(conn, 0, 1, "init game_catalog schema")
                conn.execute("PRAGMA user_version = 1")
            if step_hook:
                step_hook("catalog_db:v1")
        if cur_ver < 2:
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                if conn.execute("PRAGMA user_version").fetchone()[0] >= 2:
                    return
                conn.execute("ALTER TABLE catalog_games ADD COLUMN title_zh_kind TEXT NOT NULL DEFAULT ''")
                conn.execute("ALTER TABLE catalog_games ADD COLUMN title_zh_source TEXT NOT NULL DEFAULT ''")
                conn.execute("ALTER TABLE catalog_games ADD COLUMN title_zh_evidence TEXT NOT NULL DEFAULT '[]'")
                conn.execute("CREATE INDEX idx_catalog_ids_gid ON catalog_external_ids(game_id)")
                conn.execute("CREATE INDEX idx_catalog_ids_lookup ON catalog_external_ids("
                             "lower(trim(source)), trim(external_id) COLLATE NOCASE)")
                conn.execute("CREATE INDEX idx_catalog_rj_lookup ON catalog_games(trim(rj_code) COLLATE NOCASE)")
                _record_schema_migration(conn, 1, 2, "preserve title provenance and index legacy identities")
                conn.execute("PRAGMA user_version = 2")
            if step_hook:
                step_hook("catalog_db:v2")
        if cur_ver < 3:
            with conn:
                conn.execute("BEGIN IMMEDIATE")
                if conn.execute("PRAGMA user_version").fetchone()[0] >= 3:
                    return
                conn.execute("ALTER TABLE catalog_games ADD COLUMN id_sources TEXT NOT NULL DEFAULT '{}'")
                _record_schema_migration(conn, 2, 3, "preserve store number provenance")
                conn.execute("PRAGMA user_version = 3")
            if step_hook:
                step_hook("catalog_db:v3")

    # 并发刮削可能从多个 GameCatalog 实例同时首次打开同一个旧库。
    with _CATALOG_MIGRATION_LOCK:
        return _run_sqlite_migration(
            db_path,
            CATALOG_DB_SCHEMA_VERSION,
            ("catalog_games", "catalog_aliases", "catalog_external_ids", "schema_migrations"),
            _migrate,
            force=step_hook is not None,
        )


def normalize_project_meta(raw):
    """Populate the same v2 fields on first write and when upgrading old metadata."""
    from core.library.name_parser import parse_release_name

    m = dict(raw)
    gdir = (m.get("game_dir") or "").strip()
    raw_base = os.path.basename(gdir.rstrip("\\/")) if gdir else (m.get("name") or "")
    parsed = parse_release_name(raw_base)
    canon = (m.get("original_title") or parsed.get("canonical_name") or m.get("name") or raw_base).strip()

    m.setdefault("title_zh", "")
    m.setdefault("original_title", canon)
    m.setdefault("developer", "")
    aliases = list(m.get("aliases") or [])
    for cand in (raw_base, canon):
        c = str(cand or "").strip()
        if c and c not in aliases and c not in (m.get("name"), m.get("title_zh"), m.get("original_title")):
            aliases.append(c)
    m["aliases"] = aliases
    if parsed.get("rj_code") and not m.get("rj_code"):
        m["rj_code"] = parsed["rj_code"]

    insts = m.get("installations")
    if not isinstance(insts, list) or not insts:
        if gdir:
            norm_dir = os.path.abspath(gdir)
            inst_id = "inst_" + hashlib.sha1(os.path.normcase(norm_dir).encode("utf-8")).hexdigest()[:8]
            m["installations"] = [
                {
                    "id": inst_id,
                    "game_dir": norm_dir,
                    "exe_path": m.get("exe_path", ""),
                    "engine": m.get("engine", "unknown"),
                    "version": parsed.get("version") or "",
                    "edition": parsed.get("edition") or "",
                    "platform": parsed.get("platform") or "",
                    "label": os.path.basename(norm_dir),
                    "added_at": int(m.get("created_at") or m.get("updated_at") or 0),
                }
            ]
            m.setdefault("active_installation_id", inst_id)
        else:
            m["installations"] = []

    if m['installations'] and not m.get('active_installation_id'):
        active = next((i for i in m['installations'] if i.get('game_dir') == gdir), m['installations'][0])
        m['active_installation_id'] = active['id']
    m['schema_version'] = PROJECT_META_SCHEMA_VERSION
    return m


def migrate_project_meta_file(meta_path: str, step_hook: Callable[[str], None] | None = None) -> dict:
    """将旧版 meta.json 平滑升级到 schema_version=2（补全 installations[] 与作品字段），失败回滚。"""
    if not os.path.isfile(meta_path):
        return {"migrated": False, "version": PROJECT_META_SCHEMA_VERSION, "backup_path": ""}

    raw = load_json(meta_path, {})
    cur_ver = check_json_schema_version(raw, os.path.basename(meta_path), PROJECT_META_SCHEMA_VERSION)
    complete = (isinstance(raw.get('installations'), list)
                and all(k in raw for k in ('aliases', 'developer', 'title_zh', 'original_title'))
                and (not raw.get('game_dir') or (raw['installations'] and raw.get('active_installation_id'))))
    if cur_ver == PROJECT_META_SCHEMA_VERSION and complete and step_hook is None:
        return {"migrated": False, "version": cur_ver, "backup_path": ""}

    backup_path = backup_file_consistent(meta_path, f"v{cur_ver}")
    try:
        m = normalize_project_meta(raw)
        if step_hook:
            step_hook("meta_json:v2")

        m["schema_version"] = PROJECT_META_SCHEMA_VERSION
        save_json(meta_path, m)
        if int(load_json(meta_path, {}).get("schema_version") or 0) != PROJECT_META_SCHEMA_VERSION:
            raise MigrationVerificationError("meta.json 升级后 schema_version 校验失败")
    except Exception:
        restore_file_from_backup(meta_path, backup_path)
        raise

    return {"migrated": True, "from_version": cur_ver, "version": PROJECT_META_SCHEMA_VERSION, "backup_path": backup_path}


class CrossMediaJournal:
    """跨介质（SQLite + 外部 JSON）更新日志，支持中断/崩溃后自动回滚恢复。"""

    def __init__(self, project_dir: str, operation: str):
        self.project_dir = os.path.abspath(project_dir)
        self.operation = operation
        self.journal_path = os.path.join(self.project_dir, ".migration_journal.json")
        self.backups: dict[str, str] = {}
        self.existed: dict[str, bool] = {}

    def begin(self, target_paths: list[str]) -> "CrossMediaJournal":
        os.makedirs(self.project_dir, exist_ok=True)
        from .recovery import digest
        if os.path.exists(self.journal_path):
            raise MigrationVerificationError('存在尚未恢复的操作日志，已暂停导入')
        for p in target_paths:
            ap = os.path.abspath(p)
            exists = os.path.isfile(ap)
            self.existed[ap] = exists
            if exists:
                self.backups[ap] = backup_sqlite_consistent(ap, 0) if ap.endswith(".db") else backup_file_consistent(ap, "journal")
            else:
                self.backups[ap] = ""
        self.hashes = {k: digest(v) for k, v in self.backups.items() if v}
        save_json(
            self.journal_path,
            {"status": "in_progress", "operation": self.operation, "started_at": int(time.time()), "backups": self.backups, "existed": self.existed, "hashes": self.hashes},
        )
        return self

    def commit(self) -> None:
        if os.path.isfile(self.journal_path):
            save_json(self.journal_path, {"status": "committed", "operation": self.operation, "committed_at": int(time.time())})
            os.remove(self.journal_path)

    def rollback(self) -> None:
        from .recovery import restore_all
        restore_all(self.project_dir, self.backups, self.existed, self.hashes)
        if os.path.isfile(self.journal_path):
            os.remove(self.journal_path)


def recover_interrupted_journal(project_dir: str) -> dict:
    from .recovery import recover_interrupted_journal as recover
    return recover(project_dir)
