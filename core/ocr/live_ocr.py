"""D2 局内连续 OCR：按游戏记忆识别区域、稳定帧去重、缓存优先、失焦暂停、双语历史搜索与校对回写。"""
from __future__ import annotations

import io
import os
import re
import threading
import time
from typing import Any
import uuid

from PIL import Image

from core.common import google_translate, load_json, save_json, validate
from core.ocr.recognition import vision_ocr_translate, win_ocr_bytes
from core.ocr.screen_ocr import capture_screen_box, is_project_window_focused
from core.translator import translate_runtime_texts

REGIONS_FILENAME = "ocr_regions.json"
HISTORY_FILENAME = "ocr_history.json"
MAX_HISTORY_RECORDS = 500
_WHITESPACE_RE = re.compile(r"\s+")

_STATE_LOCK = threading.Lock()
_SESSION_STATES: dict[tuple[str, str], dict[str, Any]] = {}


def _regions_path(proj) -> str:
    return os.path.join(proj.dir, REGIONS_FILENAME)


def _history_path(proj) -> str:
    return os.path.join(proj.dir, HISTORY_FILENAME)


def _normalize_box(box: Any) -> dict[str, int]:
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
    p = _regions_path(proj)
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
    save_json(_regions_path(proj), data)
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
    clean_box = _normalize_box(box)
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


def delete_ocr_region(proj, region_id: str) -> dict[str, Any]:
    rid = str(region_id or "").strip()
    reg = list_ocr_regions(proj)
    nxt = [r for r in reg["regions"] if r["id"] != rid]
    if len(nxt) == len(reg["regions"]):
        raise ValueError(f"未找到 OCR 识别区域：{rid}")
    active_id = reg["active_region_id"]
    if active_id == rid:
        active_id = nxt[0]["id"] if nxt else ""
    reset_session_state(proj.id, rid)
    return _save_regions_file(proj, active_id, nxt)


def compute_frame_dhash(img_bytes: bytes) -> int:
    """计算 64-bit 差异感知哈希（dHash），用于快速检测画面是否静止/稳定。"""
    with Image.open(io.BytesIO(img_bytes)) as im:
        gray = im.convert("L").resize((9, 8), Image.Resampling.BILINEAR)
        px = gray.tobytes()
    bits = 0
    for row in range(8):
        base = row * 9
        for col in range(8):
            bits = (bits << 1) | (1 if px[base + col] > px[base + col + 1] else 0)
    return bits


def hamming_distance(a: int, b: int) -> int:
    return (int(a) ^ int(b)).bit_count()


def _norm_ocr_text(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", str(text or "").strip())


def reset_session_state(project_id: str, region_id: str = "") -> None:
    with _STATE_LOCK:
        if region_id:
            _SESSION_STATES.pop((project_id, region_id), None)
        else:
            for k in [k for k in _SESSION_STATES if k[0] == project_id]:
                _SESSION_STATES.pop(k, None)


def _append_ocr_history(
    proj,
    *,
    src: str,
    dst: str,
    region_id: str,
    region_name: str,
    cache_hit: bool,
    source: str,
) -> dict[str, Any]:
    p = _history_path(proj)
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
        "corrected": prev_corrected or (source == "manual"),
    }
    deduped.append(entry)
    items = deduped[-MAX_HISTORY_RECORDS:]
    save_json(p, {"schema_version": 1, "items": items})
    return entry


def search_ocr_history(proj, *, query: str = "", region_id: str = "", limit: int = 60) -> dict[str, Any]:
    """按关键字（原文/译文）与区域搜索局内 OCR 历史记录（按时间倒序）。"""
    p = _history_path(proj)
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

    # 同步刷新 ocr_history.json 中的译文与 corrected 标记
    p = _history_path(proj)
    updated_hist = 0
    if os.path.isfile(p):
        raw = load_json(p, {"items": []})
        items = [x for x in (raw.get("items") or []) if isinstance(x, dict)]
        for it in items:
            if it.get("src") == s:
                it["dst"] = d
                it["corrected"] = True
                it["source"] = "manual"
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


def _lookup_project_cache(proj, text: str) -> tuple[str, str]:
    """优先查项目词库（含人工锁定、常规词库、OCR 缓存），返回 (dst, source_tag)。"""
    dst = proj.get_cached(text)
    if dst:
        meta = (proj.get_cache_meta() or {}).get(text) or {}
        return dst, str(meta.get("source") or "cache")
    return "", ""


def run_live_ocr_tick(
    proj,
    cfg: dict,
    *,
    region_id: str = "",
    box: Any = None,
    img_bytes: bytes | None = None,
    engine: str = "auto",
    require_focus: bool = False,
    stable_frames: int = 2,
    hash_threshold: int = 4,
    capture_fn=None,
    focus_fn=None,
    ocr_fn=None,
    translate_fn=None,
) -> dict[str, Any]:
    """执行一次局内连续 OCR 周期：失焦检测 -> 截屏 -> 稳定帧去重 -> 缓存优先 -> 翻译与历史记录。"""
    # 1. 失焦暂停：游戏窗口未聚焦时直接跳过，不抓屏不调模型
    if require_focus:
        is_focused = focus_fn(proj) if callable(focus_fn) else is_project_window_focused(proj)
        if not is_focused:
            return {
                "ok": True,
                "status": "paused_unfocused",
                "paused_unfocused": True,
                "cache_hit": False,
            }

    # 2. 解析记忆区域或显式坐标
    reg_info = list_ocr_regions(proj)
    target_region = None
    if region_id:
        target_region = next((r for r in reg_info["regions"] if r["id"] == region_id), None)
    elif box is None and reg_info["active_region_id"]:
        target_region = next((r for r in reg_info["regions"] if r["id"] == reg_info["active_region_id"]), None)

    eff_region_id = target_region["id"] if target_region else (region_id or "_adhoc")
    eff_region_name = target_region["name"] if target_region else "临时区域"
    eff_box = _normalize_box(box) if box is not None else (target_region["box"] if target_region else None)

    if img_bytes is None:
        if eff_box is None:
            raise ValueError("尚未设置或选择 OCR 识别区域，请先框选并记住区域")
        cap = capture_fn or capture_screen_box
        img_bytes = cap(eff_box)

    # 3. 稳定帧去重：连续 stable_frames 帧画面稳定才触发 OCR；已提交过的稳定画面直接返回 unchanged
    frame_hash = compute_frame_dhash(img_bytes)
    req_stable = max(1, int(stable_frames or 1))
    skey = (proj.id, eff_region_id)

    with _STATE_LOCK:
        st = _SESSION_STATES.setdefault(skey, {
            "last_hash": None,
            "stable_count": 0,
            "processed_hash": None,
            "last_norm_text": "",
            "last_result": None,
        })
        if st["last_hash"] is not None and hamming_distance(frame_hash, st["last_hash"]) <= int(hash_threshold):
            st["stable_count"] += 1
        else:
            st["last_hash"] = frame_hash
            st["stable_count"] = 1

        if st["stable_count"] < req_stable:
            return {
                "ok": True,
                "status": "stabilizing",
                "stable_count": st["stable_count"],
                "required_stable": req_stable,
                "region_id": eff_region_id,
                "region_name": eff_region_name,
            }

        if st["processed_hash"] is not None and hamming_distance(frame_hash, st["processed_hash"]) <= int(hash_threshold):
            return {
                "ok": True,
                "status": "unchanged",
                "region_id": eff_region_id,
                "region_name": eff_region_name,
                "last": st["last_result"],
            }
        st["processed_hash"] = frame_hash

    # 4. 执行 OCR 文本提取
    eng_mode = (engine or "auto").strip().lower()
    ocr_src = ""
    ocr_engine_used = "winocr"
    vision_dst = ""
    if callable(ocr_fn):
        ores = ocr_fn(img_bytes)
        if isinstance(ores, dict):
            ocr_src = str(ores.get("ocr_text") or "").strip()
            vision_dst = str(ores.get("translated") or "").strip()
            ocr_engine_used = str(ores.get("engine") or "custom")
        else:
            ocr_src = str(ores or "").strip()
    else:
        has_llm = (cfg.get("engine") or "llm").lower() != "google" and (
            (cfg.get("protocol") or "openai").lower() == "ollama" or bool(cfg.get("api_key"))
        )
        if eng_mode == "vision" and has_llm:
            vres = vision_ocr_translate(img_bytes, cfg)
            ocr_src = str(vres.get("ocr_text") or "").strip()
            vision_dst = str(vres.get("translated") or "").strip()
            ocr_engine_used = "vision"
        else:
            wres = win_ocr_bytes(img_bytes)
            lines = [str(ln.get("text") or "").strip() for ln in (wres.get("lines") or []) if str(ln.get("text") or "").strip()]
            ocr_src = "\n".join(lines).strip()
            if not ocr_src and eng_mode == "auto" and has_llm:
                try:
                    vres = vision_ocr_translate(img_bytes, cfg)
                    ocr_src = str(vres.get("ocr_text") or "").strip()
                    vision_dst = str(vres.get("translated") or "").strip()
                    ocr_engine_used = "vision"
                except Exception:
                    pass

    norm_src = _norm_ocr_text(ocr_src)
    if not norm_src:
        return {
            "ok": True,
            "status": "empty",
            "region_id": eff_region_id,
            "region_name": eff_region_name,
        }

    # 文本级去重：画面有微小闪烁（如光标动画）但识别出的文本完全一致，直接返回 unchanged
    with _STATE_LOCK:
        st = _SESSION_STATES[skey]
        if norm_src == st["last_norm_text"] and st["last_result"] is not None:
            return {
                "ok": True,
                "status": "unchanged",
                "region_id": eff_region_id,
                "region_name": eff_region_name,
                "last": st["last_result"],
            }

    # 5. 缓存优先：命中项目词库/人工锁定/OCR缓存直接返回，零模型请求
    cached_dst, cached_source = _lookup_project_cache(proj, ocr_src)
    if cached_dst:
        dst = cached_dst
        cache_hit = True
        src_tag = cached_source
    else:
        cache_hit = False
        src_tag = "ocr"
        if vision_dst:
            dst = vision_dst
        elif callable(translate_fn):
            dst = str(translate_fn(ocr_src, cfg) or "").strip() or ocr_src
        else:
            tr_res = translate_runtime_texts(proj, [ocr_src], cfg, source="ocr") or {}
            dst = str((tr_res.get("translations") or {}).get(ocr_src) or "").strip()
            if not dst:
                try:
                    dst = google_translate(ocr_src) or ocr_src
                except Exception:
                    dst = ocr_src
        if dst and dst != ocr_src:
            proj.update_cache({ocr_src: dst}, source="ocr", status="auto", respect_locked=True, return_dict=False)

    hist_entry = _append_ocr_history(
        proj,
        src=ocr_src,
        dst=dst,
        region_id=eff_region_id,
        region_name=eff_region_name,
        cache_hit=cache_hit,
        source=src_tag,
    )
    payload = {
        "ok": True,
        "status": "translated",
        "region_id": eff_region_id,
        "region_name": eff_region_name,
        "engine": ocr_engine_used,
        "src": ocr_src,
        "dst": dst,
        "cache_hit": cache_hit,
        "source": src_tag,
        "history_id": hist_entry["id"],
        "ts": hist_entry["ts"],
    }
    with _STATE_LOCK:
        st = _SESSION_STATES[skey]
        st["last_norm_text"] = norm_src
        st["last_result"] = payload
    return payload
