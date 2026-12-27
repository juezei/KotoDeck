"""本地轻量游戏名称库（SQLite WAL）：沉淀作品中译名、原名、别名与外部数据源 ID。

存储路径默认位于 `<PROJECTS_DIR>/_catalog/game_catalog.db`，
随 `core.common.PROJECTS_DIR` 自动隔离，不污染源码仓库。
"""
from contextlib import contextmanager
import hashlib
import os
import sqlite3
import time

from core.library.name_parser import normalize_title_key, parse_release_name
from core.library.storage_migration import ensure_catalog_db_migrated


from core.storage_paths import get_catalog_db_path


def default_catalog_path(projects_dir: str | None = None) -> str:
    return get_catalog_db_path(projects_dir)


def _make_work_id(seed: str) -> str:
    return "work_" + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:12]


def _external_id_key(source: str, external_id: str) -> str:
    return external_id.upper() if source == "dlsite" else external_id


def _dlsite_code(external_id: str) -> str:
    if external_id and parse_release_name(external_id)["rj_code"] == external_id:
        return external_id
    return ""


class GameCatalog:
    def __init__(self, db_path: str | None = None):
        self.db_path = db_path or default_catalog_path()
        self._initialized = False

    @contextmanager
    def _connect(self):
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        conn = sqlite3.connect(self.db_path, timeout=20.0)
        conn.row_factory = sqlite3.Row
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
        ensure_catalog_db_migrated(self.db_path)
        self._initialized = True

    def _hydrate(self, conn, row) -> dict:
        gid = row["id"]
        aliases = [
            r["alias"]
            for r in conn.execute(
                "SELECT alias FROM catalog_aliases WHERE game_id = ? ORDER BY alias",
                (gid,),
            ).fetchall()
        ]
        ids_by_source = self._ids_for_work(conn, row)
        ext_ids = {source: next(iter(ids)) for source, ids in ids_by_source.items() if len(ids) == 1}
        return {
            "id": gid,
            "canonical_title": row["canonical_title"],
            "original_title": row["canonical_title"],
            "title_zh": row["title_zh"],
            "developer": row["developer"],
            "engine": row["engine"],
            "rj_code": _dlsite_code(ext_ids.get("dlsite", "")) or row["rj_code"],
            "steam_app_id": ext_ids.get("steam", ""),
            "cover_url": row["cover_url"],
            "source": row["source"],
            "aliases": aliases,
            "external_ids": ext_ids,
            "updated_at": row["updated_at"],
        }

    @staticmethod
    def _ids_for_work(conn, row) -> dict[str, set[str]]:
        registered = conn.execute(
            "SELECT source, external_id FROM catalog_external_ids WHERE game_id = ?", (row["id"],),
        )
        ids = {}
        for source, external_id in [("dlsite", row["rj_code"]), *registered]:
            if external_id:
                ids.setdefault(source, set()).add(_external_id_key(source, external_id))
        return ids

    @staticmethod
    def _id_owners(conn, source: str, external_id: str) -> set[str]:
        # Legacy catalogs may have lowercase DLsite mappings or an RJ column without a mapping.
        if source == "dlsite":
            rows = conn.execute(
                """SELECT game_id FROM catalog_external_ids WHERE source = ? AND external_id = ? COLLATE NOCASE
                   UNION SELECT id FROM catalog_games WHERE rj_code = ? COLLATE NOCASE""",
                (source, external_id, external_id),
            )
        else:
            rows = conn.execute(
                "SELECT game_id FROM catalog_external_ids WHERE source = ? AND external_id = ?",
                (source, external_id),
            )
        return {row[0] for row in rows}

    @staticmethod
    def _find_provisional_work(conn, canon: str, developer: str, has_ids: bool):
        title_key = normalize_title_key(canon)
        if title_key:
            title_match = "g.id IN (SELECT game_id FROM catalog_aliases WHERE norm_key = ?)"
        else:
            title_match = "g.canonical_title = ?"
        rows = conn.execute(
            f"""SELECT g.*, EXISTS(SELECT 1 FROM catalog_external_ids e WHERE e.game_id = g.id) AS has_ids
                FROM catalog_games g WHERE {title_match}""",
            (title_key or canon,),
        )
        dev_key = normalize_title_key(developer)
        candidates = []
        for row in rows:
            if (normalize_title_key(row["canonical_title"]) or row["canonical_title"]) != (title_key or canon):
                continue
            existing_dev = normalize_title_key(row["developer"])
            if dev_key and existing_dev and dev_key != existing_dev:
                continue
            candidates.append(row)

        provisional = [row for row in candidates if not row["rj_code"] and not row["has_ids"]]
        if has_ids:
            # An unclaimed number can enrich a provisional row with a corroborating developer.
            if len(candidates) != 1 or not dev_key or dev_key != normalize_title_key(candidates[0]["developer"]):
                return None
        if len(provisional) > 1:
            raise ValueError("作品原名对应多条无编号记录，无法合并")
        return provisional[0] if provisional else None

    def upsert_work(
        self,
        *,
        canonical_title: str,
        title_zh: str = "",
        developer: str = "",
        engine: str = "",
        rj_code: str = "",
        steam_app_id: str = "",
        cover_url: str = "",
        source: str = "user",
        aliases: list[str] | None = None,
        external_ids: dict[str, str] | None = None,
    ) -> dict:
        """写入或合并一部作品及其别名/外部 ID 映射。"""
        canon = str(canonical_title or "").strip() or str(title_zh or "").strip()
        if not canon:
            raise ValueError("canonical_title 不能为空")
        tzh = str(title_zh or "").strip()
        dev = str(developer or "").strip()
        eng = str(engine or "").strip()
        rj = str(rj_code or "").strip().upper()
        cov = str(cover_url or "").strip()
        src = str(source or "user").strip() or "user"
        now = int(time.time())

        all_aliases = []
        for cand, atype in [
            (canon, "original"),
            (tzh, "zh"),
            *((str(a).strip(), "alias") for a in (aliases or [])),
        ]:
            if cand:
                all_aliases.append((cand, atype))

        ext_map = {}
        for raw_source, raw_id in [*(external_ids or {}).items(), ("dlsite", rj), ("steam", steam_app_id)]:
            esrc = str(raw_source or "").strip().lower()
            eid = _external_id_key(esrc, str(raw_id or "").strip())
            if not esrc or not eid:
                continue
            previous = ext_map.setdefault(esrc, eid)
            if previous != eid:
                raise ValueError(f"同一来源的作品编号冲突：{esrc}")
        rj = rj or _dlsite_code(ext_map.get("dlsite", ""))

        self._ensure_init()
        with self._connect() as conn:
            # Serialize ownership checks and writes across catalog instances.
            conn.execute("BEGIN IMMEDIATE")
            owners = {gid for esrc, eid in ext_map.items() for gid in self._id_owners(conn, esrc, eid)}
            if len(owners) > 1:
                raise ValueError("作品编号分别指向多条目录记录，无法合并")
            if owners:
                gid = owners.pop()
                prev = conn.execute("SELECT * FROM catalog_games WHERE id = ?", (gid,)).fetchone()
                if prev is None:
                    raise ValueError("作品编号指向不存在的目录记录")
                for esrc, known in self._ids_for_work(conn, prev).items():
                    if len(known) != 1:
                        raise ValueError(f"已登记的作品编号冲突：{esrc}")
                    registered_id = next(iter(known))
                    if esrc in ext_map and ext_map[esrc] != registered_id:
                        raise ValueError(f"已登记的作品编号冲突：{esrc}")
                    if esrc not in ext_map and self._id_owners(conn, esrc, registered_id) - {gid}:
                        raise ValueError(f"作品编号已属于其他目录记录：{esrc}")
                    ext_map[esrc] = registered_id
                rj = rj or prev["rj_code"] or _dlsite_code(ext_map.get("dlsite", ""))
            else:
                prev = self._find_provisional_work(conn, canon, dev, bool(ext_map))

            if prev:
                gid = prev["id"]
                canon = prev["canonical_title"] or canon
                tzh = tzh or prev["title_zh"]
                dev = dev or prev["developer"]
                eng = eng or prev["engine"]
                cov = cov or prev["cover_url"]
            else:
                seed = rj or normalize_title_key(canon) or canon
                if ext_map and not rj:
                    id_source, external_id = min(ext_map.items())
                    seed = f"{id_source}:{external_id}"
                gid = _make_work_id(seed)
                suffix = 1
                while conn.execute("SELECT 1 FROM catalog_games WHERE id = ?", (gid,)).fetchone():
                    gid = _make_work_id(f"{seed}:{suffix}")
                    suffix += 1

            conn.execute(
                """
                INSERT INTO catalog_games
                (id, canonical_title, title_zh, developer, engine, rj_code, cover_url, source, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    canonical_title = excluded.canonical_title, title_zh = excluded.title_zh,
                    developer = excluded.developer, engine = excluded.engine, rj_code = excluded.rj_code,
                    cover_url = excluded.cover_url, source = excluded.source, updated_at = excluded.updated_at
                """,
                (gid, canon, tzh, dev, eng, rj, cov, src, now),
            )

            for cand, atype in all_aliases:
                nk = normalize_title_key(cand)
                if nk:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO catalog_aliases (norm_key, alias, game_id, alias_type)
                        VALUES (?, ?, ?, ?)
                        """,
                        (nk, cand, gid, atype),
                    )
                pk = parse_release_name(cand).get("normalized_key") or ""
                if pk and pk != nk:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO catalog_aliases (norm_key, alias, game_id, alias_type)
                        VALUES (?, ?, ?, 'normalized')
                        """,
                        (pk, cand, gid),
                    )

            for esrc, eid in ext_map.items():
                conn.execute(
                    """
                    INSERT INTO catalog_external_ids (source, external_id, game_id)
                    VALUES (?, ?, ?)
                    ON CONFLICT(source, external_id) DO NOTHING
                    """,
                    (esrc, eid, gid),
                )

            row = conn.execute("SELECT * FROM catalog_games WHERE id = ?", (gid,)).fetchone()
            return self._hydrate(conn, row)

    def lookup_by_alias(self, text: str) -> list[dict]:
        """按名称或目录名标准化键查询本地名称库，返回匹配作品列表。"""
        if not isinstance(text, str) or not text.strip():
            return []
        self._ensure_init()
        keys = set()
        nk = normalize_title_key(text)
        if nk:
            keys.add(nk)
        pk = parse_release_name(text).get("normalized_key") or ""
        if pk:
            keys.add(pk)
        if not keys:
            return []
        placeholders = ",".join("?" for _ in keys)
        with self._connect() as conn:
            gids = [
                r["game_id"]
                for r in conn.execute(
                    f"SELECT DISTINCT game_id FROM catalog_aliases WHERE norm_key IN ({placeholders})",
                    tuple(keys),
                ).fetchall()
            ]
            out = []
            for gid in gids:
                row = conn.execute("SELECT * FROM catalog_games WHERE id = ?", (gid,)).fetchone()
                if row:
                    out.append(self._hydrate(conn, row))
            return out

    def lookup_by_external_id(self, source: str, external_id: str) -> dict | None:
        if not source or not external_id:
            return None
        self._ensure_init()
        with self._connect() as conn:
            owners = self._id_owners(conn, source.strip().lower(), external_id.strip())
            if len(owners) != 1:
                return None
            row = conn.execute("SELECT * FROM catalog_games WHERE id = ?", (owners.pop(),)).fetchone()
            return self._hydrate(conn, row) if row else None

    def search(self, query: str = "", rj_code: str = "", limit: int = 12) -> list[dict]:
        """模糊搜索本地游戏名称库（支持中文译名、原名、别名与 RJ 号）。"""
        self._ensure_init()
        q = str(query or "").strip()
        rj = str(rj_code or "").strip().upper()
        seen_ids = []
        with self._connect() as conn:
            if rj:
                for r in conn.execute(
                    "SELECT id FROM catalog_games WHERE rj_code = ?", (rj,)
                ).fetchall():
                    if r["id"] not in seen_ids:
                        seen_ids.append(r["id"])
            if q:
                nk = normalize_title_key(q)
                if nk:
                    for r in conn.execute(
                        "SELECT DISTINCT game_id FROM catalog_aliases WHERE norm_key = ? LIMIT ?",
                        (nk, limit),
                    ).fetchall():
                        if r["game_id"] not in seen_ids:
                            seen_ids.append(r["game_id"])
                if len(q) >= 4:
                    like = f"%{q}%"
                    for r in conn.execute(
                        """
                        SELECT id FROM catalog_games
                        WHERE canonical_title LIKE ? OR title_zh LIKE ? OR developer LIKE ? OR rj_code LIKE ?
                        ORDER BY updated_at DESC LIMIT ?
                        """,
                        (like, like, like, like, limit),
                    ).fetchall():
                        if r["id"] not in seen_ids:
                            seen_ids.append(r["id"])
                    for r in conn.execute(
                        "SELECT DISTINCT game_id FROM catalog_aliases WHERE alias LIKE ? LIMIT ?",
                        (like, limit),
                    ).fetchall():
                        if r["game_id"] not in seen_ids:
                            seen_ids.append(r["game_id"])

            out = []
            for gid in seen_ids[:limit]:
                row = conn.execute("SELECT * FROM catalog_games WHERE id = ?", (gid,)).fetchone()
                if row:
                    out.append(self._hydrate(conn, row))
            return out

    def record_from_project(self, proj) -> dict | None:
        """从已有 Project 沉淀作品名称/译名/别名/RJ 号到本地名称库。"""
        m = proj.meta
        original = str(m.get("original_title") or "").strip()
        name = str(m.get("name") or "").strip()
        tzh = (m.get("title_zh") or "").strip()
        aliases = list(m.get("aliases") or [])
        if m.get("title_zh_kind") == "machine" and tzh:
            machine_key = normalize_title_key(tzh) or tzh
            aliases = [a for a in aliases if (normalize_title_key(a) or str(a).strip()) != machine_key]
            if (normalize_title_key(original) or original) == machine_key:
                original = ""
            if (normalize_title_key(name) or name) == machine_key:
                name = ""
            tzh = ""
        canon = original or name
        if not canon and not tzh:
            return None
        if name and name not in aliases:
            aliases.append(name)
        cover_source = str(m.get("cover_source") or "").strip().lower()
        cover_url = "" if cover_source == "manual" or cover_source.startswith("bing_") else m.get("cover_url_remote")
        ext_ids = m.get("external_ids") if isinstance(m.get("external_ids"), dict) else {}
        return self.upsert_work(
            canonical_title=canon or tzh,
            title_zh=tzh,
            developer=str(m.get("developer") or "").strip(),
            engine=str(m.get("engine") or "").strip(),
            rj_code=str(m.get("rj_code") or "").strip().upper(),
            steam_app_id=str(m.get("steam_app_id") or "").strip(),
            cover_url=str(cover_url or "").strip(),
            source="local_project",
            aliases=aliases,
            external_ids=ext_ids,
        )

    def count(self) -> int:
        self._ensure_init()
        with self._connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM catalog_games").fetchone()[0])

    def remove_local_project_work(self, meta: dict, *, clear_all_local: bool = False) -> int:
        """移出项目时清理对应的无外部权威 ID 本地缓存记录（库已清空时重置全部 local_project）。"""
        self._ensure_init()
        target_keys: set[str] = set()
        if not clear_all_local and isinstance(meta, dict):
            for f in ("original_title", "name", "title_zh"):
                v = str(meta.get(f) or "").strip()
                if v:
                    nk = normalize_title_key(v)
                    if nk:
                        target_keys.add(nk)
        removed = 0
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT id, canonical_title, title_zh, rj_code, source FROM catalog_games"
            ).fetchall()
            for r in rows:
                if r["source"] != "local_project" or (r["rj_code"] or "").strip():
                    continue
                has_ext = conn.execute(
                    "SELECT 1 FROM catalog_external_ids WHERE game_id = ? LIMIT 1",
                    (r["id"],),
                ).fetchone()
                if has_ext:
                    continue
                should_del = clear_all_local
                if not should_del and target_keys:
                    c_keys = {
                        normalize_title_key(str(r["canonical_title"] or "")),
                        normalize_title_key(str(r["title_zh"] or "")),
                    }
                    c_keys.discard("")
                    should_del = bool(c_keys & target_keys)
                if should_del:
                    conn.execute("DELETE FROM catalog_aliases WHERE game_id = ?", (r["id"],))
                    conn.execute("DELETE FROM catalog_external_ids WHERE game_id = ?", (r["id"],))
                    conn.execute("DELETE FROM catalog_games WHERE id = ?", (r["id"],))
                    removed += 1
        return removed


def get_default_catalog() -> GameCatalog:
    return GameCatalog(default_catalog_path())
