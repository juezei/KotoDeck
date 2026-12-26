"""D2 局内连续 OCR：按游戏记忆识别区域、稳定帧去重、缓存优先、失焦暂停、双语历史搜索与校对回写。"""
from __future__ import annotations

from contextlib import contextmanager
import io
import logging
import re
import threading
from typing import Any

from PIL import Image

from core.common import google_translate
from core.ocr.live_ocr_storage import (
    HISTORY_FILENAME as HISTORY_FILENAME,
    MAX_HISTORY_RECORDS as MAX_HISTORY_RECORDS,
    REGIONS_FILENAME as REGIONS_FILENAME,
    append_ocr_history as _append_ocr_history,
    correct_ocr_entry as correct_ocr_entry,
    delete_ocr_region_entry,
    list_ocr_regions as list_ocr_regions,
    normalize_box as _normalize_box,
    save_ocr_region as save_ocr_region,
    search_ocr_history as search_ocr_history,
    set_active_ocr_region as set_active_ocr_region,
)
from core.ocr.recognition import vision_ocr_translate, win_ocr_bytes
from core.ocr.screen_ocr import capture_screen_box, is_project_window_focused
from core.translator import translate_runtime_texts

_LOG = logging.getLogger("kotodeck.ocr.live")
_WHITESPACE_RE = re.compile(r"\s+")

_STATE_LOCK = threading.Lock()
_SESSION_STATES: dict[tuple[str, str], dict[str, Any]] = {}
_SESSION_EPOCHS: dict[str, int] = {}


def delete_ocr_region(proj, region_id: str) -> dict[str, Any]:
    return delete_ocr_region_entry(proj, region_id, on_reset=reset_session_state)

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
        _SESSION_EPOCHS[project_id] = _SESSION_EPOCHS.get(project_id, 0) + 1
        if region_id:
            _SESSION_STATES.pop((project_id, region_id), None)
        else:
            for k in [k for k in _SESSION_STATES if k[0] == project_id]:
                _SESSION_STATES.pop(k, None)


@contextmanager
def _cache_write_guard(project_id: str, request_epoch: int):
    with _STATE_LOCK:
        yield _SESSION_EPOCHS.get(project_id, 0) == request_epoch


def _lookup_project_cache(proj, text: str) -> tuple[str, str, str]:
    """按人工锁定、项目词库、OCR 缓存优先级查询，返回译文、来源和展示层级。"""
    lookup = getattr(proj, "get_live_ocr_cache_entry", None)
    if callable(lookup):
        entry = lookup(text)
        if entry and entry.get("dst"):
            source = str(entry.get("source") or "cache")
            tier = "manual" if entry.get("status") == "locked" or source == "manual" else "ocr" if source == "ocr" else "project"
            return str(entry["dst"]), source, tier
        return "", "", ""
    dst = proj.get_cached(text)
    if dst:
        meta = (proj.get_cache_meta() or {}).get(text) or {}
        source = str(meta.get("source") or "cache")
        tier = "manual" if meta.get("status") == "locked" or source == "manual" else "ocr" if source == "ocr" else "project"
        return dst, source, tier
    return "", "", ""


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

    with _STATE_LOCK:
        request_epoch = _SESSION_EPOCHS.get(proj.id, 0)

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
        if _SESSION_EPOCHS.get(proj.id, 0) != request_epoch:
            return {"ok": True, "status": "stale"}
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
    ocr_err = ""
    vision_err = ""
    has_llm = (cfg.get("engine") or "llm").lower() != "google" and (
        (cfg.get("protocol") or "openai").lower() == "ollama" or bool(str(cfg.get("api_key") or "").strip())
    )
    if callable(ocr_fn):
        ores = ocr_fn(img_bytes)
        if isinstance(ores, dict):
            ocr_src = str(ores.get("ocr_text") or "").strip()
            vision_dst = str(ores.get("translated") or "").strip()
            ocr_engine_used = str(ores.get("engine") or "custom")
            ocr_err = str(ores.get("error") or "").strip()
        else:
            ocr_src = str(ores or "").strip()
    else:
        if eng_mode == "vision":
            if not has_llm:
                warn = "已选择大模型识图，但尚未配置大模型 API Key，请在「设置 → 大模型配置」填写后重试"
                _LOG.warning("live OCR vision blocked (no_api_key): project=%s", proj.id)
                return {
                    "ok": True, "status": "error", "reason_code": "no_api_key", "warning": warn,
                    "region_id": eff_region_id, "region_name": eff_region_name,
                }
            try:
                vres = vision_ocr_translate(img_bytes, cfg)
                ocr_src = str(vres.get("ocr_text") or "").strip()
                vision_dst = str(vres.get("translated") or "").strip()
                ocr_engine_used = "vision"
            except Exception as e:
                vision_err = str(e)
                _LOG.warning("live OCR vision failed: project=%s err=%s", proj.id, e)
        else:
            pref_lang = str(proj.meta.get("source_lang") or cfg.get("source_lang") or "auto").strip().lower()
            wres = win_ocr_bytes(img_bytes, preferred_lang=pref_lang) if pref_lang not in ("", "auto") else win_ocr_bytes(img_bytes)
            ocr_err = str(wres.get("error") or "").strip()
            lines = [str(ln.get("text") or "").strip() for ln in (wres.get("lines") or []) if str(ln.get("text") or "").strip()]
            ocr_src = "\n".join(lines).strip()
            if not ocr_src and eng_mode == "auto" and has_llm:
                try:
                    vres = vision_ocr_translate(img_bytes, cfg)
                    ocr_src = str(vres.get("ocr_text") or "").strip()
                    vision_dst = str(vres.get("translated") or "").strip()
                    ocr_engine_used = "vision"
                except Exception as e:
                    vision_err = str(e)
                    _LOG.warning("live OCR vision fallback failed: project=%s err=%s", proj.id, e)

    norm_src = _norm_ocr_text(ocr_src)
    if not norm_src:
        reasons = [r for r in (ocr_err, vision_err) if r]
        res_empty: dict[str, Any] = {
            "ok": True,
            "status": "error" if reasons else "empty",
            "reason_code": "ocr_failed" if reasons else "ocr_empty",
            "region_id": eff_region_id,
            "region_name": eff_region_name,
        }
        if reasons:
            res_empty["warning"] = f"OCR 识别失败：{'；'.join(reasons)}"
            _LOG.warning("live OCR failed: project=%s reason=%s", proj.id, res_empty["warning"])
        return res_empty

    with _STATE_LOCK:
        if _SESSION_EPOCHS.get(proj.id, 0) != request_epoch:
            return {"ok": True, "status": "stale"}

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
    cached_dst, cached_source, cache_source = _lookup_project_cache(proj, ocr_src)
    warning = ""
    reason_code = "ok"
    if cached_dst:
        dst = cached_dst
        cache_hit = True
        src_tag = cached_source
    else:
        cache_hit = False
        src_tag = "ocr"
        tr_err = ""
        tr_no_key = not has_llm
        if vision_dst:
            dst = vision_dst
        elif callable(translate_fn):
            dst = str(translate_fn(ocr_src, cfg) or "").strip() or ocr_src
        else:
            tr_res = translate_runtime_texts(
                proj, [ocr_src], cfg, source="ocr",
                _cache_write_guard=lambda: _cache_write_guard(proj.id, request_epoch),
            ) or {}
            dst = str((tr_res.get("translations") or {}).get(ocr_src) or "").strip()
            tr_err = str(tr_res.get("error") or "").strip()
            if "no_api_key" in tr_res:
                tr_no_key = bool(tr_res.get("no_api_key"))
            if not dst and cfg.get("google_fallback", True):
                try:
                    dst = str(google_translate(ocr_src) or "").strip()
                except Exception as ge:
                    if not tr_err:
                        tr_err = str(ge)
                    _LOG.warning("live OCR google fallback failed: project=%s err=%s", proj.id, ge)
            if not dst:
                if tr_no_key:
                    reason_code = "no_api_key"
                    warning = (
                        f"已识别原文，但尚未配置大模型 API Key（免费翻译不可用：{tr_err}），请在「设置 → 大模型配置」填写后重试"
                        if tr_err else
                        "已识别原文，但尚未配置大模型 API Key 且免费翻译不可用，请在「设置 → 大模型配置」填写后重试"
                    )
                elif tr_err:
                    reason_code = "translate_failed"
                    warning = f"已识别原文，但翻译失败：{tr_err}"
                else:
                    reason_code = "translate_failed"
                    warning = "已识别原文，但翻译未返回结果，请检查大模型配置或网络后重试"
                _LOG.warning("live OCR translation empty: project=%s reason_code=%s warning=%s", proj.id, reason_code, warning)
        if dst and dst != ocr_src:
            with _STATE_LOCK:
                if _SESSION_EPOCHS.get(proj.id, 0) != request_epoch:
                    return {"ok": True, "status": "stale"}
                proj.update_cache({ocr_src: dst}, source="ocr", status="auto", respect_locked=True, return_dict=False)

    with _STATE_LOCK:
        if _SESSION_EPOCHS.get(proj.id, 0) != request_epoch:
            return {"ok": True, "status": "stale"}

    hist_entry = _append_ocr_history(
        proj,
        src=ocr_src,
        dst=dst,
        region_id=eff_region_id,
        region_name=eff_region_name,
        cache_hit=cache_hit,
        source=src_tag,
        cache_source=cache_source if cache_hit else "ocr",
    )
    payload = {
        "ok": True,
        "status": "translated",
        "reason_code": reason_code,
        "region_id": eff_region_id,
        "region_name": eff_region_name,
        "engine": ocr_engine_used,
        "src": ocr_src,
        "dst": dst,
        "cache_hit": cache_hit,
        "source": src_tag,
        "cache_source": cache_source if cache_hit else "ocr",
        "history_id": hist_entry["id"],
        "ts": hist_entry["ts"],
    }
    if warning:
        payload["warning"] = warning
    with _STATE_LOCK:
        if _SESSION_EPOCHS.get(proj.id, 0) != request_epoch:
            return {"ok": True, "status": "stale"}
        st = _SESSION_STATES.setdefault(skey, {"last_norm_text": "", "last_result": None})
        st["last_norm_text"] = norm_src
        st["last_result"] = payload
    return payload
