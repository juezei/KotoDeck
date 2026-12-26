"""按提取顺序分页，用候选与筛选条件摘要校验应用请求。"""
import hashlib
import json

from core.common import load_json, validate
from core.library.translation_memory import infer_series_key, lookup_memory_batch, rank_memory

DEFAULT_SCOPES = ("project", "series", "global")


class StalePreview(ValueError):
    pass


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def first_contexts(scenes):
    first = {}
    for scene in scenes:
        sid = str(scene.get("scene_id") or scene.get("id") or "")
        for entry in scene.get("entries") or []:
            if isinstance(entry, dict) and (src := entry.get("text")) and src not in first:
                first[src] = (sid, str(entry.get("speaker") or ""))
    return first


def memory_hits(proj, keys, meta, scopes, series, db_path=None):
    engine = meta.get("engine")
    lang = meta.get("source_lang") or "auto"
    for src, rows in lookup_memory_batch(proj.id, keys, scopes, series, db_path):
        valid = [r for r in rows if not validate(src, r[2], engine=engine, source_lang=lang)]
        if valid:
            yield src, valid


def preview_page(proj, *, scopes=DEFAULT_SCOPES, series_key="", limit=200, page=1,
                 query="", exact_src="", db_path=None):
    meta = proj.meta
    series = infer_series_key(proj, series_key)
    sources = proj.extracted_sources()
    missing = set(sources) - proj.get_nonempty_cached_keys(sources)
    unlocked = missing - proj.get_locked_keys()
    keys = [s for s in sources if s in unlocked and (not exact_src or s == exact_src)]
    first = first_contexts(load_json(proj.contexts_path, {}).get("scenes") or [])
    limit = max(1, int(limit or 200))
    page = max(1, int(page))
    start = (page - 1) * limit
    query = query.strip().casefold()
    version = hashlib.sha256(digest([
        proj.id, meta.get("active_installation_id"), meta.get("game_dir"), meta.get("engine"),
        meta.get("source_lang"), scopes, series, query, exact_src, page, limit, keys,
    ]).encode())
    by_scope = dict.fromkeys(DEFAULT_SCOPES, 0)
    pages = {"auto_reusable": [], "needs_confirm": []}
    counts = dict.fromkeys(pages, 0)
    for src, rows in memory_hits(proj, keys, meta, scopes, series, db_path):
        if query and query not in src.casefold() and not any(query in r[2].casefold() for r in rows):
            continue
        scene, speaker = first.get(src, ("", ""))
        version.update(digest([src, scene, speaker, rows]).encode())
        hit = rank_memory(src, rows, meta.get("engine"), scene, speaker)
        kind = "needs_confirm" if hit["needs_confirm"] else "auto_reusable"
        by_scope[hit["best"]["scope"]] += 1
        if start <= counts[kind] < start + limit:
            hit.pop("distinct_translations")
            hit.pop("matched")
            hit.update(scene_id=scene, speaker=speaker, candidates=hit["candidates"][:6])
            pages[kind].append(hit)
        counts[kind] += 1
    return {
        **pages, "page": page, "limit": limit, "series_key": series, "missing_total": len(missing),
        "counts": {**counts, "matched": sum(counts.values()), "by_scope": by_scope},
        "remaining": {key: max(0, count - start - limit) for key, count in counts.items()},
        "preview_token": version.hexdigest(),
    }


def check_selection(preview, token, items):
    if not token or preview["preview_token"] != token:
        raise StalePreview("预览已过期，请重新扫描可复用记忆")
    choices = {(row["src"], cand["dst"], cand["scope"])
               for kind in ("auto_reusable", "needs_confirm") for row in preview[kind]
               for cand in (row["candidates"] if row["needs_confirm"] else [row["best"]])}
    seen = set()
    for item in items:
        if not isinstance(item, dict) or not all(isinstance(item.get(k), str) for k in ("src", "dst", "scope")):
            raise ValueError("请提供原文、译文及记忆来源")
        src = item["src"]
        if src in seen or (src, item["dst"], item["scope"]) not in choices:
            raise StalePreview("所选条目重复或已不在本页预览中，请重新扫描")
        seen.add(src)
