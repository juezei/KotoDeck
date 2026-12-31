"""SQLite 词库工作台只读按需查询扩展（避免 10 万条规模下全表 load_dict 拉入内存）。"""


class CacheQueryMixin:
    def translation_rows(self, sources):
        """Read only the compared keys, including origin and manual protection."""
        keys = list(dict.fromkeys(sources))
        self._ensure_init()
        rows = {}
        with self._connect() as conn:
            for start in range(0, len(keys), 400):
                group = keys[start:start + 400]
                placeholders = ','.join('?' for _ in group)
                matches = conn.execute(
                    "SELECT src, dst, source, status='locked' OR source='manual' "
                    f"FROM entries WHERE src IN ({placeholders})", group,
                )
                for src, dst, source, locked in matches:
                    rows[src] = (dst or '', source, bool(locked))
        return rows

    def mtool_keys(self):
        self._ensure_init()
        with self._connect() as conn:
            return {row[0] for row in conn.execute(
                "SELECT src FROM entries WHERE source='mtool' AND status!='locked'"
            )}

    def get_nonempty_keys(self, sources=None) -> set[str]:
        """返回已有非空译文的原文主键集合（不传输长译文 dst 列）。"""
        self._ensure_init()
        if sources is not None:
            keys = [s for s in dict.fromkeys(sources) if isinstance(s, str) and s]
            if not keys:
                return set()
            if len(keys) <= 2000:
                out: set[str] = set()
                chunk_size = 400
                with self._connect() as conn:
                    for i in range(0, len(keys), chunk_size):
                        chunk = keys[i : i + chunk_size]
                        placeholders = ",".join("?" for _ in chunk)
                        rows = conn.execute(
                            f"SELECT src FROM entries WHERE TRIM(dst) != '' AND src IN ({placeholders})",
                            chunk,
                        ).fetchall()
                        out.update(r[0] for r in rows)
                return out
            key_set = set(keys)
            with self._connect() as conn:
                rows = conn.execute("SELECT src FROM entries WHERE TRIM(dst) != ''").fetchall()
            return {r[0] for r in rows if r[0] in key_set}

        with self._connect() as conn:
            rows = conn.execute("SELECT src FROM entries WHERE TRIM(dst) != ''").fetchall()
        return {r[0] for r in rows}

    def find_dst_matches(self, query_text: str) -> set[str]:
        """按子串不区分大小写检索译文匹配的原文主键集合（自动兼容 Unicode 大小写折叠）。"""
        ql = str(query_text or "").strip().lower()
        if not ql:
            return set()
        self._ensure_init()
        with self._connect() as conn:
            if ql.isascii() or ql.upper() == ql:
                rows = conn.execute(
                    "SELECT src FROM entries WHERE dst != '' AND instr(lower(dst), ?) > 0",
                    (ql,),
                ).fetchall()
            else:
                conn.create_function(
                    "kt_has_ci",
                    1,
                    lambda s: 1 if (isinstance(s, str) and ql in s.lower()) else 0,
                )
                rows = conn.execute(
                    "SELECT src FROM entries WHERE dst != '' AND kt_has_ci(dst) = 1"
                ).fetchall()
        return {r[0] for r in rows}

    def get_entries_page(self, sources) -> dict[str, tuple[str, bool]]:
        """批量查询当前分页条目的 (dst, is_locked)，单次主键 IN 命中避免全表扫描。"""
        keys = [s for s in dict.fromkeys(sources or []) if isinstance(s, str) and s]
        if not keys:
            return {}
        self._ensure_init()
        out: dict[str, tuple[str, bool]] = {}
        chunk_size = 400
        with self._connect() as conn:
            for i in range(0, len(keys), chunk_size):
                chunk = keys[i : i + chunk_size]
                placeholders = ",".join("?" for _ in chunk)
                rows = conn.execute(
                    f"SELECT src, dst, (status = 'locked' OR source = 'manual') FROM entries WHERE src IN ({placeholders})",
                    chunk,
                ).fetchall()
                for src_k, dst_v, locked_flag in rows:
                    out[src_k] = (dst_v or "", bool(locked_flag))
        return out

    def get_context_by_hashes(self, context_hashes) -> dict[str, dict]:
        """按上下文哈希集合精确查询上下文覆盖译文（消除 limit=5000 截断风险）。"""
        hashes = [h for h in dict.fromkeys(context_hashes or []) if isinstance(h, str) and h]
        if not hashes:
            return {}
        self._ensure_init()
        out: dict[str, dict] = {}
        chunk_size = 400
        with self._connect() as conn:
            for i in range(0, len(hashes), chunk_size):
                chunk = hashes[i : i + chunk_size]
                placeholders = ",".join("?" for _ in chunk)
                rows = conn.execute(
                    f"SELECT context_hash, dst, source, status FROM context_entries WHERE context_hash IN ({placeholders})",
                    chunk,
                ).fetchall()
                for chash, dst_v, src_t, st in rows:
                    out[chash] = {
                        "context_hash": chash,
                        "dst": dst_v or "",
                        "source": src_t or "",
                        "status": st or "",
                    }
        return out

    def list_context_entries(self, src=None, limit=500):
        self._ensure_init()
        with self._connect() as conn:
            if src:
                rows = conn.execute(
                    """
                    SELECT context_hash, engine, source_lang, target_lang, src, speaker, scene_id, prev_src, next_src, dst, source, status, updated_at
                    FROM context_entries WHERE src = ? ORDER BY updated_at DESC LIMIT ?
                    """,
                    (src, int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT context_hash, engine, source_lang, target_lang, src, speaker, scene_id, prev_src, next_src, dst, source, status, updated_at
                    FROM context_entries ORDER BY updated_at DESC LIMIT ?
                    """,
                    (int(limit),),
                ).fetchall()
        keys = ("context_hash", "engine", "source_lang", "target_lang", "src", "speaker", "scene_id", "prev_src", "next_src", "dst", "source", "status", "updated_at")
        return [dict(zip(keys, r)) for r in rows]

    def context_count(self) -> int:
        self._ensure_init()
        with self._connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM context_entries").fetchone()[0])

    def has_mount_translation(self, sources):
        """仅计算命中当前提取原文的非 OCR 译文。"""
        self._ensure_init()
        with self._connect() as conn:
            return any(src in sources for (src,) in conn.execute(
                "SELECT src FROM entries WHERE dst != '' AND source != 'ocr'"
            ))
