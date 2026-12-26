"""项目资料、元数据刮削应用、引擎修正与封面管理路由模块（从 server/routes_projects.py 解耦）。"""
import base64
import os
import shutil

from adapters import BY_NAME
from core.library.catalog import get_default_catalog
from core.library.game_inspector import is_real_chinese_title
from core.library.metadata_scraper import download_cover_to_project, search_metadata
from core.project import Project


def handle_project_media_post(handler, proj: Project, gdir: str, action: str, body) -> bool:
    """处理单项目的元数据查询/应用、资料修改、引擎重识与封面上传/提取动作。"""
    if action == "metadata-search":
        from core.library.batch_scrape import rank_metadata_results_for_project
        from core.library.batch_scrape_helpers import strip_engine_query_prefix
        m = proj.meta
        raw_q = strip_engine_query_prefix(body.get("query"))
        default_q = strip_engine_query_prefix((m.get("original_title") or m.get("name") or m.get("title_zh") or "").strip())
        q = raw_q or default_q
        rj = str(body.get("rj_code") or m.get("rj_code") or "").strip().upper()
        sources = body.get("sources") if isinstance(body.get("sources"), list) else None
        use_anchor = bool(m.get("steam_app_id")) and (not raw_q or raw_q == default_q)
        res = search_metadata(
            query=q,
            rj_code=rj,
            sources=sources,
            catalog=get_default_catalog(),
            target_meta=m if use_anchor else None,
        )
        res["results"] = rank_metadata_results_for_project(m, res.get("results") or [])
        handler._send_json(200, res)
        return True

    if action == "metadata-apply":
        m = proj.meta
        upd = {}
        tzh = str(body.get("title_zh") or "").strip()
        orig = str(body.get("original_title") or body.get("canonical_title") or "").strip()
        dev = str(body.get("developer") or "").strip()
        rj = str(body.get("rj_code") or "").strip().upper()
        if tzh and is_real_chinese_title(tzh):
            upd["title_zh"] = tzh
        if orig:
            upd["original_title"] = orig
        if dev:
            upd["developer"] = dev
        if rj:
            upd["rj_code"] = rj

        aliases = list(m.get("aliases") or [])
        for al in body.get("aliases") or []:
            s = str(al).strip()
            if s and s not in aliases:
                aliases.append(s)
        for cand in (orig, tzh):
            if cand and cand not in aliases:
                aliases.append(cand)
        if aliases:
            upd["aliases"] = aliases

        ext_ids = dict(m.get("external_ids") or {}) if isinstance(m.get("external_ids"), dict) else {}
        src_name = str(body.get("source") or "").strip().lower()
        ext_id = str(body.get("external_id") or "").strip()
        if src_name and ext_id and src_name != "local":
            ext_ids[src_name] = ext_id
        if rj:
            ext_ids.setdefault("dlsite", rj)
        if ext_ids:
            upd["external_ids"] = ext_ids

        if upd:
            proj.save_meta(**upd)

        cover_downloaded = ""
        cover_error = ""
        cover_url = str(body.get("cover_url") or "").strip()
        if bool(body.get("apply_cover", True)) and cover_url:
            try:
                cover_downloaded = download_cover_to_project(proj, cover_url, cover_source="manual")
            except Exception as e:
                cover_error = str(e)

        try:
            get_default_catalog().record_from_project(proj)
        except Exception:
            pass

        handler._send_json(
            200,
            {
                "result": {
                    "ok": True,
                    "cover": cover_downloaded,
                    "cover_error": cover_error,
                },
                "project": proj.stats(),
            },
        )
        return True

    if action == "update-meta":
        upd = {}
        if "name" in body and str(body["name"]).strip():
            upd["name"] = str(body["name"]).strip()
        if "title_zh" in body:
            upd["title_zh"] = str(body["title_zh"] or "").strip()
        if "search_title_zh" in body:
            upd["search_title_zh"] = str(body["search_title_zh"] or "").strip()[:120]
        if "original_title" in body:
            upd["original_title"] = str(body["original_title"] or "").strip()
        if "developer" in body:
            upd["developer"] = str(body["developer"] or "").strip()
        if "rj_code" in body:
            upd["rj_code"] = str(body["rj_code"] or "").strip().upper()
        if "steam_app_id" in body:
            raw_aid = str(body["steam_app_id"] or "").strip()
            upd["steam_app_id"] = raw_aid if raw_aid.isdigit() else ""
        if "aliases" in body and isinstance(body["aliases"], list):
            seen_a, clean_a = set(), []
            for a in body["aliases"]:
                as_ = str(a).strip()
                if as_ and as_ not in seen_a:
                    seen_a.add(as_)
                    clean_a.append(as_)
            upd["aliases"] = clean_a
        if "note" in body:
            upd["note"] = str(body["note"] or "")
        if "tags" in body and isinstance(body["tags"], list):
            seen, clean = set(), []
            for t in body["tags"]:
                ts = str(t).strip()
                if ts and ts not in seen:
                    seen.add(ts)
                    clean.append(ts)
            upd["tags"] = clean
        new_engine = body["engine"] if ("engine" in body and body["engine"] in BY_NAME) else ""
        if "favorite" in body:
            upd["favorite"] = bool(body["favorite"])
        if "translation_mode" in body and body["translation_mode"] in ("auto", "official_zh", "pack_only"):
            upd["translation_mode"] = body["translation_mode"]
        if "display_verified" in body:
            upd["display_verified"] = bool(body["display_verified"])
        if "launch_args" in body:
            upd["launch_args"] = str(body.get("launch_args") or "").strip()[:500]
        if "backup_on_exit" in body:
            v_bk = body.get("backup_on_exit")
            upd["backup_on_exit"] = None if v_bk is None else bool(v_bk)
        if "play_status" in body and body["play_status"] in ("unplayed", "playing", "completed", "dropped"):
            upd["play_status"] = body["play_status"]
        if new_engine:
            proj.set_engine(new_engine)
        if upd:
            proj.save_meta(**upd)
            if any(k in upd for k in ("name", "title_zh", "original_title", "aliases", "rj_code", "developer")):
                try:
                    get_default_catalog().record_from_project(proj)
                except Exception:
                    pass
        handler._send_json(200, {"result": {"ok": True}, "project": proj.stats()})
        return True

    if action == "redetect-engine":
        handler._send_json(200, {"result": proj.redetect_engine(), "project": proj.stats()})
        return True

    if action == "cover":
        old = proj.cover_path()
        if body.get("action") == "delete":
            if old and os.path.isfile(old):
                try:
                    os.remove(old)
                except OSError:
                    pass
            proj.save_meta(cover="")
            handler._send_json(200, {"result": {"deleted": True}, "project": proj.stats()})
            return True
        if body.get("cover_url"):
            fname = download_cover_to_project(proj, str(body.get("cover_url")).strip(), cover_source="manual")
            handler._send_json(200, {"result": {"cover": fname}, "project": proj.stats()})
            return True
        if body.get("data_b64"):
            raw_b64 = str(body.get("data_b64")).strip()
            if "," in raw_b64:
                raw_b64 = raw_b64.split(",", 1)[1]
            raw = base64.b64decode(raw_b64)
            if not raw or len(raw) > 10 * 1024 * 1024:
                handler._send_json(400, {"error": "图片数据无效或超过 10MB"})
                return True
            if old and os.path.isfile(old):
                try:
                    os.remove(old)
                except OSError:
                    pass
            ext = ".jpg" if raw.startswith(b"\xff\xd8\xff") else (".webp" if raw[:4] == b"RIFF" else ".png")
            fname = f"cover{ext}"
            with open(os.path.join(proj.dir, fname), "wb") as f:
                f.write(raw)
            proj.save_meta(cover=fname, cover_is_icon=False, cover_source="manual", cover_url_remote="")
            handler._send_json(200, {"result": {"cover": fname}, "project": proj.stats()})
            return True
        src_img = (body.get("path") or "").strip().strip('"')
        if not src_img or not os.path.isfile(src_img):
            handler._send_json(400, {"error": f"图片文件不存在：{src_img}"})
            return True
        ext = os.path.splitext(src_img)[1].lower() or ".png"
        if ext not in (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"):
            handler._send_json(400, {"error": "不支持的图片格式"})
            return True
        if old and os.path.isfile(old):
            try:
                os.remove(old)
            except OSError:
                pass
        fname = f"cover{ext}"
        shutil.copy2(src_img, os.path.join(proj.dir, fname))
        proj.save_meta(cover=fname, cover_is_icon=False, cover_source="manual", cover_url_remote="")
        handler._send_json(200, {"result": {"cover": fname}, "project": proj.stats()})
        return True

    if action == "auto-cover":
        from core.library.cover_extractor import extract_and_save_auto_cover
        old = proj.cover_path()
        if old and os.path.isfile(old):
            try:
                os.remove(old)
            except OSError:
                pass
            proj.save_meta(cover="")
        fname = extract_and_save_auto_cover(proj, gdir)
        if not fname:
            handler._send_json(400, {"error": "未在游戏目录中自动找到合适的标题图或封面，请点击「选择封面图片」手动指定"})
            return True
        handler._send_json(200, {"result": {"cover": fname}, "project": proj.stats()})
        return True

    if action == "capture-cover":
        from core.library.import_hygiene import normalize_cover_bytes
        from core.ocr.screen_ocr import capture_screen_region_detailed

        cap = capture_screen_region_detailed()
        if cap.get("status") == "cancelled":
            handler._send_json(200, {"result": {"cancelled": True}, "project": proj.stats()})
            return True
        if cap.get("status") != "ok" or not cap.get("image_bytes"):
            handler._send_json(400, {"error": cap.get("reason") or "框选截屏失败，请重试"})
            return True
        raw, ext = normalize_cover_bytes(cap["image_bytes"], ".png")
        old = proj.cover_path()
        if old and os.path.isfile(old):
            try:
                os.remove(old)
            except OSError:
                pass
        fname = f"cover{ext}"
        with open(os.path.join(proj.dir, fname), "wb") as f:
            f.write(raw)
        proj.save_meta(cover=fname, cover_is_icon=False, cover_source="manual", cover_url_remote="")
        handler._send_json(200, {"result": {"cover": fname, "cancelled": False}, "project": proj.stats()})
        return True

    return False
