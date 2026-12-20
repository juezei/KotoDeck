"""B4 本地项目、系列、全局三层翻译记忆库：支持来源追溯与短句/多义词结合场景确认。"""
from __future__ import annotations

from contextlib import contextmanager
import os
import re
import sqlite3
import threading
import time

from core.common import get_token_regex, load_json, unique_source_texts, validate
import core.library.project as project_mod
from core.library.scrape_matcher import normalize_developer, parse_work_title
from core.library.version_history import record_batch_revisions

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
    key = str(src or "")
    m = proj.meta or {}
    engine = (m.get("engine") or "").strip().lower() or None
    skey = infer_series_key(proj, series_key)
    short_flag = is_short_utterance(key, engine=engine)

    scope_rank = {"project": 0, "series": 1, "global": 2}
    allowed = [s for s in scopes if s in scope_rank]
    if not key or not allowed:
        return {
            "src": key, "matched": False, "best": None, "candidates": [],
            "is_short": short_flag, "is_polysemous": False,
            "needs_confirm": False, "confirm_reason": "",
        }

    path = db_path or get_tm_db_path()
    if not os.path.isfile(path):
        return {
            "src": key, "matched": False, "best": None, "candidates": [],
            "is_short": short_flag, "is_polysemous": False,
            "needs_confirm": False, "confirm_reason": "",
        }

    clauses = []
    params: list = [key]
    for sc in allowed:
        if sc == "project":
            clauses.append("(scope = 'project' AND scope_key = ?)")
            params.append(proj.id)
        elif sc == "series" and skey:
            clauses.append("(scope = 'series' AND scope_key = ?)")
            params.append(skey)
        elif sc == "global":
            clauses.append("(scope = 'global' AND scope_key = '*')")
    if not clauses:
        return {
            "src": key, "matched": False, "best": None, "candidates": [],
            "is_short": short_flag, "is_polysemous": False,
            "needs_confirm": False, "confirm_reason": "",
        }

    with _connect_tm(path) as conn:
        rows = conn.execute(
            f"""
            SELECT scope, scope_key, dst, source, source_project_id, source_project_name,
                   scene_id, speaker, hit_count, updated_at
            FROM tm_entries
            WHERE src = ? AND ({' OR '.join(clauses)})
            """,
            params,
        ).fetchall()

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


def preview_project_tm_reuse(
    proj,
    *,
    scopes: tuple[str, ...] = ("project", "series", "global"),
    series_key: str = "",
    limit: int = 200,
    db_path: str | None = None,
) -> dict:
    """扫描项目未翻原文，按三层记忆匹配并拆分为「可直接复用」与「短句/多义词待场景确认」。"""
    dc = load_json(proj.contexts_path, {"scenes": []})
    ui = load_json(proj.ui_path, {"items": []})
    srcs = unique_source_texts(dc, ui)
    cache = proj.load_cache()

    # 收集每个原文首次出现的场景与说话人，供展示语境
    first_ctx: dict[str, dict] = {}
    for sc in dc.get("scenes") or []:
        sid = str(sc.get("scene_id") or sc.get("id") or "")
        for e in sc.get("entries") or []:
            if isinstance(e, dict) and e.get("text") and e["text"] not in first_ctx:
                first_ctx[e["text"]] = {"scene_id": sid, "speaker": str(e.get("speaker") or "")}

    auto_reusable = []
    needs_confirm = []
    by_scope = {"project": 0, "series": 0, "global": 0}
    missing_total = 0

    for s in srcs:
        if s in cache and cache[s]:
            continue
        missing_total += 1
        ctx = first_ctx.get(s) or {}
        hit = lookup_tiered_memory(
            proj, s, scopes=scopes, series_key=series_key,
            scene_id=ctx.get("scene_id", ""), speaker=ctx.get("speaker", ""), db_path=db_path,
        )
        if not hit["matched"]:
            continue
        best = hit["best"]
        by_scope[best["scope"]] = by_scope.get(best["scope"], 0) + 1
        row = {
            "src": s,
            "scene_id": ctx.get("scene_id", ""),
            "speaker": ctx.get("speaker", ""),
            "best": best,
            "candidates": hit["candidates"][:6],
            "is_short": hit["is_short"],
            "is_polysemous": hit["is_polysemous"],
            "needs_confirm": hit["needs_confirm"],
            "confirm_reason": hit["confirm_reason"],
        }
        if hit["needs_confirm"]:
            needs_confirm.append(row)
        else:
            auto_reusable.append(row)

    lim = max(1, int(limit or 200))
    return {
        "series_key": infer_series_key(proj, series_key),
        "missing_total": missing_total,
        "counts": {
            "matched": len(auto_reusable) + len(needs_confirm),
            "auto_reusable": len(auto_reusable),
            "needs_confirm": len(needs_confirm),
            "by_scope": by_scope,
        },
        "auto_reusable": auto_reusable[:lim],
        "needs_confirm": needs_confirm[:lim],
    }


def apply_tm_reuse(
    proj,
    items: list[dict],
    *,
    respect_locked: bool = True,
    label: str = "翻译记忆分层复用",
) -> dict:
    """应用已确认的记忆复用条目，写入词库并自动记录整批版本历史（支持一键整批撤销）。"""
    engine = (proj.meta.get("engine") or "").strip().lower() or None
    src_lang = (proj.meta.get("source_lang") or "auto").strip() or "auto"
    cur_cache = proj.load_cache()
    cur_meta = proj.get_cache_meta()
    locked = proj.get_locked_keys() if respect_locked else set()

    to_write: dict[str, str] = {}
    changes: list[dict] = []
    skipped = 0

    for it in items or []:
        if not isinstance(it, dict):
            continue
        src = it.get("src")
        dst = it.get("dst")
        if not isinstance(src, str) or not isinstance(dst, str) or not src or not dst.strip():
            skipped += 1
            continue
        if respect_locked and src in locked:
            skipped += 1
            continue
        if validate(src, dst, engine=engine, source_lang=src_lang):
            skipped += 1
            continue
        scope = str(it.get("scope") or "tm").strip()
        src_tag = f"tm:{scope}"
        prev_dst = cur_cache.get(src)
        prev_m = cur_meta.get(src) or {}
        to_write[src] = dst
        changes.append({
            "src": src,
            "old_dst": prev_dst,
            "new_dst": dst,
            "old_source": prev_m.get("source", ""),
            "new_source": src_tag,
            "old_status": prev_m.get("status", ""),
            "new_status": "auto",
        })

    batch_id = ""
    if to_write:
        proj.update_cache(to_write, source="tm", status="auto", respect_locked=respect_locked, return_dict=False)
        batch_id = record_batch_revisions(proj, changes, action="tm_reuse", label=label, source="tm")

    return {
        "ok": True,
        "applied": len(to_write),
        "skipped": skipped,
        "batch_id": batch_id,
    }
