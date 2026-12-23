"""D2 局内连续 OCR HTTP 路由模块：区域记忆、连续帧识别、历史搜索与局内校对回写。"""
import base64
import logging
import urllib.parse

from core.ocr.live_ocr import (
    correct_ocr_entry,
    delete_ocr_region,
    list_ocr_regions,
    reset_session_state,
    run_live_ocr_tick,
    save_ocr_region,
    search_ocr_history,
    set_active_ocr_region,
)
from core.ocr.screen_ocr import pick_screen_box
from core.project import Project

_LOG = logging.getLogger("kotodeck.ocr.live_routes")


def handle_project_live_ocr_get(handler, proj: Project, sub: str, qs: str) -> bool:
    if sub == "ocr-regions":
        handler._send_json(200, list_ocr_regions(proj))
        return True
    if sub == "ocr-history":
        params = urllib.parse.parse_qs(qs)
        q = (params.get("q") or [""])[0].strip()
        rid = (params.get("region_id") or [""])[0].strip()
        lim = min(300, max(1, int((params.get("limit") or ["60"])[0])))
        handler._send_json(200, search_ocr_history(proj, query=q, region_id=rid, limit=lim))
        return True
    return False


def handle_project_live_ocr_post(handler, proj: Project, action: str, body: dict, *, load_settings_fn) -> bool:
    if action == "ocr-regions":
        act = str(body.get("action") or "save").strip().lower()
        try:
            if act == "pick":
                box = pick_screen_box()
                if not box:
                    handler._send_json(200, {"ok": True, "cancelled": True})
                    return True
                res = save_ocr_region(
                    proj,
                    name=str(body.get("name") or ""),
                    box=box,
                    region_id=str(body.get("id") or ""),
                    activate=bool(body.get("activate", True)),
                )
                handler._send_json(200, {"ok": True, **res})
                return True
            if act == "activate":
                res = set_active_ocr_region(proj, str(body.get("id") or ""))
                handler._send_json(200, {"ok": True, **res})
                return True
            if act == "delete":
                res = delete_ocr_region(proj, str(body.get("id") or ""))
                handler._send_json(200, {"ok": True, **res})
                return True
            res = save_ocr_region(
                proj,
                name=str(body.get("name") or ""),
                box=body.get("box"),
                region_id=str(body.get("id") or ""),
                activate=bool(body.get("activate", True)),
            )
            handler._send_json(200, {"ok": True, **res})
        except (ValueError, RuntimeError) as e:
            _LOG.warning("live OCR region action=%s failed: project_id=%s err=%s", act, proj.id, e)
            handler._send_json(400, {"ok": False, "error": str(e)})
        return True

    if action == "ocr-tick":
        if bool(body.get("reset", False)):
            reset_session_state(proj.id, str(body.get("region_id") or ""))
        st = load_settings_fn()
        raw_img = None
        b64 = str(body.get("image_b64") or "").strip()
        if b64:
            if "," in b64:
                b64 = b64.split(",", 1)[1]
            raw_img = base64.b64decode(b64)
        try:
            res = run_live_ocr_tick(
                proj,
                st,
                region_id=str(body.get("region_id") or ""),
                box=body.get("box"),
                img_bytes=raw_img,
                engine=str(body.get("engine") or "auto"),
                require_focus=bool(body.get("require_focus", False)),
                stable_frames=int(body.get("stable_frames") or 2),
                hash_threshold=int(body.get("hash_threshold") if body.get("hash_threshold") is not None else 4),
            )
            if res.get("warning") or res.get("error"):
                _LOG.warning(
                    "live OCR tick issue: project_id=%s status=%s reason_code=%s",
                    proj.id, res.get("status"), res.get("reason_code") or "-",
                )
            handler._send_json(200, res)
        except ValueError as e:
            _LOG.warning("live OCR tick invalid args: project_id=%s err=%s", proj.id, e)
            handler._send_json(400, {"error": str(e)})
        return True

    if action == "ocr-correct":
        try:
            res = correct_ocr_entry(
                proj,
                str(body.get("src") or ""),
                str(body.get("dst") or ""),
                region_id=str(body.get("region_id") or ""),
            )
            handler._send_json(200, res)
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
        return True

    return False
