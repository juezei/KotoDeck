"""基于 SQLite (WAL) 的项目词库存储：支持来源/状态元数据、人工锁定保护与旧 JSON 自动迁移。"""
from contextlib import contextmanager
import os
import sqlite3
import time

from core.common import load_json


class CacheStore:
    def __init__(self, db_path, legacy_json_path=None):
        self.db_path = db_path
        self.legacy_json_path = legacy_json_path
        self._initialized = False

    @contextmanager
    def _connect(self):
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=30.0)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            with conn:
                yield conn
        finally:
            conn.close()

    def _ensure_init(self):
        if self._initialized and os.path.exists(self.db_path):
            return
        with self._connect() as conn:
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
            cur = conn.execute("SELECT COUNT(*) FROM entries")
            cnt = cur.fetchone()[0]
            if cnt == 0 and self.legacy_json_path and os.path.isfile(self.legacy_json_path):
                legacy = load_json(self.legacy_json_path, {})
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
        self._initialized = True

    def load_dict(self, exclude_sources=None):
        self._ensure_init()
        with self._connect() as conn:
            if exclude_sources:
                excl = tuple(exclude_sources)
                placeholders = ",".join("?" for _ in excl)
                rows = conn.execute(
                    f"SELECT src, dst FROM entries WHERE source NOT IN ({placeholders})",
                    excl,
                ).fetchall()
            else:
                rows = conn.execute("SELECT src, dst FROM entries").fetchall()
        return {k: v for k, v in rows}

    def get_meta_map(self):
        self._ensure_init()
        with self._connect() as conn:
            rows = conn.execute("SELECT src, source, status, updated_at FROM entries").fetchall()
        return {k: {"source": src_t, "status": st, "updated_at": ts} for k, src_t, st, ts in rows}

    def get_locked_keys(self):
        self._ensure_init()
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT src FROM entries WHERE status = 'locked' OR source = 'manual'"
            ).fetchall()
        return {r[0] for r in rows}

    def update_many(self, mapping, source="llm", status="auto", respect_locked=False):
        self._ensure_init()
        if not mapping:
            return self.load_dict()
        now = int(time.time())
        with self._connect() as conn:
            locked = set()
            if respect_locked:
                locked = {
                    r[0]
                    for r in conn.execute(
                        "SELECT src FROM entries WHERE status = 'locked' OR source = 'manual'"
                    ).fetchall()
                }
            rows = [
                (k, v, source, status, now)
                for k, v in mapping.items()
                if isinstance(k, str) and isinstance(v, str) and (not respect_locked or k not in locked)
            ]
            if rows:
                conn.executemany(
                    "INSERT OR REPLACE INTO entries (src, dst, source, status, updated_at) VALUES (?, ?, ?, ?, ?)",
                    rows,
                )
        return self.load_dict()

    def replace_all(self, mapping, default_source="imported"):
        """全量同步映射（兼容旧 save_cache），保留未变化条目的 source/status 元数据。"""
        self._ensure_init()
        now = int(time.time())
        clean = {k: v for k, v in (mapping or {}).items() if isinstance(k, str) and isinstance(v, str)}
        with self._connect() as conn:
            old_rows = {
                k: (dst, src_t, st, ts)
                for k, dst, src_t, st, ts in conn.execute(
                    "SELECT src, dst, source, status, updated_at FROM entries"
                ).fetchall()
            }
            to_del = [(k,) for k in old_rows if k not in clean]
            if to_del:
                conn.executemany("DELETE FROM entries WHERE src = ?", to_del)
            to_upsert = []
            for k, v in clean.items():
                prev = old_rows.get(k)
                if prev is None:
                    to_upsert.append((k, v, default_source, "auto", now))
                elif prev[0] != v:
                    to_upsert.append((k, v, prev[1], prev[2], now))
            if to_upsert:
                conn.executemany(
                    "INSERT OR REPLACE INTO entries (src, dst, source, status, updated_at) VALUES (?, ?, ?, ?, ?)",
                    to_upsert,
                )
