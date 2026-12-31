"""项目资料、元数据刮削应用、引擎修正与封面管理路由模块（从 server/routes_projects.py 解耦）。"""
import base64
import binascii
import os
import re
import sqlite3

from adapters import BY_NAME
from core.library.catalog import get_default_catalog
from core.library.catalog_candidates import confirmed_candidate
from core.library.cover_storage import (
    MAX_COVER_BYTES, cover_lookup_token, delete_project_cover, identity_snapshot,
    publish_project_cover, restore_automatic_cover,
)
from core.library.game_inspector import is_real_chinese_title
from core.library.import_hygiene import normalize_cover_bytes
from core.library.metadata_scraper import download_cover_to_project, search_metadata
from core.library.metadata_selection import collect_external_ids, sync_edited_store_ids
from core.library.project_cache import get_cache_lock
from core.library.store_provenance import apply_candidate_sources, validate_store_ids
from core.library.title_candidates import (
    adopt_title, adoption_patch, manual_title_patch, needs_machine_review, records_from_rows, remember_title_rows,
    title_is_protected, title_revision, update_title_usage,
)
from core.project import Project


def _record_identity(handler, proj):
    try:
        get_default_catalog().record_from_project(proj)
    except (OSError, sqlite3.Error, ValueError, RuntimeError) as exc:
        handler._send_json(409, {"error": f"项目已保存，名称库写入失败：{exc}", "project": proj.stats()})
        return False
    return True


def _save_manual_cover(proj: Project, raw: bytes, ext: str = "") -> str:
    if not raw or len(raw) > MAX_COVER_BYTES:
        raise ValueError("图片数据无效或超过 10MB")
    raw, ext = normalize_cover_bytes(raw, ext)
    return publish_project_cover(proj, raw, ext, source="manual")


def handle_project_media_post(handler, proj: Project, gdir: str, action: str, body) -> bool:
    """处理单项目的元数据查询/应用、资料修改、引擎重识与封面上传/提取动作。"""
    if action == "chinese-localization":
        from core.library.chinese_localization import preview_translations, review_installation
        try:
            install_id = str(body.get("installation_id") or "")
            if body.get("action", "preview") == "review":
                fields = {key: body[key] for key in ("manual_source", "source", "has_chinese", "evidence")
                          if key in body}
                if 'manual_evidence' in body:
                    fields['evidence'] = body['manual_evidence']
                result = review_installation(
                    proj, install_id, expected_game_dir=str(body.get("expected_game_dir") or ""), **fields,
                )
                project = proj.stats()
                if project['active_installation_id'] == install_id:
                    result = project['chinese_localization']
                handler._send_json(200, {"localization": result, "project": project})
            elif body.get("action", "preview") == "preview":
                offset = max(0, int(body.get("offset") or 0))
                handler._send_json(200, preview_translations(proj, install_id, offset=offset))
            else:
                raise ValueError("未知的中文来源操作")
        except (OSError, sqlite3.Error, TypeError, ValueError) as exc:
            handler._send_json(400, {"error": str(exc)})
        return True
    if action == "edition-options":
        from core.library.edition_lookup import select_release
        try:
            result = select_release(proj, body, catalog=get_default_catalog())
            if result.get('project'):
                if not _record_identity(handler, proj):
                    return True
            handler._send_json(200, result)
        except ValueError as exc:
            handler._send_json(409, {"error": str(exc)})
        return True
    if action == "local-art":
        from core.library.cover_extractor import local_art
        from core.library.cover_storage import image_evidence
        meta = proj.meta
        token = cover_lookup_token(meta)
        if body.get('cover_lookup_token') and body['cover_lookup_token'] != token:
            handler._send_json(409, {'error': '安装或封面设置已改变，请重新搜索'})
            return True
        options = []
        for candidate in local_art(meta.get('game_dir') or gdir, meta.get('engine')):
            image = candidate['raw']
            evidence = image_evidence(image, 'manual', candidate)
            raw, ext = normalize_cover_bytes(image, candidate['ext'])
            if body.get('digest') == evidence['sha256']:
                publish_project_cover(proj, raw, ext, source='manual', evidence=evidence,
                                      expected_identity=identity_snapshot(meta),
                                      expected_cover_revision=meta.get('cover_revision') or '')
                handler._send_json(200, dict(project=proj.stats(), items=[]))
                return True
            options.append(dict(**evidence, preview='data:image/' + ext[1:] + ';base64,' + base64.b64encode(raw).decode()))
        if body.get('digest'):
            raise ValueError('本地图候选已改变')
        handler._send_json(200, dict(items=options, cover_lookup_token=token))
        return True
    if action == "review-identity":
        from core.library.id_evidence import review_identity
        try:
            result = review_identity(proj, body, catalog=get_default_catalog())
            if body.get('decision') == 'confirm':
                if not _record_identity(handler, proj):
                    return True
            handler._send_json(200, result)
        except ValueError as exc:
            handler._send_json(409, {"error": str(exc)})
        return True
    if action == "metadata-search":
        from core.library.batch_scrape import rank_metadata_results_for_project
        from core.library.batch_scrape_helpers import strip_engine_query_prefix
        m = {**proj.meta, 'cover_portrait': body.get('cover_portrait') is True}
        raw_q = strip_engine_query_prefix(body.get("query"))
        default_q = strip_engine_query_prefix((m.get("internal_title") or m.get("original_title") or m.get("name") or m.get("title_zh") or "").strip())
        q = raw_q or default_q
        rj = str(body.get("rj_code") or m.get("rj_code") or "").strip().upper()
        sources = body.get("sources") if isinstance(body.get("sources"), list) else None
        use_anchor = not raw_q or raw_q == default_q
        res = search_metadata(
            query=q,
            rj_code=rj,
            sources=sources,
            catalog=get_default_catalog(),
            target_meta=m if use_anchor else None,
            include_cover_channels=bool(body.get('include_cover_channels')),
        )
        # Older metadata clients read the combined error map. Cover requests use scoped channels.
        if not body.get("include_cover_channels"):
            res["errors"] = {**res.get("errors", {}), **res.get("community_source_errors", {})}
        res["results"] = rank_metadata_results_for_project(m, res.get("results") or [])
        for row in res["results"]:
            row["title_revision"] = title_revision(m)
        if body.get('include_cover_channels'):
            res['cover_lookup_token'] = cover_lookup_token(m)
        res["title_candidates"] = remember_title_rows(proj, m, res["results"])
        handler._send_json(200, res)
        return True

    if action in ("adopt-title", "title-usage"):
        try:
            if action == "title-usage":
                update_title_usage(proj, body)
            else:
                adopt_title(proj, body.get("candidate_id"), body.get("title_revision"),
                            confirm_identity=body.get("confirm_identity") is True)
        except ValueError as exc:
            handler._send_json(409, {"error": str(exc)})
            return True
        handler._send_json(200, {"result": {"ok": True}, "project": proj.stats()})
        return True

    submitted_cover_token = body.get("cover_lookup_token")
    if action == "metadata-apply" or (action == "cover" and body.get("cover_url") and body.get("source") == "local"):
        selected_meta = proj.meta
        try:
            candidate = confirmed_candidate(get_default_catalog(), body, selected_meta)
        except ValueError as exc:
            handler._send_json(409, {"error": str(exc)})
            return True
        body = {**candidate, "apply_cover": body.get("apply_cover", True), "apply_title": body.get("apply_title", True)}

    if action == "metadata-apply":
        m = selected_meta
        upd = {}
        tzh = str(body.get("title_zh") or "").strip()
        orig = str(body.get("original_title") or body.get("canonical_title") or "").strip()
        dev = str(body.get("developer") or "").strip()
        if orig:
            upd["original_title"] = orig
            upd["original_title_confirmed"] = True
        if dev:
            upd["developer"] = dev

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

        try:
            selected_ids = collect_external_ids([body])
            validate_store_ids(m, selected_ids)
            collect_external_ids([m, body])
        except ValueError as exc:
            handler._send_json(409, {"error": str(exc)})
            return True
        with get_cache_lock(proj.id):
            current = proj.meta
            if submitted_cover_token and submitted_cover_token != cover_lookup_token(current):
                handler._send_json(409, {'error': '安装或封面已更改，请重新搜索'})
                return True
            if identity_snapshot(m) != identity_snapshot(current):
                handler._send_json(409, {"error": "作品或发行版已变化，请重新核对"})
                return True
            if body["apply_title"] and "title_revision" in body and body["title_revision"] != title_revision(current):
                handler._send_json(409, {"error": "中文译名已变化，请重新核对后采用"})
                return True
            if (body["apply_title"] and title_revision(m) == title_revision(current) and not current.get("title_zh")
                    and not title_is_protected(current) and is_real_chinese_title(tzh)):
                rows = records_from_rows(current, [body])
                title = next((row for row in rows if row["text"] == tzh), None)
                if title and title["kind"] != "machine" and title["relation"] != "conflict":
                    upd.update(adoption_patch(current, title, evidence=body["title_zh_evidence"]))
            if selected_ids:
                apply_candidate_sources(m, upd, body, selected_ids, confirmed=True)
                previous = proj.meta.get("external_ids")
                upd["external_ids"] = {**(previous if isinstance(previous, dict) else {}), **selected_ids}
                upd['confirmed_store_ids'] = {**m.get('confirmed_store_ids', {}), **{
                    s: k for s, k in selected_ids.items() if s in ('steam', 'dlsite')}}
                if "steam" in selected_ids:
                    upd["steam_app_id"] = selected_ids["steam"]
                if "dlsite" in selected_ids:
                    upd["rj_code"] = selected_ids["dlsite"]
            if upd:
                try:
                    get_default_catalog().check_project_ids(proj.meta | upd)
                except ValueError as exc:
                    handler._send_json(409, {"error": str(exc)})
                    return True
                proj.save_meta(**upd)
            cover_meta = proj.meta

        cover_downloaded = ""
        cover_error = ""
        cover_url = str(body.get("cover_url") or "").strip()
        if bool(body.get("apply_cover", True)) and cover_url:
            try:
                cover_downloaded = download_cover_to_project(
                    proj, cover_url, cover_source="manual", candidate=body, expected_identity=identity_snapshot(cover_meta),
                    expected_cover=cover_meta.get('cover') or '', expected_cover_revision=cover_meta.get('cover_revision') or '',
                )
            except Exception as e:
                cover_error = str(e)

        if not _record_identity(handler, proj):
            return True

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
        if "search_title_zh" in body:
            upd["search_title_zh"] = str(body["search_title_zh"] or "").strip()[:120]
            upd["search_title_zh_kind"] = "manual"
            upd["search_title_zh_source"] = "manual"
        if "original_title" in body:
            upd["original_title"] = str(body["original_title"] or "").strip()
        for field in ("name", "original_title"):
            if field in upd and upd[field] != proj.meta.get(field):
                upd[field + "_confirmed"] = bool(upd[field])
        if "developer" in body:
            upd["developer"] = str(body["developer"] or "").strip()
        if "rj_code" in body:
            upd["rj_code"] = str(body["rj_code"] or "").strip().upper()
            if upd["rj_code"] and not re.fullmatch(r"[RVB]J[0-9]{6,8}", upd["rj_code"]):
                handler._send_json(400, {"error": "请输入有效的 RJ、VJ 或 BJ 作品号"})
                return True
        if "steam_app_id" in body:
            raw_aid = str(body["steam_app_id"] or "").strip()
            if raw_aid and not re.fullmatch(r"[1-9][0-9]*", raw_aid):
                handler._send_json(400, {"error": "Steam AppID 应为正整数"})
                return True
            upd["steam_app_id"] = raw_aid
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
        if "cover_contain" in body:
            upd["cover_contain"] = bool(body["cover_contain"])
        if "favorite" in body:
            upd["favorite"] = bool(body["favorite"])
        if "translation_mode" in body and body["translation_mode"] in ("auto", "pack_only"):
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
        if upd or "title_zh" in body or new_engine:
            with get_cache_lock(proj.id):
                if "title_zh" in body:
                    current = proj.meta
                    title = str(body["title_zh"] or "").strip()
                    if not title or title != current.get("title_zh") or needs_machine_review(current):
                        upd.update(manual_title_patch(current, title))
                if "steam_app_id" in upd or "rj_code" in upd:
                    sync_edited_store_ids(proj.meta, upd)
                    decisions = dict(proj.meta.get("confirmed_store_ids") or {})
                    for field, site in (("rj_code", "dlsite"), ("steam_app_id", "steam")):
                        if field in upd:
                            decisions[site] = upd[field]
                    upd["confirmed_store_ids"] = decisions
                record = any(k in upd for k in ("name", "title_zh", "original_title", "aliases", "rj_code", "steam_app_id", "developer"))
                if record:
                    try:
                        get_default_catalog().check_project_ids(proj.meta | upd)
                    except ValueError as exc:
                        handler._send_json(409, {"error": str(exc)})
                        return True
                if new_engine:
                    proj.set_engine(new_engine)
                if upd:
                    proj.save_meta(**upd)
            if record and not _record_identity(handler, proj):
                return True
        handler._send_json(200, {"result": {"ok": True}, "project": proj.stats()})
        return True

    if action == "redetect-engine":
        handler._send_json(200, {"result": proj.redetect_engine(), "project": proj.stats()})
        return True

    if action == "cover":
        if body.get('action') == 'bind_steamgriddb':
            binding = str(body.get('game_id') or '').strip()
            if binding and not re.fullmatch(r'[1-9][0-9]{0,11}', binding):
                raise ValueError('SteamGridDB 作品 ID 应为正整数')
            with get_cache_lock(proj.id):
                proj.save_meta(steamgriddb_game_id=binding)
            handler._send_json(200, {'result': {'ok': True}, 'project': proj.stats()})
            return True
        if body.get('action') == 'restore_auto':
            if restore_automatic_cover(proj):
                from .project_helpers import ensure_auto_cover
                ensure_auto_cover(proj, gdir, auto_scrape=True, cover_portrait=body.get('cover_portrait') is True)
            handler._send_json(200, {'result': {'ok': True}, 'project': proj.stats()})
            return True
        if body.get("action") == "delete":
            delete_project_cover(proj)
            handler._send_json(200, {"result": {"deleted": True}, "project": proj.stats()})
            return True
        if body.get("cover_url"):
            snapshot = proj.meta
            if submitted_cover_token and submitted_cover_token != cover_lookup_token(snapshot):
                handler._send_json(409, {'error': '安装或封面已更改，请重新搜索'})
                return True
            fname = download_cover_to_project(
                proj, str(body.get("cover_url")).strip(), cover_source="manual", candidate=body,
                expected_identity=identity_snapshot(snapshot), expected_cover=snapshot.get('cover') or '',
                expected_cover_revision=snapshot.get('cover_revision') or '',
            )
            handler._send_json(200, {"result": {"cover": fname}, "project": proj.stats()})
            return True
        if body.get("data_b64"):
            raw_b64 = str(body.get("data_b64")).strip()
            if "," in raw_b64:
                raw_b64 = raw_b64.split(",", 1)[1]
            try:
                raw = base64.b64decode(raw_b64, validate=True)
            except (ValueError, binascii.Error) as exc:
                raise ValueError("图片 Base64 数据无效") from exc
            fname = _save_manual_cover(proj, raw)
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
        with open(src_img, "rb") as f:
            fname = _save_manual_cover(proj, f.read(MAX_COVER_BYTES + 1), ext)
        handler._send_json(200, {"result": {"cover": fname}, "project": proj.stats()})
        return True

    if action == "auto-cover":
        from core.library.cover_extractor import extract_and_save_auto_cover
        fname = extract_and_save_auto_cover(proj, gdir, replace_existing=True)
        if not fname:
            handler._send_json(400, {"error": "未在游戏目录中自动找到合适的标题图或封面，请点击「选择封面图片」手动指定"})
            return True
        handler._send_json(200, {"result": {"cover": fname}, "project": proj.stats()})
        return True

    if action == "capture-cover":
        from core.ocr.screen_ocr import capture_screen_region_detailed

        cap = capture_screen_region_detailed()
        if cap.get("status") == "cancelled":
            handler._send_json(200, {"result": {"cancelled": True}, "project": proj.stats()})
            return True
        if cap.get("status") != "ok" or not cap.get("image_bytes"):
            handler._send_json(400, {"error": cap.get("reason") or "框选截屏失败，请重试"})
            return True
        fname = _save_manual_cover(proj, cap["image_bytes"], ".png")
        handler._send_json(200, {"result": {"cover": fname, "cancelled": False}, "project": proj.stats()})
        return True

    return False
