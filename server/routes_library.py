"""专项 E / C1 路由模块：游戏库游玩统计看板与批量元数据刮削（预览/确认/撤销）。"""
import os
import urllib.parse

from core.library.analytics import batch_scrape_projects, compute_library_analytics
from core.library.batch_scrape import (
    apply_batch_scrape_plan,
    list_batch_scrape_history,
    preview_batch_scrape,
    undo_batch_scrape,
)
from core.library.collections import (
    batch_organize_projects,
    delete_custom_collection,
    list_smart_collections,
    migrate_project_directory,
    save_custom_collection,
)
from core.project import Project, list_project_objects, list_projects
from server.tasks import TaskConflictError, start_bg_task


def handle_library_get(handler, path: str, qs: str) -> bool:
    if path == "/api/library/analytics":
        params = urllib.parse.parse_qs(qs)
        year_raw = (params.get("year") or [""])[0].strip()
        year = None
        if year_raw:
            try:
                year = int(year_raw)
            except ValueError:
                handler._send_json(400, {"error": f"无效年份：{year_raw}"})
                return True
        data = compute_library_analytics(list_project_objects(), year=year)
        handler._send_json(200, data)
        return True

    if path == "/api/library/batch-scrape/history":
        handler._send_json(200, {"history": list_batch_scrape_history()})
        return True

    if path == "/api/library/collections":
        handler._send_json(200, {"collections": list_smart_collections(list_projects())})
        return True
    return False


def handle_library_post(handler, path: str, body, *, load_settings_fn=None) -> bool:
    if path == "/api/library/auto-fill-covers":
        from core.library.cover_extractor import extract_and_save_auto_cover
        from core.library.game_inspector import (
            detect_bundled_chinese,
            extract_local_chinese_title,
            is_real_chinese_title,
        )
        filled = 0
        zh_detected = 0
        titles_fixed = 0
        for p in list_project_objects():
            gdir = p.meta.get("game_dir") or ""
            eng = p.meta.get("engine", "")
            cov_path = p.cover_path()
            if not cov_path and gdir and extract_and_save_auto_cover(p, gdir):
                filled += 1
            elif cov_path and gdir and not p.meta.get("cover_is_icon", False):
                from core.library.cover_extractor import is_rpgmaker_default_icon
                if is_rpgmaker_default_icon(cov_path):
                    if extract_and_save_auto_cover(p, gdir, replace_default_icon=True):
                        filled += 1
                    else:
                        p.save_meta(cover_is_icon=True)
            cur_zh = str(p.meta.get("title_zh") or "").strip()
            if not is_real_chinese_title(cur_zh):
                local_zh = extract_local_chinese_title(gdir, eng) if gdir else ""
                if is_real_chinese_title(local_zh):
                    p.save_meta(title_zh=local_zh)
                    titles_fixed += 1
                elif cur_zh:
                    # 清理历史刮削误写入的纯英文/日文假 title_zh
                    p.save_meta(title_zh="")
                    titles_fixed += 1
            prev_reason = str(p.meta.get("chinese_detect_reason") or "")
            needs_recheck_third_party = (
                p.meta.get("translation_mode") == "official_zh"
                and "第三方汉化词库" in prev_reason
            )
            if gdir and (not p.meta.get("chinese_checked") or needs_recheck_third_party):
                zh_info = detect_bundled_chinese(gdir, eng)
                patch = {"chinese_checked": True, "chinese_detect_reason": zh_info["reason"]}
                if zh_info["has_chinese"] and p.meta.get("translation_mode") == "auto" and not p.meta.get("hook_installed") and p.count_cache() == 0:
                    patch["translation_mode"] = "official_zh"
                    zh_detected += 1
                elif needs_recheck_third_party and not zh_info["has_chinese"]:
                    patch["translation_mode"] = "auto"
                p.save_meta(**patch)
            # 为缺少 version 的老项目安装记录回写二进制真实版本号
            insts = p.get_installations()
            ver_changed = False
            for inst in insts:
                igdir = str(inst.get("game_dir") or "").strip()
                if not inst.get("version") and igdir and os.path.isdir(igdir):
                    from core.library.version_detector import detect_binary_game_version
                    bv = detect_binary_game_version(igdir, inst.get("engine") or eng, main_exe=str(inst.get("exe_path") or ""))
                    if bv:
                        inst["version"] = bv
                        ver_changed = True
            if ver_changed:
                p.save_meta(installations=insts)
        handler._send_json(
            200,
            {
                "result": {"filled": filled, "zh_detected": zh_detected, "titles_fixed": titles_fixed},
                "projects": list_projects(),
            },
        )
        return True

    if path == "/api/library/translate-titles":
        from core.library.title_translator import resolve_chinese_titles
        raw_ids = body.get("project_ids") if isinstance(body.get("project_ids"), list) else None
        id_filter = {str(x).strip() for x in raw_ids if str(x).strip()} if raw_ids else None
        force = bool(body.get("force", False))
        use_online_db = bool(body.get("use_online_db", True))
        projs = list_project_objects()
        if id_filter is not None:
            projs = [p for p in projs if p.id in id_filter]
        st = load_settings_fn() if callable(load_settings_fn) else {}
        res = resolve_chinese_titles(
            projs,
            settings_cfg=st,
            force=force,
            use_online_db=use_online_db,
        )
        handler._send_json(200, {"result": res, "projects": list_projects()})
        return True

    if path == "/api/library/collections":
        act = str(body.get("action") or "save").strip().lower()
        try:
            if act == "delete":
                res = delete_custom_collection(str(body.get("id") or ""))
                handler._send_json(200, {"result": res, "collections": list_smart_collections(list_projects())})
            else:
                saved = save_custom_collection(
                    str(body.get("name") or ""),
                    body.get("rules") if isinstance(body.get("rules"), dict) else {},
                    collection_id=str(body.get("id") or ""),
                )
                handler._send_json(200, {"collection": saved, "collections": list_smart_collections(list_projects())})
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
        return True

    if path == "/api/library/batch-organize":
        pids = body.get("project_ids") if isinstance(body.get("project_ids"), list) else []
        by_id = {p.id: p for p in list_project_objects()}
        try:
            res = batch_organize_projects(
                by_id,
                pids,
                add_tags=body.get("add_tags") if isinstance(body.get("add_tags"), list) else None,
                remove_tags=body.get("remove_tags") if isinstance(body.get("remove_tags"), list) else None,
                favorite=body.get("favorite") if "favorite" in body else None,
                play_status=body.get("play_status") if "play_status" in body else None,
                translation_mode=body.get("translation_mode") if "translation_mode" in body else None,
            )
            handler._send_json(200, {"result": res})
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
        return True

    if path == "/api/library/migrate-dir":
        pid = str(body.get("project_id") or "").strip()
        new_dir = str(body.get("new_game_dir") or "").strip()
        if not pid or not new_dir:
            handler._send_json(400, {"error": "缺少 project_id 或目标目录"})
            return True
        try:
            proj = Project(pid)
            res = migrate_project_directory(
                proj,
                new_dir,
                mode=str(body.get("mode") or "relocate"),
                install_id=str(body.get("install_id") or ""),
            )
            handler._send_json(200, {"result": res, "project": proj.stats()})
        except (ValueError, OSError) as e:
            handler._send_json(400, {"error": str(e)})
        return True

    if path == "/api/library/batch-scrape/preview":
        only_missing = bool(body.get("only_missing", True))
        apply_cover = bool(body.get("apply_cover", True))
        sources = body.get("sources") if isinstance(body.get("sources"), list) else None
        raw_ids = body.get("project_ids") if isinstance(body.get("project_ids"), list) else None
        id_filter = {str(x).strip() for x in raw_ids if str(x).strip()} if raw_ids else None
        projs = list_project_objects()
        if id_filter is not None:
            projs = [p for p in projs if p.id in id_filter]
        preview = preview_batch_scrape(
            projs,
            only_missing=only_missing,
            apply_cover=apply_cover,
            sources=sources,
        )
        handler._send_json(200, {"preview": preview})
        return True

    if path == "/api/library/batch-scrape/apply":
        selections = body.get("items") if isinstance(body.get("items"), list) else []
        apply_cover = bool(body.get("apply_cover", True))
        by_id = {p.id: p for p in list_project_objects()}
        res = apply_batch_scrape_plan(by_id, selections, apply_cover=apply_cover)
        handler._send_json(200, {"result": res})
        return True

    if path == "/api/library/batch-scrape/undo":
        batch_id = str(body.get("batch_id") or "").strip()
        try:
            res = undo_batch_scrape(batch_id)
            handler._send_json(200, {"result": res})
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
        return True

    if path == "/api/library/batch-scrape":
        only_missing = bool(body.get("only_missing", True))
        apply_cover = bool(body.get("apply_cover", True))
        sources = body.get("sources") if isinstance(body.get("sources"), list) else None
        raw_ids = body.get("project_ids") if isinstance(body.get("project_ids"), list) else None
        id_filter = {str(x).strip() for x in raw_ids if str(x).strip()} if raw_ids else None

        def _run_batch(cb, stop_ev):
            projs = list_project_objects()
            if id_filter is not None:
                projs = [p for p in projs if p.id in id_filter]
            return batch_scrape_projects(
                projs,
                only_missing=only_missing,
                apply_cover=apply_cover,
                sources=sources,
                progress_cb=cb,
                stop_event=stop_ev,
            )

        try:
            tid = start_bg_task(
                _run_batch,
                task_type="batch_scrape",
                project_id="_library",
                title="游戏库批量元数据刮削",
                exclusive=True,
            )
        except TaskConflictError as e:
            handler._send_json(409, {"error": str(e)})
            return True
        handler._send_json(200, {"task_id": tid})
        return True
    return False
