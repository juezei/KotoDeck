"""B4 本地项目、系列、全局三层翻译记忆库：支持来源追溯与短句/多义词结合场景确认。"""
from __future__ import annotations

from contextlib import contextmanager
import os
import re
import sqlite3
import threading
import time

from core.common import get_token_regex, validate
import core.library.project as project_mod
from core.library.scrape_matcher import normalize_developer, parse_work_title
from core.library.project_cache import get_cache_lock
from core.library.version_history import record_batch_revisions, history_with_cache

TM_DB_FILENAME = "_translation_memory.db"
SHORT_CJK_MAX_CHARS = 6
SHORT_LATIN_MAX_WORDS = 3
_CJK_OR_KANA_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]")
_PUNCT_STRIP_RE = re.compile(r"[\s。、．，,.!！?？…—―\-「」『』（）()【】\"'~～・]+")
_TM_LOCK = threading.RLock()

_TM_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS tm_entries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scope TEXT NOT NULL,
    scope_key TEXT NOT NULL,
    src TEXT NOT NULL,
    dst TEXT NOT NULL,
    source TEXT DEFAULT 'llm',
    source_project_id TEXT DEFAULT '',
    source_project_name TEXT DEFAULT '',
    scene_id TEXT DEFAULT '',
    speaker TEXT DEFAULT '',
    engine TEXT DEFAULT '',
    hit_count INTEGER NOT NULL DEFAULT 1,
    updated_at INTEGER NOT NULL,
    UNIQUE(scope, scope_key, src, dst, scene_id, speaker)
);
CREATE INDEX IF NOT EXISTS idx_tm_src_scope ON tm_entries(src, scope, scope_key);
"""


from core.storage_paths import get_tm_db_path as _resolve_tm_db_path


def get_tm_db_path(projects_dir: str | None = None) -> str:
    root = projects_dir or project_mod.PROJECTS_DIR
    return _resolve_tm_db_path(root)


@contextmanager
def _connect_tm(db_path: str | None = None):
    path = db_path or get_tm_db_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with _TM_LOCK:
        conn = sqlite3.connect(path, timeout=20.0)
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.executescript(_TM_SCHEMA_SQL)
            with conn:
                yield conn
        finally:
            conn.close()


def infer_series_key(proj, explicit_series: str = "") -> str:
    """推导作品所属系列标识：优先使用显式 series，其次使用 规范化作品基名 + 开发商。"""
    s = (explicit_series or "").strip()
    if s:
        return s.lower()
    m = proj.meta or {}
    meta_series = str(m.get("series") or "").strip()
    if meta_series:
        return meta_series.lower()
    title = str(m.get("original_title") or m.get("name") or m.get("title_zh") or "").strip()
    parsed = parse_work_title(title)
    base = parsed.get("base") or ""
    dev = normalize_developer(str(m.get("developer") or ""))
    if base and dev:
        return f"{dev}:{base}"
    return base or dev or ""


def is_short_utterance(src: str, *, engine: str | None = None) -> bool:
    """判断原文是否为高度依赖语境的短句（如「はい。」「ありがとう」「Back」）。"""
    if not isinstance(src, str):
        return False
    plain = get_token_regex(engine).sub(" ", src)
    core = _PUNCT_STRIP_RE.sub("", plain).strip()
    if not core:
        return True
    if _CJK_OR_KANA_RE.search(core):
        return len(core) <= SHORT_CJK_MAX_CHARS
    words = [w for w in re.split(r"\s+", plain.strip()) if w]
    return len(words) <= SHORT_LATIN_MAX_WORDS


def record_to_translation_memory(
    proj,
    mapping: dict[str, str],
    *,
    source: str = "llm",
    series_key: str = "",
    scene_id: str = "",
    speaker: str = "",
    promote_series: bool = True,
    promote_global: bool = True,
    db_path: str | None = None,
) -> int:
    """将有效译文写入本地项目、系列、全局三层记忆库，记录来源项目、场景与说话人。"""
    if not mapping:
        return 0
    m = proj.meta or {}
    engine = (m.get("engine") or "").strip().lower() or None
    src_lang = (m.get("source_lang") or "auto").strip() or "auto"
    pname = str(m.get("title_zh") or m.get("name") or proj.id).strip()
    skey = infer_series_key(proj, series_key)
    now = int(time.time())

    scopes: list[tuple[str, str]] = [("project", proj.id)]
    if promote_series and skey:
        scopes.append(("series", skey))
    if promote_global:
        scopes.append(("global", "*"))

    rows = []
    for k, v in mapping.items():
        if not isinstance(k, str) or not isinstance(v, str) or not k.strip() or not v.strip():
            continue
        if validate(k, v, engine=engine, source_lang=src_lang):
            continue
        for sc_name, sc_key in scopes:
            rows.append((
                sc_name, sc_key, k, v, str(source or "llm"),
                proj.id, pname, str(scene_id or ""), str(speaker or ""), engine or "", now,
            ))
    if not rows:
        return 0

    with _connect_tm(db_path) as conn:
        conn.executemany(
            """
            INSERT INTO tm_entries
            (scope, scope_key, src, dst, source, source_project_id, source_project_name, scene_id, speaker, engine, hit_count, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
            ON CONFLICT(scope, scope_key, src, dst, scene_id, speaker) DO UPDATE SET
                hit_count = tm_entries.hit_count + 1,
                source = excluded.source,
                source_project_id = excluded.source_project_id,
                source_project_name = excluded.source_project_name,
                updated_at = excluded.updated_at
            """,
            rows,
        )
    return len(rows)


def sync_project_to_tm(proj, *, series_key: str = "", db_path: str | None = None) -> dict:
    """将当前项目词库（含全局词条与上下文覆盖层）沉淀到项目/系列/全局记忆库。"""
    cache = proj.load_cache(exclude_sources=("ocr",))
    meta_map = proj.get_cache_meta()
    by_src_tag: dict[str, dict[str, str]] = {}
    for k, v in cache.items():
        st = (meta_map.get(k) or {}).get("source", "imported")
        by_src_tag.setdefault(st, {})[k] = v

    written = 0
    for st, mp in by_src_tag.items():
        written += record_to_translation_memory(
            proj, mp, source=st, series_key=series_key, db_path=db_path
        )
    for row in proj.list_context_entries(limit=5000):
        written += record_to_translation_memory(
            proj,
            {row["src"]: row["dst"]},
            source=row.get("source") or "manual",
            series_key=series_key,
            scene_id=row.get("scene_id") or "",
            speaker=row.get("speaker") or "",
            db_path=db_path,
        )
    return {
        "ok": True,
        "series_key": infer_series_key(proj, series_key),
        "entries_synced": len(cache),
        "records_written": written,
    }


def lookup_tiered_memory(
    proj,
    src: str,
    *,
    scopes: tuple[str, ...] = ("project", "series", "global"),
    series_key: str = "",
    scene_id: str = "",
    speaker: str = "",
    db_path: str | None = None,
) -> dict:
    """按 project → series → global 分层检索翻译记忆，标注短句/多义词场景确认需求。"""
    key = str(src or '')
    hits = lookup_memory_batch(proj.id, [key], scopes, infer_series_key(proj, series_key), db_path)
    rows = next(hits, (None, []))[1]
    hits.close()
    return rank_memory(key, rows, proj.meta.get('engine'), scene_id, speaker)


def lookup_memory_batch(project_id, keys, scopes, series_key, db_path=None):
    """按提取顺序分块查询，只为当前块保留候选译文。"""
    path = db_path or get_tm_db_path()
    scope_keys = {'project': project_id, 'series': series_key, 'global': '*'}
    allowed = [(scope, value) for scope, value in scope_keys.items() if scope in scopes and value]
    if not keys or not allowed or not os.path.isfile(path):
        return
    clauses = ' OR '.join('(scope = ? AND scope_key = ?)' for _ in allowed)
    params = [value for pair in allowed for value in pair]
    with _connect_tm(path) as conn:
        for start in range(0, len(keys), 400):
            chunk = keys[start:start + 400]
            placeholders = ','.join('?' for _ in chunk)
            rows = conn.execute(f"""
                SELECT src, scope, scope_key, dst, source, source_project_id, source_project_name,
                       scene_id, speaker, hit_count, updated_at
                FROM tm_entries WHERE src IN ({placeholders}) AND ({clauses}) ORDER BY id
            """, [*chunk, *params])
            grouped = {}
            for key, *row in rows:
                grouped.setdefault(key, []).append(row)
            for key in chunk:
                if key in grouped:
                    yield key, grouped[key]


def rank_memory(key, rows, engine, scene_id, speaker):
    short_flag = is_short_utterance(key, engine=engine)
    scope_rank = {"project": 0, "series": 1, "global": 2}
    if not rows:
        return {
            "src": key, "matched": False, "best": None, "candidates": [],
            "is_short": short_flag, "is_polysemous": False,
            "needs_confirm": False, "confirm_reason": "",
        }

    # 按 层级优先级 > 场景/说话人匹配 > 人工来源 > 命中次数 > 更新时间 排序
    candidates = []
    for r in rows:
        sc, sc_key, dst, src_tag, spid, spname, r_scene, r_spk, hits, upd = r
        scene_match = bool(scene_id and r_scene and r_scene == scene_id)
        spk_match = bool(speaker and r_spk and r_spk == speaker)
        candidates.append({
            "scope": sc,
            "scope_key": sc_key,
            "dst": dst,
            "source": src_tag or "llm",
            "source_project_id": spid or "",
            "source_project_name": spname or spid or "",
            "scene_id": r_scene or "",
            "speaker": r_spk or "",
            "scene_match": scene_match,
            "speaker_match": spk_match,
            "hit_count": int(hits or 1),
            "updated_at": int(upd or 0),
        })

    candidates.sort(key=lambda c: (
        scope_rank.get(c["scope"], 9),
        not c["scene_match"],
        not c["speaker_match"],
        c["source"] != "manual",
        -c["hit_count"],
        -c["updated_at"],
    ))

    # 合并同译文候选（保留最高优先级来源），用于判断多义词
    distinct_dsts = list(dict.fromkeys(c["dst"] for c in candidates))
    is_polysemous = len(distinct_dsts) > 1

    best = candidates[0]
    exact_context_hit = bool(scene_id and best["scene_match"] and (not speaker or best["speaker_match"]))
    reasons = []
    if is_polysemous:
        reasons.append(f"多义词/多译法（共 {len(distinct_dsts)} 种候选），请结合场景确认")
    if short_flag and not exact_context_hit:
        reasons.append("短句高度依赖语境，建议结合当前场景与说话人确认")
    needs_confirm = bool(reasons)

    return {
        "src": key,
        "matched": True,
        "best": best,
        "candidates": candidates[:12],
        "distinct_translations": distinct_dsts,
        "is_short": short_flag,
        "is_polysemous": is_polysemous,
        "needs_confirm": needs_confirm,
        "confirm_reason": "；".join(reasons),
    }


def preview_project_tm_reuse(proj, **options):
    from core.library.tm_preview import preview_page
    with get_cache_lock(proj.id):
        return preview_page(proj, **options)


def apply_tm_reuse(proj, items: list[dict], *, respect_locked=True, label="翻译记忆分层复用",
                   preview_token=None, **options):
    """保留旧版调用参数，记忆复用只填补未译且未锁定的条目。"""
    from core.library.tm_preview import check_selection, preview_page
    with get_cache_lock(proj.id), _TM_LOCK:
        if preview_token is not None:
            check_selection(preview_page(proj, **options), preview_token, items)
        meta = proj.meta
        engine = meta.get("engine")
        lang = meta.get("source_lang") or "auto"
        selected = {}
        for item in items:
            if not isinstance(item, dict):
                continue
            src, dst = item.get("src"), item.get("dst")
            if not isinstance(src, str) or not src or src in selected:
                continue
            if not validate(src, dst, engine=engine, source_lang=lang):
                selected[src] = (dst, item.get("scope") or "tm")
        changes = []
        batch_id = ""
        with history_with_cache(proj) as conn:
            for src, (dst, scope) in selected.items():
                prev = conn.execute("SELECT dst, source, status FROM dict_db.entries WHERE src=?", (src,)).fetchone()
                if prev and (prev[0] or prev[1] == "manual" or prev[2] == "locked"):
                    continue
                changes.append({
                    "src": src, "old_dst": prev[0] if prev else None, "new_dst": dst,
                    "old_source": prev[1] if prev else "", "new_source": f"tm:{scope}",
                    "old_status": prev[2] if prev else "", "new_status": "auto",
                })
            if changes:
                now = int(time.time())
                conn.executemany(
                    "INSERT OR REPLACE INTO dict_db.entries (src, dst, source, status, updated_at) "
                    "VALUES (?, ?, 'tm', 'auto', ?)",
                    [(row["src"], row["new_dst"], now) for row in changes],
                )
                batch_id = record_batch_revisions(proj, changes, action="tm_reuse", label=label, source="tm", conn=conn)
        return {"ok": True, "applied": len(changes), "skipped": len(items) - len(changes), "batch_id": batch_id}
