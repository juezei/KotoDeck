"""本地轻量游戏名称库（SQLite WAL）：沉淀作品中译名、原名、别名与外部数据源 ID。

存储路径默认位于 `<DATA_ROOT>/cache/catalog/game_catalog.db`，
随 `core.common.PROJECTS_DIR` 自动隔离，不污染源码仓库。
"""
from contextlib import contextmanager, nullcontext
import hashlib
import json
import os
import sqlite3
import time

from core.library.catalog_identity import (
    external_id_key, id_owners, identity_conflicts, ids_for_work, list_conflicts, search_ids,
)
from core.library.name_parser import normalize_title_key, parse_release_name
from core.library.storage_migration import ensure_catalog_db_migrated
from core.library.store_provenance import catalog_sources, id_sources as project_id_sources
from core.storage_paths import get_catalog_db_path


def default_catalog_path(projects_dir: str | None = None) -> str:
    return get_catalog_db_path(projects_dir)


def _make_work_id(seed: str) -> str:
    return "work_" + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:12]


def _dlsite_code(external_id: str) -> str:
    if external_id and parse_release_name(external_id)["rj_code"] == external_id:
        return external_id
    return ""


def _external_ids(external_ids, rj, steam_app_id):
    ext_map = {}
    for raw_source, raw_id in [*(external_ids or {}).items(), ("dlsite", rj), ("steam", steam_app_id)]:
        esrc = str(raw_source or "").strip().lower()
        eid = external_id_key(esrc, str(raw_id or "").strip())
        if not esrc or not eid:
            continue
        previous = ext_map.setdefault(esrc, eid)
        if previous != eid:
            raise ValueError(f"同一来源的作品编号冲突：{esrc}")
    return ext_map


def _resolve_owner(conn, ext_map):
    """预检与事务内复核共用相同规则，补齐同一记录的其他编号。"""
    owners = {gid for esrc, eid in ext_map.items() for gid in id_owners(conn, esrc, eid)}
    if len(owners) > 1:
        raise ValueError("作品编号分别指向多条目录记录，无法合并")
    if owners:
        gid = owners.pop()
        prev = conn.execute("SELECT * FROM catalog_games WHERE id = ?", (gid,)).fetchone()
        if prev is None:
            raise ValueError("作品编号指向不存在的目录记录")
        for esrc, known in ids_for_work(conn, prev).items():
            if len(known) != 1:
                raise ValueError(f"已登记的作品编号冲突：{esrc}")
            registered_id = next(iter(known))
            if esrc in ext_map and ext_map[esrc] != registered_id:
                raise ValueError(f"已登记的作品编号冲突：{esrc}")
            if esrc not in ext_map and id_owners(conn, esrc, registered_id) - {gid}:
                raise ValueError(f"作品编号已属于其他目录记录：{esrc}")
            ext_map[esrc] = registered_id
        return prev
    return None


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

    def _hydrate(self, conn, row, ids_by_source) -> dict:
        gid = row["id"]
        aliases = [
            r["alias"]
            for r in conn.execute(
                "SELECT alias FROM catalog_aliases WHERE game_id = ? ORDER BY alias",
                (gid,),
            ).fetchall()
        ]
        ext_ids = {source: next(iter(ids)) for source, ids in ids_by_source.items()}
        try:
            evidence = json.loads(row["title_zh_evidence"])
        except (TypeError, ValueError):
            evidence = []
        if not isinstance(evidence, list):
            evidence = []
        return {
            "id": gid,
            "canonical_title": row["canonical_title"],
            "original_title": row["canonical_title"],
            "title_zh": row["title_zh"],
            "title_zh_kind": row["title_zh_kind"] or ("unknown" if row["title_zh"] else ""),
            "title_zh_source": row["title_zh_source"],
            "title_zh_evidence": [entry for entry in evidence if isinstance(entry, dict)],
            "developer": row["developer"],
            "engine": row["engine"],
            "rj_code": _dlsite_code(ext_ids.get("dlsite", "")) or row["rj_code"],
            "steam_app_id": ext_ids.get("steam", ""),
            "cover_url": row["cover_url"],
            "source": row["source"],
            "aliases": aliases,
            "external_ids": ext_ids,
            "id_sources": catalog_sources(ext_ids, row["id_sources"]),
            "updated_at": row["updated_at"],
        }

    def list_conflicts(self) -> list[dict]:
        self._ensure_init()
        with self._connect() as conn:
            conn.execute("BEGIN")
            return list_conflicts(conn)

    def lookup_by_work_id(self, work_id: str) -> dict | None:
        self._ensure_init()
        with self._connect() as conn:
            conn.execute("BEGIN")
            return self._lookup(conn, work_id)

    def _lookup(self, conn, gid: str) -> dict | None:
        row = conn.execute("SELECT * FROM catalog_games WHERE id = ?", (gid,)).fetchone()
        if not row:
            return None
        ids = ids_for_work(conn, row)
        if identity_conflicts(conn, row, ids):
            return None
        return self._hydrate(conn, row, ids)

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
        title_zh_kind: str = "",
        title_zh_source: str = "",
        title_zh_evidence: list[dict] | None = None,
        developer: str = "",
        engine: str = "",
        rj_code: str = "",
        steam_app_id: str = "",
        cover_url: str = "",
        source: str = "user",
        aliases: list[str] | None = None,
        external_ids: dict[str, str] | None = None,
        id_sources: dict | None = None,
    ) -> dict:
        """写入或合并一部作品及其别名/外部 ID 映射。"""
        canon = str(canonical_title or "").strip() or str(title_zh or "").strip()
        if not canon:
            raise ValueError("canonical_title 不能为空")
        tzh = str(title_zh or "").strip()
        kind = str(title_zh_kind or "").strip() if tzh else ""
        title_source = str(title_zh_source or "").strip() if tzh else ""
        evidence = json.dumps(title_zh_evidence if tzh and isinstance(title_zh_evidence, list) else [], ensure_ascii=False)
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

        ext_map = _external_ids(external_ids, rj, steam_app_id)
        rj = rj or _dlsite_code(ext_map.get("dlsite", ""))

        self._ensure_init()
        with self._connect() as conn:
            # Serialize ownership checks and writes across catalog instances.
            conn.execute("BEGIN IMMEDIATE")
            prev = _resolve_owner(conn, ext_map)
            if prev:
                rj = rj or prev["rj_code"] or _dlsite_code(ext_map.get("dlsite", ""))
            else:
                prev = self._find_provisional_work(conn, canon, dev, bool(ext_map))

            if prev:
                gid = prev["id"]
                canon = prev["canonical_title"] or canon
                # 仅补编号、封面或重复回灌旧项目时，保留与同一译名绑定的出处。
                same_title = tzh == prev["title_zh"]
                missing_kind = kind in ("", "unknown") and prev["title_zh_kind"] not in ("", "unknown")
                if not tzh or (same_title and missing_kind):
                    tzh = prev["title_zh"]
                    kind = prev["title_zh_kind"]
                    title_source = prev["title_zh_source"]
                    evidence = prev["title_zh_evidence"]
                elif same_title and kind == prev["title_zh_kind"]:
                    title_source = title_source or prev["title_zh_source"]
                    if title_source == prev["title_zh_source"] and evidence == "[]":
                        evidence = prev["title_zh_evidence"]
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

            sources = catalog_sources(ext_map, prev["id_sources"] if prev else "{}", id_sources)
            conn.execute(
                """
                INSERT INTO catalog_games
                (id, canonical_title, title_zh, developer, engine, rj_code, cover_url, source, updated_at,
                 title_zh_kind, title_zh_source, title_zh_evidence, id_sources)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    canonical_title = excluded.canonical_title, title_zh = excluded.title_zh,
                    title_zh_kind = excluded.title_zh_kind, title_zh_source = excluded.title_zh_source,
                    title_zh_evidence = excluded.title_zh_evidence,
                    id_sources = excluded.id_sources,
                    developer = excluded.developer, engine = excluded.engine, rj_code = excluded.rj_code,
                    cover_url = excluded.cover_url, source = excluded.source, updated_at = excluded.updated_at
                """,
                (gid, canon, tzh, dev, eng, rj, cov, src, now, kind, title_source, evidence,
                 json.dumps(sources, ensure_ascii=False)),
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
            return self._hydrate(conn, row, ids_for_work(conn, row))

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
            conn.execute("BEGIN")
            gids = conn.execute(
                f"SELECT DISTINCT game_id FROM catalog_aliases WHERE norm_key IN ({placeholders})", tuple(keys),
            )
            return [work for (gid,) in gids if (work := self._lookup(conn, gid))]

    def lookup_by_external_id(self, source: str, external_id: str) -> dict | None:
        if not source or not external_id or not external_id.strip():
            return None
        self._ensure_init()
        with self._connect() as conn:
            conn.execute("BEGIN")
            owners = id_owners(conn, source.strip().lower(), external_id.strip())
            return self._lookup(conn, owners.pop()) if len(owners) == 1 else None

    def search(self, query: str = "", rj_code: str = "", limit: int = 12) -> list[dict]:
        """按 RJ、精确别名、模糊标题顺序返回无编号歧义的记录。"""
        self._ensure_init()
        q = str(query or "").strip()
        rj = str(rj_code or "").strip().upper()
        seen = set()
        out = []
        with self._connect() as conn:
            conn.execute("BEGIN")
            for gid in search_ids(conn, q, normalize_title_key(q), rj):
                if len(out) >= limit:
                    break
                if gid in seen:
                    continue
                seen.add(gid)
                work = self._lookup(conn, gid)
                if work:
                    out.append(work)
        return out

    def check_project_ids(self, meta):
        ids = _external_ids(meta.get("external_ids"), meta.get("rj_code"), meta.get("steam_app_id"))
        if ids:
            self._ensure_init()
            with self._connect() as conn:
                _resolve_owner(conn, ids)

    def record_from_project(self, proj) -> dict | None:
        """从已有 Project 沉淀作品名称/译名/别名/RJ 号到本地名称库。"""
        with getattr(proj, "write_scope", nullcontext)():
            m = proj.meta
            from .id_evidence import conflicts, pending_sites
            from .title_candidates import needs_machine_review
            if conflicts(m) or pending_sites(m):
                return None
            original = str(m.get("original_title") or "").strip()
            name = str(m.get("name") or "").strip()
            tzh = (m.get("title_zh") or "").strip()
            aliases = list(m.get("aliases") or [])
            if needs_machine_review(m):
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
                title_zh_kind=m.get("title_zh_kind"),
                title_zh_source=m.get("title_zh_source"),
                title_zh_evidence=m.get("title_zh_evidence"),
                developer=str(m.get("developer") or "").strip(),
                engine=str(m.get("engine") or "").strip(),
                rj_code=str(m.get("rj_code") or "").strip().upper(),
                steam_app_id=str(m.get("steam_app_id") or "").strip(),
                cover_url=str(cover_url or "").strip(),
                source="local_project",
                aliases=aliases,
                external_ids=ext_ids,
                id_sources=project_id_sources(m),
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
