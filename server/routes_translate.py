"""提取、翻译、挂载、词典校对、质检与导出路由模块（从 server/app.py 解耦）。"""
import os
import time
import urllib.parse

from core.common import load_json, save_json, validate
from core.library.character_cards import read_cards, save_cards
from core.library.dict_import import list_dict_snapshots
from core.library.project_lifecycle import ProjectConflict, project_write_activity
from core.library.quality_files import read_qa_report
from core.library.runtime_sources import RuntimeConflict
from core.library.wolf_extraction import needs_localized_review, retained_extraction
from core.pipeline import upgrade_project_version
from core.profiler import build_profiles
from core.project import Project
from core.qa import run_qa
from core.rules import load_rules, save_rules
from core.runtime.mount_sync import install_hook_with_digest, uninstall_hook_and_clear_digest
from core.term_extractor import extract_terms
from core.translator import retranslate_single_line
from server.project_helpers import (
    estimate_translation as _estimate_translation,
    get_scene_entries as _get_scene_entries,
    list_project_scenes as _list_project_scenes,
    search_entries as _search_entries,
)
from server.routes_queue import (
    build_translate_cfg as _build_translate_cfg,
    preview_failed_translation,
    start_queued_translation as _start_queued_translation,
)
from server.routes_translate_export import handle_project_export_and_dict_post
from server.settings_store import resolve_secret as _resolve_secret
from server.tasks import TaskConflictError, start_bg_task
from server.workbench_queries import scene_snapshot


def _scene_response(proj, sub, qs):
    params = urllib.parse.parse_qs(qs)
    installation = params.get('installation_id', [''])[0]
    snapshot = scene_snapshot(proj, installation)
    if sub == "scenes":
        q = (params.get("q") or [""])[0].strip()
        keys = ('role', 'speaker_id', 'kind', 'origin', 'locate_scene', 'locate_position')
        filters = {key: params[key][0] for key in keys if params.get(key)}
        try:
            page = max(1, int(params.get('page', ['1'])[0]))
            size = min(300, max(10, int(params.get('size', ['100'])[0])))
            if params.get('locate_index'):
                filters['locate_index'] = int(params['locate_index'][0])
        except ValueError:
            return 400, {'error': '无效的场景位置或分页参数'}
        return 200, _list_project_scenes(proj, q=q, page=page, size=size, snapshot=snapshot, **filters)
    if sub == "scene-entries":
        try:
            sidx = int((params.get("scene_index") or ["0"])[0])
            page = int(params.get('page', ['1'])[0])
            size = max(1, min(100, int(params['size'][0]))) if params.get('size') else None
            entry_index = int(params['entry_index'][0]) if params.get('entry_index') else None
        except ValueError:
            return 400, {'error': '无效的场景位置或分页参数'}
        q = (params.get("q") or [""])[0].strip()
        only_issues = (params.get("only_issues") or ["0"])[0].strip().lower() in ("1", "true", "yes")
        try:
            filters = {k: params[k][0] for k in ('speaker_id', 'kind', 'origin', 'status', 'scene_id', 'position_id', 'scene_search') if params.get(k)}
            return 200, _get_scene_entries(proj, sidx, q=q, only_issues=only_issues, snapshot=snapshot,
                                           page=page, size=size, entry_index=entry_index,
                                           reading=params.get('reading') == ['true'],
                                           actor_scenes=params.get('actor_scenes') == ['true'], **filters)
        except ValueError as e:
            return 404, {'error': str(e)}


def handle_project_translate_get(handler, proj: Project, sub: str, qs: str, *, load_settings_fn, live_lock, live_recent) -> bool:
    if sub == "estimate":
        params = urllib.parse.parse_qs(qs)
        settings = load_settings_fn()
        if 'translation_scope' in params:
            settings = dict(settings, translation_scope=params['translation_scope'][0])
        try:
            handler._send_json(200, _estimate_translation(proj, settings))
        except ValueError as exc:
            handler._send_json(400, {'error': str(exc)})
        return True
    if sub == "glossary":
        handler._send_json(200, read_cards(proj))
        return True
    if sub == "terms":
        handler._send_json(200, {"terms": load_json(proj.terms_path, {})})
        return True
    if sub == "rules":
        handler._send_json(200, {"rules": load_rules(proj)})
        return True
    if sub == "context-cache":
        params = urllib.parse.parse_qs(qs)
        src_q = (params.get("src") or [""])[0].strip() or None
        limit = min(1000, max(10, int((params.get("limit") or ["200"])[0])))
        handler._send_json(200, {"entries": proj.list_context_entries(src=src_q, limit=limit)})
        return True
    if sub == "live-recent":
        cache = proj.load_cache()
        locked = proj.get_locked_keys()
        with live_lock:
            recs = list(reversed(live_recent.get(proj.id) or []))
        items = [
            {
                "src": x["src"],
                "dst": cache.get(x["src"], x.get("dst", "")),
                "locked": x["src"] in locked,
                "ts": x.get("ts", 0),
            }
            for x in recs[:40]
        ]
        handler._send_json(200, {"items": items})
        return True
    if sub == "entries":
        params = urllib.parse.parse_qs(qs)
        q = (params.get("q") or [""])[0].strip().lower()
        flt = (params.get("filter") or ["all"])[0]
        file_filter = (params.get("file") or [""])[0].strip()
        page = max(1, int((params.get("page") or ["1"])[0]))
        size = min(200, max(10, int((params.get("size") or ["40"])[0])))
        filters = {k: params[k][0].strip() for k in ('role', 'kind', 'scene', 'speaker_id', 'update_status') if params.get(k)}
        positions = (params.get('positions') or [''])[0] == '1'
        handler._send_json(200, _search_entries(proj, q, flt, page, size, file_filter=file_filter,
                                                positions=positions, **filters))
        return True
    if sub in ('scenes', 'scene-entries'):
        with project_write_activity(proj):
            before = proj.meta
            code, result = _scene_response(proj, sub, qs)
            after = proj.assert_active()
            if any(before.get(k) != after.get(k) for k in ('active_installation_id', 'game_dir', 'engine', 'installation_revision')):
                raise ProjectConflict('当前安装版本已切换，请刷新场景', 'installation_changed')
        handler._send_json(code, result)
        return True
    if sub == "dict-snapshots":
        handler._send_json(200, {"snapshots": list_dict_snapshots(proj)})
        return True
    if sub == "qa-issues":
        params = urllib.parse.parse_qs(qs)
        cat = (params.get("category") or [""])[0]
        lim = int((params.get("limit") or ["100"])[0])
        rep = read_qa_report(proj.qa_path)
        issues = [x for x in rep.get("issues", []) if not cat or x.get("category") == cat][:lim]
        handler._send_json(200, {
            "counts": rep.get("counts", {}),
            "summary": rep.get("summary"),
            "total_checked": rep.get("total_checked", 0),
            "issues": issues,
        })
        return True
    return False


def _record_live_override(proj_id: str, src: str, dst: str, live_lock, live_recent, live_overrides):
    now = time.time()
    with live_lock:
        ov = live_overrides.setdefault(proj_id, [])
        ov.append({"src": src, "dst": dst, "ts": now})
        if len(ov) > 200:
            del ov[:-200]
        recs = live_recent.setdefault(proj_id, [])
        recs[:] = [x for x in recs if x["src"] != src]
        recs.append({"src": src, "dst": dst, "ts": now})


def _extraction_response(proj, result):
    if not result.get("skipped") and "coverage_summary" not in result and "extraction_summary" not in result and "source_language" not in result:
        proj.save_meta(last_extract_at=int(time.time()), last_extract_reason=str(result.get("reason") or ""))
    return {"result": result, "project": proj.stats()}


def handle_project_translate_post(
    handler,
    proj: Project,
    ad,
    gdir: str,
    action: str,
    body,
    *,
    load_settings_fn,
    live_lock,
    live_recent,
    live_overrides,
) -> bool:
    if action == 'preview-script' and ad.name == 'renpy':
        handler._send_json(200, ad.preview(gdir))
        return True
    if action == 'preview-script' and ad.name == 'nscripter':
        handler._send_json(200, ad.preview(gdir))
        return True
    if action == "extract":
        options = {}
        if 'undo_token' in body:
            from core.library.extraction_review import undo_extraction
            undo_extraction(proj, body['undo_token'])
            handler._send_json(200, {'project': proj.stats(), 'result': {'restored': True}})
            return True
        if 'review' in body:
            if (not body.get('background') or ad.name in ('kirikiri', 'wolf')
                    or not isinstance(body['review'], str) or not body['review']):
                raise ValueError('请通过后台提取任务核对预览')
            options['review'] = body['review']
        if ad.name == "kirikiri":
            encoding = body.get("encoding", "auto")
            if encoding not in ("auto", "utf-8", "cp932", "utf-16-le", "utf-16-be"):
                handler._send_json(400, {"error": "不支持的 KAG 脚本编码"})
                return True
            options["encoding"] = encoding
        elif ad.name == "wolf":
            if not os.path.isdir(gdir):
                handler._send_json(400, {"error": "游戏目录已移动或删除，请重新定位游戏目录后再提取"})
                return True
            language = body.get("source_language", "auto")
            if not isinstance(language, str) or language not in ad.source_languages:
                handler._send_json(400, {"error": "不支持的 Wolf 源语言"})
                return True
            options["source_language"] = language
            if "confirm_empty" in body:
                confirmation = body["confirm_empty"]
                if not isinstance(confirmation, str) or not confirmation:
                    handler._send_json(400, {"error": "无效的空快照确认，请重新提取"})
                    return True
                options["confirm_empty"] = confirmation
        if body.get("background") is True:
            def run_extract(progress_cb, stop_event):
                result = ad.extract_with_progress(proj, gdir, progress_cb, stop_event, **options)
                return _extraction_response(proj, result) if result else {}

            try:
                tid = start_bg_task(run_extract, task_type="extract", project_id=proj.id, project=proj,
                                    title=f"提取文本 · {proj.meta.get('name') or proj.id}", exclusive=True)
            except TaskConflictError as exc:
                handler._send_json(409, {"error": str(exc)})
            else:
                handler._send_json(200, {"task_id": tid})
            return True
        handler._send_json(200, _extraction_response(proj, ad.extract(proj, gdir, **options)))
        return True

    if action == "mount":
        st = load_settings_fn()
        kw = {"capture_missed": bool(body.get("capture_missed", st.get("capture_missed", True)))}
        if ad.name == "renpy":
            kw["auto_font"] = bool(body.get("auto_font", st.get("auto_font", True)))
        handler._send_json(200, {"result": install_hook_with_digest(ad, proj, gdir, **kw), "project": proj.stats()})
        return True

    if action == "unmount":
        handler._send_json(200, {"result": uninstall_hook_and_clear_digest(ad, proj, gdir), "project": proj.stats()})
        return True
    if handle_project_export_and_dict_post(handler, proj, ad, action, body, load_settings_fn=load_settings_fn):
        return True

    if action == "qa":
        rep = run_qa(proj)
        handler._send_json(200, {
            "counts": rep["counts"],
            "total_checked": rep["total_checked"],
            "summary": rep.get("summary"),
        })
        return True

    if action == "glossary":
        handler._send_json(200, save_cards(proj, body.get('glossary'), body.get('revision')))
        return True

    if action == "terms":
        save_json(proj.terms_path, body.get("terms") or {})
        handler._send_json(200, {"result": {"saved": len(body.get("terms") or {})}})
        return True

    if action == "cache-update":
        src, dst = body.get("src", ""), body.get("dst", "")
        err = validate(src, dst, engine=ad.name)
        if err:
            handler._send_json(400, {"error": err})
            return True
        cache = proj.load_cache()
        cache[src] = dst
        proj.save_cache(cache)
        handler._send_json(200, {"result": {"ok": True}, "project": proj.stats()})
        return True

    if action == "rules":
        saved = save_rules(proj, body.get("rules") if isinstance(body.get("rules"), dict) else body)
        handler._send_json(200, {"rules": saved})
        return True

    if action == "context-cache":
        op = (body.get("op") or "upsert").strip().lower()
        if op == "delete":
            ch = (body.get("context_hash") or "").strip()
            if not ch:
                handler._send_json(400, {"error": "missing context_hash"})
                return True
            ok = proj.delete_context_entry(ch)
            handler._send_json(200, {"ok": ok, "context_hash": ch})
            return True
        items = body.get("items") if isinstance(body.get("items"), list) else [body]
        locked_flag = bool(body.get("locked", True))
        st_tag = "locked" if locked_flag else "auto"
        src_tag = "manual" if locked_flag else "llm"
        written = proj.update_context_cache(items, source=src_tag, status=st_tag, respect_locked=not locked_flag)
        handler._send_json(200, {"ok": True, "written": written})
        return True

    if action == "live-override":
        src = body.get("src") or ""
        dst = (body.get("dst") or "").strip()
        eng = (proj.meta.get("engine") or "").strip().lower() or None
        err = validate(src, dst, engine=eng)
        if err:
            handler._send_json(400, {"error": err})
            return True
        prev_dst = proj.get_cached(src)
        prev_m = (proj.get_cache_meta() or {}).get(src) or {}
        proj.update_cache({src: dst}, source="manual", status="locked", respect_locked=False)
        from core.library.version_history import record_batch_revisions
        from core.library.translation_memory import record_to_translation_memory
        record_batch_revisions(
            proj,
            [{"src": src, "old_dst": prev_dst, "new_dst": dst, "old_source": prev_m.get("source", ""),
              "new_source": "manual", "old_status": prev_m.get("status", ""), "new_status": "locked"}],
            action="manual_edit", label="人工校对单句", source="manual",
        )
        record_to_translation_memory(proj, {src: dst}, source="manual")
        _record_live_override(proj.id, src, dst, live_lock, live_recent, live_overrides)
        handler._send_json(200, {"ok": True, "src": src, "dst": dst, "locked": True})
        return True

    if action == "live-retranslate":
        src = body.get("src") or ""
        if ad.name == "wolf" and (retained_extraction(proj) or needs_localized_review(proj, src)):
            handler._send_json(400, {"error": "请在校对中使用中文目录文本，或重新提取其他源语言后再翻译"})
            return True
        st = load_settings_fn()
        cfg = {
            "engine": body.get("engine") or st.get("engine", "llm"),
            "protocol": body.get("protocol") or st.get("protocol", "openai"),
            "api_base": body.get("api_base") or st["api_base"],
            "api_key": _resolve_secret(body.get("api_key"), st["api_key"]) if "api_key" in body else st["api_key"],
            "model": body.get("model") or st["model"],
            "temperature": float(body.get("temperature") if body.get("temperature") is not None else st.get("temperature", 0.3)),
            "timeout": int(body.get("timeout") or st.get("timeout", 30)),
            "custom_prompt": st.get("custom_prompt", ""),
            "source_lang": body.get("source_lang") or proj.meta.get("source_lang") or "auto",
            "prompt_preset": body.get("prompt_preset") or st.get("prompt_preset", ""),
        }
        if body.get('prompt_kind') == 'proofread':
            cfg['prompt_kind'] = 'proofread'
            cfg['installation_id'] = body.get('installation_id')
        res = retranslate_single_line(proj, src, cfg, old_dst=body.get("old_dst") or "", note=body.get("note") or "")
        _record_live_override(proj.id, res["src"], res["dst"], live_lock, live_recent, live_overrides)
        handler._send_json(200, {"ok": True, **res})
        return True

    if action in ("translate", "retranslate", "profiles", "extract-terms", "auto-pipeline", "upgrade-version"):
        if action == "auto-pipeline":
            caps = ad.get_capabilities(gdir)
            if not caps.get("runtime_translate"):
                reason = caps.get("mount_block_reason") or "当前引擎不支持运行期挂载，无法执行全自动流水线"
                handler._send_json(400, {"error": reason})
                return True
        if action != "upgrade-version" and ad.name == "wolf" and retained_extraction(proj):
            handler._send_json(400, {"error": "上次提取保留了旧快照，请重新选择来源并提取后再翻译"})
            return True
        if action in ("translate", "auto-pipeline"):
            stats = proj.stats()
            if action == 'translate' and stats.get('snapshot_stale'):
                handler._send_json(409, {"error": stats['last_extract_reason']})
                return True
            needs_text = action == "translate" or stats.get("last_extract_at")
            if needs_text and not stats["total_lines"] and not (action == 'translate' and 'runtime_selection' in body):
                handler._send_json(400, {"error": "当前没有可翻译文本，请确认游戏目录和引擎后提取文本"})
                return True
        st = load_settings_fn()
        cfg = _build_translate_cfg(proj, body, st)
        if action == 'retranslate' and body.get('source') == 'failed' and body.get('preview') is True:
            try:
                handler._send_json(200, preview_failed_translation(proj, body, cfg))
            except RuntimeConflict as exc:
                handler._send_json(409, {'error': str(exc)})
            except ValueError as exc:
                handler._send_json(400, {'error': str(exc)})
            return True
        eng, proto = cfg["engine"], cfg["protocol"]
        no_llm_key = eng != "google" and proto != "ollama" and not cfg["api_key"]
        upgrade_warning = ""
        if action == "upgrade-version":
            if body.get("auto_translate") is not False and no_llm_key:
                body = {**body, "auto_translate": False}
                upgrade_warning = "未配置 API Key，已自动跳过补译新增文本，仅执行版本切换与词库继承"
        elif no_llm_key:
            handler._send_json(400, {"error": "请先在「大模型配置」中填写 API Key，或切换为本地 Ollama / 免费 Google 模式"})
            return True

        pname = proj.meta.get("name") or proj.id
        qid = ""
        try:
            if action == "profiles":
                tid = start_bg_task(
                    lambda cb, _s: build_profiles(proj, cfg, force=bool(body.get("force")), progress_cb=cb),
                    task_type="profiles",
                    project_id=proj.id,
                    project=proj,
                    title=f"角色人设生成 · {pname}",
                    exclusive=True,
                )
            elif action == "extract-terms":
                tid = start_bg_task(
                    lambda cb, _s: extract_terms(proj, cfg, progress_cb=cb),
                    task_type="extract_terms",
                    project_id=proj.id,
                    project=proj,
                    title=f"术语提取 · {pname}",
                    exclusive=True,
                )
            elif action == "auto-pipeline":
                tid, qid = _start_queued_translation(
                    proj, "auto-pipeline", body, cfg, st,
                    title=f"一键全自动流水线 · {pname}",
                )
            elif action == "upgrade-version":
                new_dir = (body.get("new_game_dir") or "").strip().strip('"')
                if not new_dir or not os.path.isdir(new_dir):
                    handler._send_json(400, {"error": "请先选择新版本游戏目录"})
                    return True
                from core.library.project_lifecycle import canonical_path, reject_reserved_installations
                reject_reserved_installations(proj.projects_dir, {canonical_path(new_dir)})
                tid = start_bg_task(
                    lambda cb, stop_ev: upgrade_project_version(
                        proj, new_dir, cfg,
                        vault_dir=st.get("save_backup_dir", ""),
                        migrate_saves=bool(body.get("migrate_saves", True)),
                        auto_translate=body.get("auto_translate"),
                        auto_extract=body.get("auto_extract"),
                        auto_mount=body.get("auto_mount"),
                        translate_only_added=bool(body.get("translate_only_added", False)),
                        auto_font=bool(body.get("auto_font", st.get("auto_font", True))),
                        capture_missed=bool(body.get("capture_missed", st.get("capture_missed", True))),
                        progress_cb=cb, stop_event=stop_ev,
                    ),
                    task_type="upgrade",
                    project_id=proj.id,
                    project=proj,
                    title=f"跨版本升级 · {pname}",
                    exclusive=True,
                )
            else:
                from core.translation.comparison import SCOPES, check_scope
                label = '定向重翻' if action == 'retranslate' else '智能翻译'
                if 'translation_scope' in body:
                    label = SCOPES[check_scope(body['translation_scope'])]
                tid, qid = _start_queued_translation(proj, action, body, cfg, st, title=f"{label} · {pname}")
        except (TaskConflictError, RuntimeConflict) as e:
            handler._send_json(409, {"error": str(e)})
            return True
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
            return True
        resp_body = {"task_id": tid}
        if qid:
            resp_body["queue_id"] = qid
        if upgrade_warning:
            resp_body["warning"] = upgrade_warning
        handler._send_json(200, resp_body)
        return True

    return False
