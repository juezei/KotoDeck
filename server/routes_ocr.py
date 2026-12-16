"""截屏 OCR 与游戏图片汉化路由模块（从 server/app.py 解耦）。"""
import base64
import mimetypes
import os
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
from core.project import Project
from core.screen_ocr import capture_screen_region, ocr_and_translate_image
from server.tasks import TaskConflictError, start_bg_task


def handle_ocr_post(handler, path, body, *, load_settings_fn) -> bool:
    if path == "/api/ocr/screen":
        raw = capture_screen_region()
        if not raw:
            handler._send_json(200, {"ok": True, "cancelled": True})
            return True
        pid = (body.get("project_id") or "").strip()
        proj = Project(pid) if pid else None
        cfg = load_settings_fn()
        res = ocr_and_translate_image(
            raw, cfg, proj=proj,
            engine=body.get("engine") or "auto",
            redraw_mode=body.get("redraw_mode") or "erase",
        )
        handler._send_json(200, res)
        return True

    if path == "/api/ocr/image":
        b64 = (body.get("image_b64") or "").strip()
        if "," in b64:
            b64 = b64.split(",", 1)[1]
        if not b64:
            handler._send_json(400, {"error": "缺少图片数据"})
            return True
        raw = base64.b64decode(b64)
        pid = (body.get("project_id") or "").strip()
        proj = Project(pid) if pid else None
        cfg = load_settings_fn()
        res = ocr_and_translate_image(
            raw, cfg, proj=proj,
            engine=body.get("engine") or "auto",
            redraw_mode=body.get("redraw_mode") or "erase",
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
