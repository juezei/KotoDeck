"""项目管理、扫盘识别、封面、启动器与目录操作路由模块（从 server/app.py 解耦）。"""
import os
import shutil

from adapters import BY_NAME, detect_adapter, get_adapter
from core.identity import match_existing_project, scan_games_root
from core.library.catalog import get_default_catalog
from core.library.game_inspector import is_real_chinese_title
from core.library.metadata_scraper import download_cover_to_project, search_metadata
from core.process_manager import GAME_PROCESSES
from core.project import (
    Project,
    find_project_by_dir,
    list_project_objects,
    list_projects,
    merge_project_data,
    open_or_create_project,
    relocate_project,
)
from core.saves import detect_save_dirs, sync_project_translation
from server.project_helpers import (
    ensure_auto_cover as _ensure_auto_cover,
    resolve_game_open_target as _resolve_game_open_target,
)


def handle_projects_get(handler, path, qs) -> bool:
    if path == "/api/projects":
        handler._send_json(200, {"projects": list_projects()})
        return True
    return False


def handle_project_meta_get(handler, proj: Project, sub: str, qs: str) -> bool:
    if sub == "save-dirs":
        handler._send_json(200, detect_save_dirs(proj))
        return True
    if sub == "cover":
        cp = proj.cover_path()
        if cp:
            handler._send_file(cp)
        else:
            handler._send_json(404, {"error": "no cover"})
        return True
    return False


def handle_projects_collection_post(handler, path, body, *, save_settings_fn) -> bool:
    if path == "/api/projects/identify":
        raw = (body.get("game_dir") or body.get("path") or "").strip().strip('"')
        gdir = os.path.dirname(os.path.abspath(raw)) if os.path.isfile(raw) else raw
        if not gdir or not os.path.isdir(gdir):
            handler._send_json(400, {"error": f"目录不存在：{gdir}"})
            return True
        forced_eng = (body.get("engine") or "").strip()
        ad = get_adapter(forced_eng) if forced_eng in BY_NAME else detect_adapter(gdir)
        if not ad:
            handler._send_json(400, {"error": "未识别出支持的游戏引擎"})
            return True
        m = match_existing_project(gdir, ad.name, list_project_objects())
        mp = m["project"]
        handler._send_json(200, {
            "engine": ad.name,
            "engine_display": ad.display_name,
            "matched": m["matched"],
            "match_type": m["match_type"],
            "confidence": m["confidence"],
            "reason": m["reason"],
            "fingerprint": m["fingerprint"],
            "matched_project": mp.stats() if mp else None,
        })
        return True

    if path == "/api/projects/scan":
        root_dir = (body.get("root_dir") or body.get("path") or "").strip().strip('"')
        if not root_dir or not os.path.isdir(root_dir):
            handler._send_json(400, {"error": f"扫描目录不存在：{root_dir}"})
            return True
        depth = int(body.get("max_depth") or 5)
        found = scan_games_root(root_dir, list_project_objects(), max_depth=depth)
        handler._send_json(200, {"root_dir": os.path.abspath(root_dir), "count": len(found), "games": found})
        return True

    if path == "/api/projects/open":
        gdir, exe_path, ad, err_msg = _resolve_game_open_target(
            body.get("game_dir") or body.get("path") or "",
            body.get("engine") or "",
            allow_generic=bool(body.get("allow_generic", True)),
        )
        if err_msg or not ad:
            handler._send_json(400, {"error": err_msg or "未识别出支持的游戏引擎"})
            return True
        attach_id = (body.get("attach_to_project_id") or "").strip()
        if attach_id:
            proj = Project(attach_id)
            inst = proj.add_or_update_installation(
                gdir,
                exe_path=exe_path,
                engine=ad.name,
                version=str(body.get("version") or "").strip(),
                edition=str(body.get("edition") or "").strip(),
                platform=str(body.get("platform") or "").strip(),
                activate=bool(body.get("activate", True)),
            )
            _ensure_auto_cover(proj, gdir)
            save_settings_fn({"last_project_id": proj.id})
            handler._send_json(200, {"project": proj.stats(), "attached": True, "installation": inst})
            return True
        reloc_id = (body.get("relocate_project_id") or "").strip()
        if reloc_id:
            proj = relocate_project(Project(reloc_id), gdir, new_engine=ad.name, exe_path=exe_path)
            _ensure_auto_cover(proj, gdir)
            save_settings_fn({"last_project_id": proj.id})
            handler._send_json(200, {"project": proj.stats(), "relocated": True})
            return True
        if not body.get("force_new") and not find_project_by_dir(gdir):
            m = match_existing_project(gdir, ad.name, list_project_objects())
            matched = m["project"] if (m["matched"] and m["match_type"] != "exact_dir") else None
            if matched:
                handler._send_json(200, {
                    "need_confirm": True,
                    "fingerprint": m["fingerprint"],
                    "match_type": m["match_type"],
                    "confidence": m["confidence"],
                    "reason": m["reason"],
                    "parsed": m.get("parsed") or {},
                    "new_game_dir": os.path.abspath(gdir),
                    "new_exe_path": exe_path,
                    "engine": ad.name,
                    "matched_project": matched.stats(),
                })
                return True
        proj = open_or_create_project(gdir, ad.name, exe_path=exe_path)
        _ensure_auto_cover(proj, gdir, auto_scrape=bool(body.get("auto_scrape", False)))
        save_settings_fn({"last_project_id": proj.id})
        handler._send_json(200, {"project": proj.stats()})
        return True

    return False


def handle_project_meta_post(handler, proj: Project, ad, gdir: str, action: str, body, *, load_settings_fn, save_settings_fn) -> bool:
    if action == "relocate":
        raw = (body.get("game_dir") or body.get("path") or "").strip().strip('"')
        if not raw:
            handler._send_json(400, {"error": "请选择新版游戏目录或主程序 .exe"})
            return True
        exe_path = ""
        if os.path.isfile(raw):
            exe_path = os.path.abspath(raw)
            new_dir = os.path.dirname(exe_path)
        else:
            new_dir = raw
        if not os.path.isdir(new_dir):
            handler._send_json(400, {"error": f"目录不存在：{new_dir}"})
            return True
        det = detect_adapter(new_dir)
        new_eng = det.name if det else proj.meta.get("engine", "renpy")
        relocate_project(proj, new_dir, new_engine=new_eng, exe_path=exe_path)
        _ensure_auto_cover(proj, new_dir)
        save_settings_fn({"last_project_id": proj.id})
        handler._send_json(200, {"result": {"relocated_to": new_dir, "engine": new_eng}, "project": proj.stats()})
        return True

    if action == "merge-from":
        src_id = (body.get("source_project_id") or "").strip()
        if not src_id or src_id == proj.id:
            handler._send_json(400, {"error": "请选择另一个来源游戏"})
            return True
        res = merge_project_data(proj, Project(src_id), overwrite=bool(body.get("overwrite", False)))
        handler._send_json(200, {"result": res, "project": proj.stats()})
        return True

    if action == "installations":
        sub_act = (body.get("action") or "").strip().lower()
        if sub_act == "add":
            raw = (body.get("game_dir") or body.get("path") or "").strip().strip('"')
            if not raw:
                handler._send_json(400, {"error": "请选择新版本游戏目录或主程序"})
                return True
            exe_path = ""
            if os.path.isfile(raw):
                exe_path = os.path.abspath(raw)
                new_dir = os.path.dirname(exe_path)
            else:
                new_dir = raw
            if not os.path.isdir(new_dir):
                handler._send_json(400, {"error": f"目录不存在：{new_dir}"})
                return True
            det = detect_adapter(new_dir)
            new_eng = det.name if det else proj.meta.get("engine", "generic")
            inst = proj.add_or_update_installation(
                new_dir,
                exe_path=exe_path,
                engine=new_eng,
                version=str(body.get("version") or "").strip(),
                edition=str(body.get("edition") or "").strip(),
                platform=str(body.get("platform") or "").strip(),
                label=str(body.get("label") or "").strip(),
                activate=bool(body.get("activate", True)),
            )
            _ensure_auto_cover(proj, new_dir)
            handler._send_json(200, {"result": {"added": inst}, "project": proj.stats()})
            return True
        if sub_act == "activate":
            iid = (body.get("install_id") or "").strip()
            inst = proj.activate_installation(iid)
            handler._send_json(200, {"result": {"activated": inst}, "project": proj.stats()})
            return True
        if sub_act == "rename":
            inst = proj.rename_installation((body.get("install_id") or "").strip(), body.get("custom_label", ""))
            handler._send_json(200, {"result": {"renamed": inst}, "project": proj.stats()})
            return True
        if sub_act == "remove":
            iid = (body.get("install_id") or "").strip()
            try:
                res = proj.remove_installation(iid)
            except ValueError as e:
                handler._send_json(400, {"error": str(e)})
                return True
            handler._send_json(200, {"result": res, "project": proj.stats()})
            return True
        handler._send_json(400, {"error": f"不支持的版本操作：{sub_act}"})
        return True

    if action == "metadata-search":
        from core.library.batch_scrape import rank_metadata_results_for_project
        m = proj.meta
        q = str(body.get("query") or "").strip() or (m.get("original_title") or m.get("name") or m.get("title_zh") or "").strip()
        rj = str(body.get("rj_code") or m.get("rj_code") or "").strip().upper()
        sources = body.get("sources") if isinstance(body.get("sources"), list) else None
        res = search_metadata(query=q, rj_code=rj, sources=sources, catalog=get_default_catalog())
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
                cover_downloaded = download_cover_to_project(proj, cover_url)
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
        if "original_title" in body:
            upd["original_title"] = str(body["original_title"] or "").strip()
        if "developer" in body:
            upd["developer"] = str(body["developer"] or "").strip()
        if "rj_code" in body:
            upd["rj_code"] = str(body["rj_code"] or "").strip().upper()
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
            fname = download_cover_to_project(proj, str(body.get("cover_url")).strip())
            handler._send_json(200, {"result": {"cover": fname}, "project": proj.stats()})
            return True
        if body.get("data_b64"):
            import base64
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

    if action == "cloud-sync":
        st = load_settings_fn()
        cfg = {**st, **{k: v for k, v in body.items() if v is not None}}
        res = sync_project_translation(proj, cfg, direction=body.get("direction") or "both")
        handler._send_json(200, {"result": res, "project": proj.stats()})
        return True

    if action == "launch":
        from core.runtime.launch_service import launch_game_project
        from core.runtime.process_manager import GameLaunchError
        st = load_settings_fn()
        try:
            res = launch_game_project(proj, settings=st, body=body, process_manager=GAME_PROCESSES)
        except GameLaunchError as e:
            handler._send_json(422, {
                "error": str(e),
                "launch_failed": True,
                "exit_code": e.exit_code,
                "log_path": e.log_path,
                "stderr": e.stderr_snippet,
                "project": proj.stats(),
            })
            return True
        except LookupError as e:
            handler._send_json(404, {"error": str(e)})
            return True
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
            return True
        save_settings_fn({"last_project_id": proj.id})
        handler._send_json(200, {"result": res, "project": proj.stats()})
        return True

    if action == "save-dir":
        sd = (body.get("save_dir") or "").strip()
        proj.save_meta(save_dir=os.path.abspath(sd) if sd else "")
        handler._send_json(200, {"result": detect_save_dirs(proj), "project": proj.stats()})
        return True

    if action == "delete":
        from core.library.import_hygiene import purge_deleted_project
        res = purge_deleted_project(proj)
        handler._send_json(200, {"result": res})
        return True

    if action == "open-dir":
        which = body.get("which")
        if which == "project":
            target = proj.dir
        elif which == "save":
            target = (body.get("path") or "").strip() or detect_save_dirs(proj).get("primary", "")
        elif which == "logs":
            from core.runtime.diagnostics import get_logs_dir
            target = get_logs_dir()
        else:
            target = gdir
        if target and os.path.isdir(target):
            os.startfile(target)
        handler._send_json(200, {"result": {"opened": target}})
        return True

    return False
