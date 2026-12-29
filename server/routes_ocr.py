"""截屏 OCR 与游戏图片汉化路由模块（从 server/app.py 解耦）。"""
import base64
import logging
import mimetypes
import os
import time
import urllib.parse

from core.image_ocr import (
    _previews_dir,
    load_images_manifest,
    read_original_image_bytes,
    scan_game_images,
    set_image_applied,
    translate_and_render_images,
    update_single_image,
)
from core.ocr.native_bridge import configure_native_bridge, ping_native_bridge
from core.project import Project, project_dir_exists
from core.screen_ocr import capture_screen_region_detailed, ocr_and_translate_image
from server.tasks import TaskConflictError, start_bg_task

_LOG = logging.getLogger("kotodeck.ocr.routes")


def _resolve_optional_project(pid: str):
    if not pid:
        return None
    if not project_dir_exists(pid):
        _LOG.warning("OCR request referenced missing project_id=%s; falling back to generic mode", pid)
        return None
    return Project(pid)


def handle_ocr_post(handler, path, body, *, load_settings_fn) -> bool:
    if path == "/api/ocr/native-bridge":
        port = body.get("port")
        token = str(body.get("token") or "").strip()
        if not configure_native_bridge(port, token):
            handler._send_json(400, {"ok": False, "error": "无效的原生桥接端口或令牌"})
            return True
        ping = ping_native_bridge(timeout=1.5)
        handler._send_json(200, {
            "ok": True,
            "active": bool(ping and ping.get("ok")),
            "capabilities": (ping or {}).get("capabilities") or [],
        })
        return True

    if path == "/api/ocr/capture":
        pid = (body.get("project_id") or "").strip()
        delay_ms = max(0, min(500, int(body.get("delay_ms") or 0)))
        _LOG.info("screen capture request received: project_id=%s delay_ms=%d", pid or "-", delay_ms)
        if delay_ms > 0:
            time.sleep(delay_ms / 1000.0)
        cap = capture_screen_region_detailed()
        status = cap.get("status")
        if status in ("cancelled", "too_small"):
            rc = "box_too_small" if status == "too_small" else "cancelled"
            _LOG.info("screen capture ended: project_id=%s status=%s reason_code=%s", pid or "-", status, rc)
            handler._send_json(200, {
                "ok": True,
                "cancelled": True,
                "reason_code": rc,
                "warning": cap.get("reason") or "已取消框选截屏",
            })
            return True
        if status != "ok" or not cap.get("image_bytes"):
            err = cap.get("reason") or "截屏失败，请稍后重试"
            _LOG.warning("screen capture failed: project_id=%s err=%s", pid or "-", err)
            handler._send_json(200, {"ok": False, "reason_code": "capture_failed", "error": err})
            return True
        raw = cap["image_bytes"]
        _LOG.info("screen capture ok: project_id=%s bytes=%d box=%s", pid or "-", len(raw), cap.get("box"))
        handler._send_json(200, {
            "ok": True,
            "reason_code": "ok",
            "box": cap.get("box"),
            "image_b64": base64.b64encode(raw).decode("ascii"),
        })
        return True

    if path == "/api/ocr/screen":
        pid = (body.get("project_id") or "").strip()
        engine = body.get("engine") or "auto"
        _LOG.info("screen OCR request received: project_id=%s engine=%s", pid or "-", engine)
        cap = capture_screen_region_detailed()
        status = cap.get("status")
        if status in ("cancelled", "too_small"):
            rc = "box_too_small" if status == "too_small" else "cancelled"
            _LOG.info("screen OCR capture ended: status=%s reason_code=%s project_id=%s", status, rc, pid or "-")
            handler._send_json(200, {
                "ok": True,
                "cancelled": True,
                "reason_code": rc,
                "warning": cap.get("reason") or "已取消框选截屏",
            })
            return True
        if status != "ok" or not cap.get("image_bytes"):
            err = cap.get("reason") or "截屏失败，请稍后重试"
            _LOG.warning("screen OCR capture failed: project_id=%s err=%s", pid or "-", err)
            handler._send_json(200, {"ok": False, "reason_code": "capture_failed", "error": err, "lines": []})
            return True
        raw = cap["image_bytes"]
        box = cap.get("box")
        _LOG.info(
            "screen OCR captured: project_id=%s engine=%s bytes=%d box=%s",
            pid or "-", engine, len(raw), box,
        )
        proj = _resolve_optional_project(pid)
        cfg = load_settings_fn()
        res = ocr_and_translate_image(
            raw, cfg, proj=proj,
            engine=engine,
            redraw_mode=body.get("redraw_mode") or "erase",
        )
        lines = res.get("lines") or []
        tr_cnt = sum(1 for ln in lines if isinstance(ln, dict) and ln.get("dst"))
        _LOG.info(
            "screen OCR finished: project_id=%s engine=%s lang=%s lines=%d translated=%d reason_code=%s",
            pid or "-", res.get("engine") or "-", res.get("ocr_lang") or "-",
            len(lines), tr_cnt, res.get("reason_code") or "ok",
        )
        handler._send_json(200, res)
        return True

    if path == "/api/ocr/image":
        b64 = (body.get("image_b64") or "").strip()
        if "," in b64:
            b64 = b64.split(",", 1)[1]
        pid = (body.get("project_id") or "").strip()
        engine = body.get("engine") or "auto"
        _LOG.info("image OCR request received: project_id=%s engine=%s b64_len=%d", pid or "-", engine, len(b64))
        if not b64:
            handler._send_json(400, {"error": "缺少图片数据"})
            return True
        raw = base64.b64decode(b64)
        proj = _resolve_optional_project(pid)
        cfg = load_settings_fn()
        res = ocr_and_translate_image(
            raw, cfg, proj=proj,
            engine=engine,
            redraw_mode=body.get("redraw_mode") or "erase",
        )
        _LOG.info(
            "image OCR finished: project_id=%s engine=%s lines=%d reason_code=%s",
            pid or "-", res.get("engine") or "-", len(res.get("lines") or []), res.get("reason_code") or "ok",
        )
        handler._send_json(200, res)
        return True

    return False


def handle_project_ocr_get(handler, proj, sub, qs) -> bool:
    if sub == "images":
        handler._send_json(200, load_images_manifest(proj))
        return True
    if sub == "image-file":
        params = urllib.parse.parse_qs(qs)
        iid = (params.get("id") or [""])[0].strip()
        kind = (params.get("kind") or ["orig"])[0].strip()
        man = load_images_manifest(proj)
        it = next((x for x in man.get("items", []) if x.get("id") == iid), None)
        if not it:
            handler._send_json(404, {"error": "image not found"})
            return True
        if kind == "preview":
            pp = os.path.join(_previews_dir(proj), f"{iid}.png")
            if os.path.isfile(pp):
                handler._send_file(pp, "image/png")
            else:
                handler._send_json(404, {"error": "preview not generated"})
            return True
        raw = read_original_image_bytes(proj, proj.meta.get("game_dir", ""), it)
        if not raw:
            handler._send_json(404, {"error": "original image unreadable"})
            return True
        ct = mimetypes.guess_type(it["rel_path"])[0] or "image/png"
        handler.send_response(200)
        handler.send_header("Content-Type", ct)
        handler.send_header("Content-Length", str(len(raw)))
        handler.send_header("Cache-Control", "no-cache")
        handler.end_headers()
        handler.wfile.write(raw)
        return True
    return False


def handle_project_ocr_post(handler, proj, gdir, action, body, *, load_settings_fn) -> bool:
    if action == "images-scan":
        scope = (body.get("scope") or "ui").strip()
        max_imgs = min(500, max(20, int(body.get("max_images") or 220)))
        pname = proj.meta.get("name") or proj.id
        try:
            tid = start_bg_task(
                lambda cb, _s: scan_game_images(proj, gdir, scope=scope, max_images=max_imgs, progress_cb=cb),
                task_type="ocr_scan",
                project_id=proj.id,
                project=proj,
                title=f"扫描图片 · {pname}",
                exclusive=True,
            )
        except TaskConflictError as e:
            handler._send_json(409, {"error": str(e)})
            return True
        handler._send_json(200, {"task_id": tid})
        return True
    if action == "images-translate":
        st = load_settings_fn()
        ids = body.get("ids") if isinstance(body.get("ids"), list) else None
        pname = proj.meta.get("name") or proj.id
        try:
            tid = start_bg_task(
                lambda cb, _s: translate_and_render_images(proj, gdir, st, img_ids=ids, progress_cb=cb),
                task_type="ocr_translate",
                project_id=proj.id,
                project=proj,
                title=f"图片 OCR 翻译 · {pname}",
                exclusive=True,
            )
        except TaskConflictError as e:
            handler._send_json(409, {"error": str(e)})
            return True
        handler._send_json(200, {"task_id": tid})
        return True
    if action == "image-update":
        iid = (body.get("id") or "").strip()
        it = update_single_image(
            proj, gdir, iid,
            lines=body.get("lines"),
            mode=body.get("mode"),
            font_scale=body.get("font_scale"),
        )
        handler._send_json(200, {"item": it})
        return True
    if action == "image-toggle":
        applied = bool(body.get("applied"))
        if body.get("all"):
            man = load_images_manifest(proj)
            changed, skipped = 0, 0
            for x in man.get("items", []):
                if applied and not x.get("has_preview"):
                    skipped += 1
                    continue
                if bool(x.get("applied")) != applied:
                    set_image_applied(proj, gdir, x["id"], applied)
                    changed += 1
            handler._send_json(200, {"changed": changed, "skipped": skipped, "manifest": load_images_manifest(proj)})
            return True
        iid = (body.get("id") or "").strip()
        it = set_image_applied(proj, gdir, iid, applied)
        handler._send_json(200, {"item": it})
        return True
    return False
