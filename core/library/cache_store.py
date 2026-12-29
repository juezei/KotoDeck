"""基于 SQLite (WAL) 的双层项目词库存储：全局 entries + 上下文覆盖层 context_entries。"""
from contextlib import closing, contextmanager, nullcontext
import hashlib
import os
import re
import sqlite3
import time

from core.library.cache_query_mixin import CacheQueryMixin
from core.library.storage_migration import ensure_cache_db_migrated


_WS_RE = re.compile(r"\s+")


def _norm_ctx(text) -> str:
    if not isinstance(text, str):
        return ""
    return _WS_RE.sub(" ", text.strip())


def compute_context_hash(
    src: str,
    speaker: str = "",
    scene_id: str = "",
    prev_src: str = "",
    next_src: str = "",
    engine: str = "",
    source_lang: str = "",
    target_lang: str = "zh-CN",
) -> str:
    """基于规范化后的前句/当前句/后句/说话人/场景生成稳定的上下文哈希。"""
    parts = [
        _norm_ctx(engine).lower(),
        _norm_ctx(source_lang).lower(),
        _norm_ctx(target_lang).lower() or "zh-cn",
        _norm_ctx(scene_id),
        _norm_ctx(speaker),
        _norm_ctx(prev_src),
        _norm_ctx(src),
        _norm_ctx(next_src),
    ]
    raw = "\x1f".join(parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:32]
class CacheStore(CacheQueryMixin):
    def __init__(self, db_path, legacy_json_path=None, *, write_scope=nullcontext):
        self.db_path = db_path
        self.legacy_json_path = legacy_json_path
        self._initialized = False
        self._write_scope = write_scope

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
        with self._write_scope():
            ensure_cache_db_migrated(self.db_path, legacy_json_path=self.legacy_json_path)
            self._initialized = True

    def get(self, src: str):
        """按主键查询单条译文，避免整表加载。"""
        if not isinstance(src, str) or not src:
            return None
        self._ensure_init()
        with self._connect() as conn:
            row = conn.execute("SELECT dst FROM entries WHERE src = ?", (src,)).fetchone()
        return row[0] if row else None

    def get_live_ocr_entry(self, src: str) -> dict | None:
        """连续 OCR 缓存来源优先级为人工锁定、项目词库、OCR 缓存。"""
        if not isinstance(src, str) or not src:
            return None
        self._ensure_init()
        with self._connect() as conn:
            row = conn.execute(
                """SELECT dst, source, status FROM entries WHERE src = ?
                   ORDER BY CASE
                     WHEN status = 'locked' OR source = 'manual' THEN 0
                     WHEN source != 'ocr' THEN 1 ELSE 2 END
                   LIMIT 1""",
                (src,),
            ).fetchone()
        return {"dst": row[0], "source": row[1], "status": row[2]} if row else None

    def get_many(self, sources) -> dict:
        """按主键批量查询译文（自动分块规避 SQLite 变量上限）。"""
        keys = [s for s in dict.fromkeys(sources or []) if isinstance(s, str) and s]
        if not keys:
            return {}
        self._ensure_init()
        out = {}
        chunk_size = 400
        with self._connect() as conn:
            for i in range(0, len(keys), chunk_size):
                chunk = keys[i : i + chunk_size]
                placeholders = ",".join("?" for _ in chunk)
                rows = conn.execute(
                    f"SELECT src, dst FROM entries WHERE src IN ({placeholders})",
                    chunk,
                ).fetchall()
                for k, v in rows:
                    out[k] = v
        return out

    def count_entries(self) -> int:
        """使用 SQL COUNT(*) 返回词库总条数。"""
        self._ensure_init()
        with self._connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM entries").fetchone()[0])

    def count_existing(self, sources) -> int:
        """统计给定原文集合中已存在于词库的条数（无需加载译文内容）。"""
        keys = [s for s in dict.fromkeys(sources or []) if isinstance(s, str) and s]
        if not keys:
            return 0
        self._ensure_init()
        total = 0
        chunk_size = 400
        with self._connect() as conn:
            for i in range(0, len(keys), chunk_size):
                chunk = keys[i : i + chunk_size]
                placeholders = ",".join("?" for _ in chunk)
                total += int(
                    conn.execute(
                        f"SELECT COUNT(*) FROM entries WHERE src IN ({placeholders}) "
                        "AND dst IS NOT NULL AND TRIM(dst) != ''",
                        chunk,
                    ).fetchone()[0]
                )
        return total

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

    def content_digest(self, exclude_sources=None) -> str:
        """计算当前词库条目的稳定 SHA-256 内容摘要，用于判断已挂载词典是否需要刷新。"""
        self._ensure_init()
        h = hashlib.sha256()
        with self._connect() as conn:
            if exclude_sources:
                excl = tuple(exclude_sources)
                placeholders = ",".join("?" for _ in excl)
                cur = conn.execute(
                    f"SELECT src, dst FROM entries WHERE source NOT IN ({placeholders}) ORDER BY src",
                    excl,
                )
            else:
                cur = conn.execute("SELECT src, dst FROM entries ORDER BY src")
            for k, v in cur:
                if isinstance(k, str) and isinstance(v, str):
                    h.update(k.encode("utf-8"))
                    h.update(b"\x1f")
                    h.update(v.encode("utf-8"))
                    h.update(b"\x1e")
        return h.hexdigest()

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

    def update_many(self, mapping, source="llm", status="auto", respect_locked=False, return_dict=True):
        self._ensure_init()
        if not mapping:
            return self.load_dict() if return_dict else {}
        now = int(time.time())
        with self._write_scope(), self._connect() as conn:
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
        return self.load_dict() if return_dict else None

    def restore_translation_entries(self, entries):
        """Replace the non-OCR dictionary and reset the context layer under the import journal."""
        self._ensure_init()
        now = int(time.time())
        with self._write_scope(), self._connect() as conn:
            conn.execute("DELETE FROM entries WHERE source != 'ocr'")
            conn.execute("DELETE FROM context_entries")
            conn.executemany(
                'INSERT INTO entries(src,dst,source,status,updated_at) VALUES(?,?,?,?,?)',
                [(row['src'], row['dst'], row['source'], row['status'], now) for row in entries],
            )

    def restore_pack_baseline(self, snapshot):
        """在同一事务恢复双层词库，当前锁定、人工修改和 OCR 同键优先。"""
        self._ensure_init()
        uri = snapshot.as_uri() + "?mode=ro&immutable=1"
        with self._write_scope(), closing(sqlite3.connect(uri, uri=True)) as original, self._connect() as conn:
            preserved = conn.execute(
                "SELECT COUNT(*) FROM entries WHERE status = 'locked' OR source = 'manual'"
            ).fetchone()[0]
            for table, columns in (
                ("entries", "src, dst, source, status, updated_at"),
                ("context_entries", "context_hash, engine, source_lang, target_lang, src, speaker, "
                                    "scene_id, prev_src, next_src, dst, source, status, updated_at"),
            ):
                conn.execute(f"DELETE FROM {table} WHERE source NOT IN ('ocr', 'manual') AND status != 'locked'")
                rows = original.execute(f"SELECT {columns} FROM {table}")
                placeholders = ",".join("?" for _ in rows.description)
                conn.executemany(f"INSERT INTO {table} ({columns}) VALUES ({placeholders}) ON CONFLICT DO NOTHING", rows)
        return preserved

    def apply_pack_entries(self, mapping, *, source="imported", context_entries=None):
        """原子切换译文包：清除非人工/非OCR译文，写入目标包译文并严格保留用户个人修改。"""
        self._ensure_init()
        now = int(time.time())
        with self._write_scope(), self._connect() as conn:
            conn.execute("DELETE FROM entries WHERE source != 'ocr' AND status != 'locked' AND source != 'manual'")
            conn.execute("DELETE FROM context_entries WHERE status != 'locked' AND source NOT IN ('manual', 'ocr')")
            locked = {
                r[0]
                for r in conn.execute(
                    "SELECT src FROM entries WHERE status = 'locked' OR source = 'manual'"
                ).fetchall()
            }
            protected = locked | {r[0] for r in conn.execute("SELECT src FROM entries WHERE source = 'ocr'")}
            rows = [
                (k, v, source, "auto", now)
                for k, v in (mapping or {}).items()
                if isinstance(k, str) and isinstance(v, str) and k and v and k not in protected
            ]
            if rows:
                conn.executemany(
                    "INSERT OR REPLACE INTO entries (src, dst, source, status, updated_at) VALUES (?, ?, ?, ?, ?)",
                    rows,
                )
            if context_entries:
                locked_ctx = {
                    r[0]
                    for r in conn.execute(
                        "SELECT context_hash FROM context_entries"
                    ).fetchall()
                }
                ctx_rows = []
                for it in context_entries:
                    if not isinstance(it, dict):
                        continue
                    s, d = it.get("src"), it.get("dst")
                    if not isinstance(s, str) or not isinstance(d, str) or not s or not d:
                        continue
                    chash = it.get("context_hash") or compute_context_hash(
                        s,
                        speaker=str(it.get("speaker") or ""),
                        scene_id=str(it.get("scene_id") or ""),
                        prev_src=str(it.get("prev_src") or ""),
                        next_src=str(it.get("next_src") or ""),
                        engine=str(it.get("engine") or ""),
                        source_lang=str(it.get("source_lang") or ""),
                        target_lang=str(it.get("target_lang") or "zh-CN"),
                    )
                    if chash in locked_ctx:
                        continue
                    ctx_rows.append((
                        chash,
                        str(it.get("engine") or ""),
                        str(it.get("source_lang") or ""),
                        str(it.get("target_lang") or "zh-CN"),
                        s,
                        str(it.get("speaker") or ""),
                        str(it.get("scene_id") or ""),
                        str(it.get("prev_src") or ""),
                        str(it.get("next_src") or ""),
                        d,
                        source,
                        "auto",
                        now,
                    ))
                if ctx_rows:
                    conn.executemany(
                        """
                        INSERT OR REPLACE INTO context_entries
                        (context_hash, engine, source_lang, target_lang, src, speaker, scene_id, prev_src, next_src, dst, source, status, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        ctx_rows,
                    )
            return {
                "applied_entries": len(rows),
                "preserved_manual": len(locked),
            }

    def replace_all(self, mapping, default_source="imported"):
        """全量同步映射（兼容旧 save_cache），保留未变化条目的 source/status 元数据。"""
        self._ensure_init()
        now = int(time.time())
        clean = {k: v for k, v in (mapping or {}).items() if isinstance(k, str) and isinstance(v, str)}
        with self._write_scope(), self._connect() as conn:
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

    # ── 上下文感知双层缓存 API（v0.9.0） ──

    def upsert_context_many(self, items, source="llm", status="auto", respect_locked=True):
        """批量写入上下文覆盖层译文；respect_locked=True 时绝不覆盖人工锁定项。"""
        self._ensure_init()
        if not items:
            return 0
        now = int(time.time())
        written = 0
        with self._write_scope(), self._connect() as conn:
            locked_hashes = set()
            if respect_locked:
                locked_hashes = {
                    r[0]
                    for r in conn.execute(
                        "SELECT context_hash FROM context_entries WHERE status = 'locked' OR source = 'manual'"
                    ).fetchall()
                }
            rows = []
            for it in items:
                if not isinstance(it, dict):
                    continue
                src = it.get("src")
                dst = it.get("dst")
                if not isinstance(src, str) or not isinstance(dst, str) or not src or not dst:
                    continue
                eng = str(it.get("engine") or "")
                slang = str(it.get("source_lang") or "")
                tlang = str(it.get("target_lang") or "zh-CN")
                speaker = str(it.get("speaker") or "")
                scene_id = str(it.get("scene_id") or "")
                prev_src = str(it.get("prev_src") or "")
                next_src = str(it.get("next_src") or "")
                chash = it.get("context_hash") or compute_context_hash(
                    src, speaker=speaker, scene_id=scene_id,
                    prev_src=prev_src, next_src=next_src,
                    engine=eng, source_lang=slang, target_lang=tlang,
                )
                if respect_locked and chash in locked_hashes:
                    continue
                it_src = str(it.get("source") or source)
                it_st = str(it.get("status") or status)
                rows.append((chash, eng, slang, tlang, src, speaker, scene_id, prev_src, next_src, dst, it_src, it_st, now))
            if rows:
                conn.executemany(
                    """
                    INSERT OR REPLACE INTO context_entries
                    (context_hash, engine, source_lang, target_lang, src, speaker, scene_id, prev_src, next_src, dst, source, status, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    rows,
                )
                written = len(rows)
        return written

    def resolve_translation(
        self,
        src: str,
        speaker: str = "",
        scene_id: str = "",
        prev_src: str = "",
        next_src: str = "",
        engine: str = "",
        source_lang: str = "",
        target_lang: str = "zh-CN",
        exclude_sources=None,
    ):
        """五级优先级查询：
        1. 人工锁定上下文译文
        2. 人工锁定全局译文
        3. 自动上下文译文（先精确 hash，再单侧分片边界通配）
        4. 自动全局译文
        5. 未命中返回 None
        """
        self._ensure_init()
        if not isinstance(src, str) or not src:
            return None
        excl = set(exclude_sources or ())
        chash = compute_context_hash(
            src, speaker=speaker, scene_id=scene_id,
            prev_src=prev_src, next_src=next_src,
            engine=engine, source_lang=source_lang, target_lang=target_lang,
        )
        with self._connect() as conn:
            ctx_row = conn.execute(
                "SELECT dst, source, status, context_hash FROM context_entries WHERE context_hash = ?",
                (chash,),
            ).fetchone()
            if ctx_row and ctx_row[1] in excl:
                ctx_row = None

            # 若精确上下文未命中且存在分片边界（前句或后句为空），尝试同 speaker/scene 单侧匹配
            if ctx_row is None and (speaker or scene_id or prev_src or next_src) and (not prev_src or not next_src):
                cand_rows = conn.execute(
                    """
                    SELECT dst, source, status, context_hash, prev_src, next_src, speaker, scene_id
                    FROM context_entries
                    WHERE src = ? AND speaker = ? AND scene_id = ?
                    ORDER BY (status = 'locked' OR source = 'manual') DESC, updated_at DESC
                    """,
                    (src, str(speaker or ""), str(scene_id or "")),
                ).fetchall()
                np_in, nn_in = _norm_ctx(prev_src), _norm_ctx(next_src)
                for cr in cand_rows:
                    if cr[1] in excl:
                        continue
                    np_db, nn_db = _norm_ctx(cr[4]), _norm_ctx(cr[5])
                    prev_ok = (not np_in) or (not np_db) or (np_in == np_db)
                    next_ok = (not nn_in) or (not nn_db) or (nn_in == nn_db)
                    if prev_ok and next_ok:
                        ctx_row = (cr[0], cr[1], cr[2], cr[3])
                        break

            glb_row = conn.execute(
                "SELECT dst, source, status FROM entries WHERE src = ?",
                (src,),
            ).fetchone()
            if glb_row and glb_row[1] in excl:
                glb_row = None

        ctx_locked = bool(ctx_row and (ctx_row[2] == "locked" or ctx_row[1] == "manual"))
        glb_locked = bool(glb_row and (glb_row[2] == "locked" or glb_row[1] == "manual"))

        # 1. 人工锁定上下文译文
        if ctx_locked:
            return {"dst": ctx_row[0], "tier": "context_locked", "source": ctx_row[1], "status": ctx_row[2], "context_hash": ctx_row[3]}
        # 2. 人工锁定全局译文
        if glb_locked:
            return {"dst": glb_row[0], "tier": "global_locked", "source": glb_row[1], "status": glb_row[2]}
        # 3. 自动上下文译文
        if ctx_row:
            return {"dst": ctx_row[0], "tier": "context_auto", "source": ctx_row[1], "status": ctx_row[2], "context_hash": ctx_row[3]}
        # 4. 自动全局译文
        if glb_row:
            return {"dst": glb_row[0], "tier": "global_auto", "source": glb_row[1], "status": glb_row[2]}
        return None

    def delete_context_entry(self, context_hash: str) -> bool:
        self._ensure_init()
        with self._write_scope(), self._connect() as conn:
            cur = conn.execute("DELETE FROM context_entries WHERE context_hash = ?", (context_hash,))
            return cur.rowcount > 0
