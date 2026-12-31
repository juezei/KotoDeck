"""专项 E / C1 路由模块：游戏库游玩统计看板与批量元数据刮削（预览/确认/撤销）。"""
import os
import sqlite3
import urllib.parse

from core.library.analytics import batch_scrape_projects, compute_library_analytics
from core.library.catalog import get_default_catalog
from core.library.project_lifecycle import (
    ProjectConflict, TrashInstallations, canonical_path, project_write_activity, trash_records, trashed_conflict,
)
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
    if path == "/api/library/catalog/conflicts":
        try:
            conflicts = get_default_catalog().list_conflicts()
        except (RuntimeError, OSError, sqlite3.Error) as exc:
            handler._send_json(500, {"error": f"读取名称库冲突清单失败：{exc}"})
        else:
            handler._send_json(200, {"conflicts": conflicts})
        return True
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


def handle_library_post(handler, path: str, body, *, load_settings_fn=None, save_settings_fn=None) -> bool:
    if path == '/api/library/work-groups':
        from core.library.work_groups import reconcile
        from core.project import PROJECTS_DIR

        primary = body.get('primary_id')
        sources = body.get('source_ids', [])
        if (not isinstance(primary, str) or not isinstance(sources, list) or len(sources) > 100
                or any(not isinstance(pid, str) or pid == primary for pid in sources)):
            raise ValueError('请选择主卡与其他项目')
        handler._send_json(200, reconcile(PROJECTS_DIR, primary, sources, action=body.get('action', 'preview'),
                                          token=body.get('token', '')))
        return True
    if path == "/api/library/chinese-localization-migration":
        from core.library import chinese_migration
        action = body.get("action", "preview")
        try:
            if action == "preview":
                result = chinese_migration.preview()
            elif action == "apply":
                result = chinese_migration.apply(str(body.get("preview_token") or ""))
            elif action == "rollback":
                result = chinese_migration.rollback(str(body.get("migration_id") or ""))
            else:
                raise ValueError("未知的迁移动作")
            handler._send_json(200, result)
        except (OSError, ValueError) as exc:
            handler._send_json(409, {"error": str(exc)})
        return True
    if path == "/api/library/batch-open":
        from concurrent.futures import ThreadPoolExecutor, as_completed
        from core.identity import match_existing_project
        from core.library.installation_review import has_store_number, check_selection
        from core.project import open_or_create_project
        from server.project_helpers import (
            ensure_auto_cover as _ensure_auto_cover,
            find_open_target_trash,
            resolve_game_open_target as _resolve_game_open_target,
        )

        raw_items = body.get("items") if isinstance(body.get("items"), list) else []
        auto_group = bool(body.get("auto_group_versions", True))
        default_allow_generic = bool(body.get("allow_generic", True))
        existing = list_project_objects()
        trash = TrashInstallations(trash_records())
        trashed_by_id = {record.id: record for record in trash.records}
        by_id = {p.id: p for p in existing}
        existing_by_dir: dict[str, Project] = {}
        for p in existing:
            for d in [p.meta.get("game_dir")] + [i.get("game_dir") for i in (p.get_installations() or []) if isinstance(i, dict)]:
                if d:
                    existing_by_dir[canonical_path(str(d))] = p

        seen_dirs: set[str] = set()
        cover_jobs: list[tuple[Project, str]] = []
        touched_ids: list[str] = []
        pending_confirmations: list[dict] = []
        trash_hints: list[dict] = []
        imported = merged = skipped = 0
        errors: list[dict] = []
        last_pid = ""

        prepared = []
        for raw_item in raw_items:
            if not isinstance(raw_item, dict):
                continue
            raw_path = str(raw_item.get("game_dir") or raw_item.get("path") or "").strip().strip('"')
            if not raw_path:
                continue
            item_allow_gen = bool(raw_item.get("allow_generic", default_allow_generic))
            gdir, exe_path, ad, err_msg = _resolve_game_open_target(
                raw_path,
                str(raw_item.get("engine") or ""),
                allow_generic=item_allow_gen,
            )
            # Register numbered candidates before deciding where unnumbered copies belong.
            numbered = auto_group and len(raw_items) > 1 and ad and not err_msg and has_store_number(gdir, ad.name)
            prepared.append((not numbered, raw_item, raw_path, gdir, exe_path, ad, err_msg))

        for _, raw_item, raw_path, gdir, exe_path, ad, err_msg in sorted(prepared, key=lambda item: item[0]):
            try:
                hints = find_open_target_trash(trash, raw_path, gdir, ad.name if ad else "")
            except ProjectConflict as exc:
                errors.append({"game_dir": gdir or raw_path, **exc.data})
                continue
            if err_msg or not ad:
                errors.append({"game_dir": raw_path, "error": err_msg or "未识别出支持的游戏引擎"})
                continue
            norm_dir = canonical_path(gdir)
            if norm_dir in seen_dirs:
                continue
            seen_dirs.add(norm_dir)
            if hints:
                trash_hints.append({"game_dir": gdir, **hints})
            if norm_dir in existing_by_dir:
                ex_proj = existing_by_dir[norm_dir]
                try:
                    ex_proj.assert_active()
                except ProjectConflict as exc:
                    errors.append({"game_dir": gdir, **exc.data})
                    continue
                if not ex_proj.cover_path():
                    cover_jobs.append((ex_proj, gdir))
                skipped += 1
                last_pid = ex_proj.id
                continue

            attach_id = str(raw_item.get("attach_to_project_id") or "").strip()
            force_new = bool(raw_item.get("force_new", not auto_group))
            target_proj = by_id.get(attach_id) if (auto_group and attach_id) else None
            if auto_group and attach_id and target_proj is None:
                if attach_id in trashed_by_id:
                    error = trashed_conflict(attach_id, trash_projects=[trashed_by_id[attach_id].hint()]).data
                else:
                    error = {"error": "选择的项目已不存在，请重新扫描"}
                errors.append({"game_dir": gdir, **error})
                continue
            if not target_proj and auto_group and not force_new:
                m = match_existing_project(gdir, ad.name, existing)
                if m["matched"] and m["match_type"] != "exact_dir":
                    if m.get("auto_merge"):
                        target_proj = m["project"]
                    else:
                        from core.library.import_hygiene import resolve_meaningful_dir_name
                        mp = m["project"]
                        pending_confirmations.append({
                            "game_dir": os.path.abspath(gdir),
                            "name": resolve_meaningful_dir_name(gdir),
                            "engine": ad.name,
                            "match_type": m.get("match_type") or "",
                            "confidence": m.get("confidence", 0.0),
                            "title_similarity": m.get("title_similarity", 0.0),
                            "reason": m.get("reason") or "匹配置信度不足或标题不同，请人工确认",
                            "matched_project_id": mp.id if mp else "",
                            "matched_project_name": (mp.meta.get("title_zh") or mp.meta.get("name") or mp.id) if mp else "",
                            "matched_project": mp.stats() if mp else None,
                            "candidate_projects": m.get("candidate_projects", []),
                            **hints,
                        })
                        continue
            try:
                if target_proj is not None:
                    if attach_id:
                        check_selection(raw_item, gdir, ad.name, attach_id, existing)
                    target_proj.add_or_update_installation(gdir, exe_path=exe_path, engine=ad.name, activate=True)
                    existing_by_dir[norm_dir] = target_proj
                    cover_jobs.append((target_proj, gdir))
                    if target_proj.id not in touched_ids:
                        touched_ids.append(target_proj.id)
                    merged += 1
                    last_pid = target_proj.id
                else:
                    proj = open_or_create_project(gdir, ad.name, exe_path=exe_path)
                    if proj.id not in by_id:
                        existing.append(proj)
                        by_id[proj.id] = proj
                    existing_by_dir[norm_dir] = proj
                    cover_jobs.append((proj, gdir))
                    if proj.id not in touched_ids:
                        touched_ids.append(proj.id)
                    imported += 1
                    last_pid = proj.id
            except ProjectConflict as exc:
                errors.append({"game_dir": gdir, **exc.data})
            except Exception as e:
                errors.append({"game_dir": gdir, "error": str(e)})

        if cover_jobs:
            # 同一项目只提一次本地封面，避免并发写同一 project.json
            unique_jobs: dict[str, tuple[Project, str]] = {}
            for proj, gdir in cover_jobs:
                unique_jobs[proj.id] = (proj, gdir)
            workers = min(4, len(unique_jobs))
            with ThreadPoolExecutor(max_workers=workers) as pool:
                futs = [pool.submit(_ensure_auto_cover, p, d, auto_scrape=False) for p, d in unique_jobs.values()]
                for fut in as_completed(futs):
                    try:
                        fut.result()
                    except Exception:
                        pass

        if last_pid and callable(save_settings_fn):
            save_settings_fn({"last_project_id": last_pid})
        handler._send_json(
            200,
            {
                "imported": imported,
                "merged": merged,
                "skipped": skipped,
                "failed": len(errors),
                "errors": errors,
                "pending_confirmations": pending_confirmations,
                "trash_hints": trash_hints,
                "touched_ids": touched_ids,
                "projects": list_projects(),
            },
        )
        return True

    if path == "/api/library/auto-fill-covers":
        from core.library.cover_extractor import extract_and_save_auto_cover
        from core.library.cover_storage import delete_project_cover
        from core.library.extra_scrapers import lookup_known_chinese_title
        from core.library.game_inspector import (
            is_polluted_dir_title,
            is_real_chinese_title,
        )
        from core.library.import_hygiene import inspect_cover_quality
        from core.library.project_cache import get_cache_lock
        from core.library.title_candidates import display_title, needs_machine_review, title_is_protected
        from core.library.name_parser import strip_channel_promo
        filled = titles_fixed = 0
        for p in list_project_objects():
            m = p.meta
            gdir = str(m.get("game_dir") or "").strip()
            with get_cache_lock(p.id):
                m = p.meta
                cov_p = p.cover_path()
                if not cov_p or str(m.get("cover_source") or "").strip().lower() != "manual":
                    unusable = bool(cov_p and not inspect_cover_quality(cov_p).get("usable", True))
                    if (unusable or not cov_p) and gdir and extract_and_save_auto_cover(p, gdir, replace_existing=unusable):
                        filled += 1
                    elif unusable:
                        delete_project_cover(p, manual=False)
                cur_zh = str(m.get("title_zh") or "").strip()
                if (strip_channel_promo(cur_zh) != cur_zh and not title_is_protected(m)
                        and not needs_machine_review(m)):
                    cleaned = display_title(m)
                    if cleaned and not is_polluted_dir_title(cleaned, gdir):
                        p.save_meta(title_zh=cleaned)
                    else:
                        p.save_meta(title_zh='', title_zh_kind='', title_zh_source='', title_zh_evidence=[], title_zh_locale='')
                    titles_fixed += 1
                    continue
                if not title_is_protected(m) and not needs_machine_review(m) and cur_zh and (
                    not is_real_chinese_title(cur_zh) or is_polluted_dir_title(cur_zh, gdir)
                ):
                    known_zh = lookup_known_chinese_title(m.get("original_title", ""), m.get("name", ""))
                    if cur_zh != known_zh or is_polluted_dir_title(cur_zh, gdir):
                        p.save_meta(title_zh="", title_zh_kind="", title_zh_source="", title_zh_evidence=[])
                        titles_fixed += 1
        handler._send_json(
            200,
            {
                "result": {"filled": filled, "zh_detected": 0, "titles_fixed": titles_fixed},
                "projects": list_projects(),
            },
        )
        return True

    if path == "/api/library/translate-titles":
        from core.library.dlsite_cover_upgrader import enqueue_dlsite_bg_upgrade
        from core.library.title_translator import resolve_chinese_titles
        raw_ids = body.get("project_ids") if isinstance(body.get("project_ids"), list) else None
        id_filter = {str(x).strip() for x in raw_ids if str(x).strip()} if raw_ids else None
        force = bool(body.get("force", False))
        use_online_db = bool(body.get("use_online_db", True))
        bing_cover_fallback = bool(body.get("bing_cover_fallback", True))
        dlsite_bg_upgrade = bool(body.get("dlsite_bg_upgrade", True))
        fill_search_title_zh = bool(body.get("fill_search_title_zh", True))
        projs = list_project_objects(project_ids=id_filter)
        st = load_settings_fn() if callable(load_settings_fn) else {}
        res = resolve_chinese_titles(
            projs,
            settings_cfg=st,
            cover_portrait=body.get('cover_portrait') is True,
            force=force,
            use_online_db=use_online_db,
            bing_cover_fallback=bing_cover_fallback,
            fill_search_title_zh=fill_search_title_zh,
        )
        bg_scheduled = False
        if use_online_db and dlsite_bg_upgrade and projs:
            bg_scheduled = enqueue_dlsite_bg_upgrade(projs, timeout=10.0, force=force)
        res["dlsite_bg_upgrade_scheduled"] = bg_scheduled
        scope = id_filter if body.get('only_requested_projects') is True else None
        handler._send_json(200, {"result": res, "projects": list_projects(project_ids=scope)})
        return True

    if path == "/api/library/collections":
        act = str(body.get("action") or "save").strip().lower()
        try:
            if act == "delete":
                res = delete_custom_collection(str(body.get("id") or ""))
                handler._send_json(200, {"result": res, "collections": list_smart_collections(list_projects())})
            elif act == "save":
                saved = save_custom_collection(
                    str(body.get("name") or ""),
                    body.get("rules"),
                    collection_id=str(body.get("id") or ""),
                )
                handler._send_json(200, {"collection": saved, "collections": list_smart_collections(list_projects())})
            else:
                raise ValueError("集合操作仅支持保存（save）或删除（delete）")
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
            with project_write_activity(proj):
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
            cover_portrait=body.get('cover_portrait') is True,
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
                cover_portrait=body.get('cover_portrait') is True,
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
