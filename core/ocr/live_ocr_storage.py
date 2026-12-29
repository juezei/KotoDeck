"""D2 局内连续 OCR 的区域记忆持久化、双语历史检索与校对回写。"""
from __future__ import annotations

from contextlib import nullcontext
import os
import time
import uuid
from typing import Any

from core.common import load_json, save_json, validate

REGIONS_FILENAME = "ocr_regions.json"
HISTORY_FILENAME = "ocr_history.json"
MAX_HISTORY_RECORDS = 500


def regions_path(proj) -> str:
    return os.path.join(proj.dir, REGIONS_FILENAME)


def history_path(proj) -> str:
    return os.path.join(proj.dir, HISTORY_FILENAME)


def normalize_box(box: Any) -> dict[str, int]:
    if isinstance(box, dict):
        x1, y1, x2, y2 = int(box["x1"]), int(box["y1"]), int(box["x2"]), int(box["y2"])
    elif isinstance(box, (list, tuple)) and len(box) == 4:
        x1, y1, x2, y2 = (int(v) for v in box)
    else:
        raise ValueError("识别区域坐标格式无效，需提供 {x1, y1, x2, y2}")
    lx1, lx2 = min(x1, x2), max(x1, x2)
    ly1, ly2 = min(y1, y2), max(y1, y2)
    if (lx2 - lx1) < 8 or (ly2 - ly1) < 8:
        raise ValueError("识别区域过小（宽高至少 8 像素）")
    return {"x1": lx1, "y1": ly1, "x2": lx2, "y2": ly2}


def list_ocr_regions(proj) -> dict[str, Any]:
    """读取当前游戏记忆的 OCR 识别区域列表及默认启用区域。"""
    p = regions_path(proj)
    if not os.path.isfile(p):
        return {"active_region_id": "", "regions": []}
    raw = load_json(p, {})
    if not isinstance(raw, dict):
        return {"active_region_id": "", "regions": []}
    regions = [dict(x) for x in (raw.get("regions") or []) if isinstance(x, dict) and x.get("id") and x.get("box")]
    active_id = str(raw.get("active_region_id") or "")
    if active_id and not any(r["id"] == active_id for r in regions):
        active_id = regions[0]["id"] if regions else ""
    return {"active_region_id": active_id, "regions": regions}


def _save_regions_file(proj, active_id: str, regions: list[dict[str, Any]]) -> dict[str, Any]:
    data = {
        "schema_version": 1,
        "active_region_id": active_id,
        "regions": regions,
        "updated_at": int(time.time()),
    }
    save_json(regions_path(proj), data)
    return {"active_region_id": active_id, "regions": regions}


def save_ocr_region(
    proj,
    *,
    name: str,
    box: Any,
    region_id: str = "",
    activate: bool = True,
) -> dict[str, Any]:
    """为当前游戏保存或更新一个记忆 OCR 区域。"""
    clean_box = normalize_box(box)
    reg = list_ocr_regions(proj)
    regions = reg["regions"]
    now = int(time.time())
    rid = str(region_id or "").strip()
    clean_name = str(name or "").strip() or f"识别区域 {len(regions) + 1}"

    saved = None
    if rid:
        for item in regions:
            if item["id"] == rid:
                item["name"] = clean_name
                item["box"] = clean_box
                item["updated_at"] = now
                saved = dict(item)
                break
    if saved is None:
        rid = rid or f"reg_{now}_{uuid.uuid4().hex[:6]}"
        saved = {
            "id": rid,
            "name": clean_name,
            "box": clean_box,
            "created_at": now,
            "updated_at": now,
        }
        regions.append(saved)

    active_id = rid if (activate or not reg["active_region_id"]) else reg["active_region_id"]
    out = _save_regions_file(proj, active_id, regions)
    return {"region": saved, **out}


def set_active_ocr_region(proj, region_id: str) -> dict[str, Any]:
    rid = str(region_id or "").strip()
    reg = list_ocr_regions(proj)
    if not any(r["id"] == rid for r in reg["regions"]):
        raise ValueError(f"未找到 OCR 识别区域：{rid}")
    return _save_regions_file(proj, rid, reg["regions"])


def delete_ocr_region_entry(proj, region_id: str, on_reset=None) -> dict[str, Any]:
    rid = str(region_id or "").strip()
    reg = list_ocr_regions(proj)
    nxt = [r for r in reg["regions"] if r["id"] != rid]
    if len(nxt) == len(reg["regions"]):
        raise ValueError(f"未找到 OCR 识别区域：{rid}")
    active_id = reg["active_region_id"]
    if active_id == rid:
        active_id = nxt[0]["id"] if nxt else ""
    if callable(on_reset):
        on_reset(proj.id, rid)
    return _save_regions_file(proj, active_id, nxt)


def append_ocr_history(
    proj,
    *,
    src: str,
    dst: str,
    region_id: str,
    region_name: str,
    cache_hit: bool,
    source: str,
    cache_source: str = "",
) -> dict[str, Any]:
    with getattr(proj, "write_scope", nullcontext)():
        from core.library.runtime_sources import record
        if source != 'manual' and hasattr(proj, 'runtime_path'):
            record(proj, [src], 'ocr', region=region_id)
        p = history_path(proj)
        raw = load_json(p, {"items": []}) if os.path.isfile(p) else {"items": []}
        items = [x for x in (raw.get("items") or []) if isinstance(x, dict)]
        now = int(time.time())
        prev_corrected = False
        deduped = []
        for it in items:
            if it.get("src") == src:
                prev_corrected = prev_corrected or bool(it.get("corrected"))
            else:
                deduped.append(it)
        entry = {
            "id": f"ocr_{now}_{uuid.uuid4().hex[:6]}",
            "ts": now,
            "region_id": region_id,
            "region_name": region_name,
            "src": src,
            "dst": dst,
            "cache_hit": bool(cache_hit),
            "source": source,
            "cache_source": cache_source,
            "corrected": prev_corrected or (source == "manual"),
        }
        deduped.append(entry)
        items = deduped[-MAX_HISTORY_RECORDS:]
        save_json(p, {"schema_version": 1, "items": items})
        return entry


def search_ocr_history(proj, *, query: str = "", region_id: str = "", limit: int = 60) -> dict[str, Any]:
    """按关键字（原文/译文）与区域搜索局内 OCR 历史记录（按时间倒序）。"""
    p = history_path(proj)
    if not os.path.isfile(p):
        return {"total": 0, "items": []}
    raw = load_json(p, {"items": []})
    items = [dict(x) for x in (raw.get("items") or []) if isinstance(x, dict)]
    q = str(query or "").strip().lower()
    rid = str(region_id or "").strip()

    matched = []
    for it in reversed(items):
        if rid and it.get("region_id") != rid:
            continue
        if q:
            hay = f"{it.get('src', '')} {it.get('dst', '')} {it.get('region_name', '')}".lower()
            if q not in hay:
                continue
        matched.append(it)

    lim = max(1, min(300, int(limit or 60)))
    return {"total": len(matched), "items": matched[:lim]}


def correct_ocr_entry(proj, src: str, dst: str, *, region_id: str = "") -> dict[str, Any]:
    """局内 OCR 校对回写：锁定写入项目 cache.db，同步刷新 OCR 历史并记入版本历史/翻译记忆。"""
    s = str(src or "").strip()
    d = str(dst or "").strip()
    if not s or not d:
        raise ValueError("原文与校对译文均不能为空")
    eng = (proj.meta.get("engine") or "").strip().lower() or None
    err = validate(s, d, engine=eng)
    if err:
        raise ValueError(err)

    prev_dst = proj.get_cached(s)
    prev_meta = (proj.get_cache_meta() or {}).get(s) or {}
    proj.update_cache({s: d}, source="manual", status="locked", respect_locked=False, return_dict=False)

    p = history_path(proj)
    updated_hist = 0
    if os.path.isfile(p):
        raw = load_json(p, {"items": []})
        items = [x for x in (raw.get("items") or []) if isinstance(x, dict)]
        for it in items:
            if it.get("src") == s:
                it["dst"] = d
                it["corrected"] = True
                it["source"] = "manual"
                it["cache_source"] = "manual"
                updated_hist += 1
        if updated_hist:
            save_json(p, {"schema_version": 1, "items": items})

    try:
        from core.library.version_history import record_batch_revisions

        record_batch_revisions(
            proj,
            [{
                "src": s,
                "old_dst": prev_dst,
                "new_dst": d,
                "old_source": prev_meta.get("source", ""),
                "new_source": "manual",
                "old_status": prev_meta.get("status", ""),
                "new_status": "locked",
            }],
            action="ocr_correct",
            label="局内 OCR 校对回写",
            source="manual",
        )
    except Exception:
        pass

    try:
        from core.library.translation_memory import record_to_translation_memory

        record_to_translation_memory(proj, {s: d}, source="manual")
    except Exception:
        pass

    return {
        "ok": True,
        "src": s,
        "dst": d,
        "locked": True,
        "region_id": region_id,
        "history_updated": updated_hist,
    }
