"""提取、翻译、挂载、词典校对、质检与导出路由模块（从 server/app.py 解耦）。"""
import os
import time
import urllib.parse

from core.common import load_json, save_json, validate
from core.library.dict_import import (
    StalePreviewError,
    apply_dict_import,
    list_dict_snapshots,
    preview_dict_import,
    rollback_dict_import,
)
from core.packaging import export_ntpack, export_renpy_tl, export_standalone_patch, import_ntpack
from core.pipeline import run_auto_pipeline, upgrade_project_version
from core.profiler import build_profiles
from core.project import Project
from core.qa import export_review_csv, import_review_csv, run_qa
from core.rules import load_rules, save_rules
from core.term_extractor import extract_terms
from core.translator import retranslate_single_line, translate_project
from server.project_helpers import (
    estimate_translation as _estimate_translation,
    get_scene_entries as _get_scene_entries,
    import_any_dict as _import_any_dict,
    list_project_scenes as _list_project_scenes,
    search_entries as _search_entries,
)
from server.settings_store import resolve_secret as _resolve_secret
from server.tasks import TaskConflictError, start_bg_task


def handle_project_translate_get(handler, proj: Project, sub: str, qs: str, *, load_settings_fn, live_lock, live_recent) -> bool:
    if sub == "estimate":
        handler._send_json(200, _estimate_translation(proj, load_settings_fn()))
        return True
    if sub == "glossary":
        handler._send_json(200, {"glossary": load_json(proj.glossary_path, [])})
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
        page = max(1, int((params.get("page") or ["1"])[0]))
        size = min(100, max(10, int((params.get("size") or ["40"])[0])))
        handler._send_json(200, _search_entries(proj, q, flt, page, size))
        return True
    if sub == "scenes":
        params = urllib.parse.parse_qs(qs)
        q = (params.get("q") or [""])[0].strip()
        page = max(1, int((params.get("page") or ["1"])[0]))
        size = min(300, max(10, int((params.get("size") or ["100"])[0])))
        handler._send_json(200, _list_project_scenes(proj, q=q, page=page, size=size))
        return True
    if sub == "scene-entries":
        params = urllib.parse.parse_qs(qs)
        try:
            sidx = int((params.get("scene_index") or ["0"])[0])
        except ValueError:
            handler._send_json(400, {"error": "无效的 scene_index"})
            return True
        q = (params.get("q") or [""])[0].strip()
        only_issues = (params.get("only_issues") or ["0"])[0].strip().lower() in ("1", "true", "yes")
        try:
            handler._send_json(200, _get_scene_entries(proj, sidx, q=q, only_issues=only_issues))
        except ValueError as e:
            handler._send_json(404, {"error": str(e)})
        return True
    if sub == "dict-snapshots":
        handler._send_json(200, {"snapshots": list_dict_snapshots(proj)})
        return True
    if sub == "qa-issues":
        params = urllib.parse.parse_qs(qs)
        cat = (params.get("category") or [""])[0]
        lim = int((params.get("limit") or ["100"])[0])
        rep = load_json(proj.qa_path, {"counts": {}, "issues": [], "summary": None, "total_checked": 0})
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
    if action == "extract":
        handler._send_json(200, {"result": ad.extract(proj, gdir), "project": proj.stats()})
        return True

    if action == "mount":
        st = load_settings_fn()
        kw = {"capture_missed": bool(body.get("capture_missed", st.get("capture_missed", True)))}
        if ad.name == "renpy":
            kw["auto_font"] = bool(body.get("auto_font", st.get("auto_font", True)))
        handler._send_json(200, {"result": ad.install_hook(proj, gdir, **kw), "project": proj.stats()})
        return True

    if action == "unmount":
        handler._send_json(200, {"result": ad.uninstall_hook(proj, gdir), "project": proj.stats()})
        return True

    if action == "export-csv":
        out_csv = os.path.join(proj.dir, "review.csv")
        src_j = proj.google_path if body.get("source") == "google" else proj.qa_path
        n = export_review_csv(proj, src_j, out_csv, category=body.get("category") or None)
        handler._send_json(200, {"result": {"csv": out_csv, "rows": n}})
        return True

    if action == "export-patch":
        res = export_standalone_patch(proj, out_zip=(body.get("out_path") or "").strip() or None)
        handler._send_json(200, {"result": res})
        return True

    if action == "export-renpy-tl":
        res = export_renpy_tl(
            proj,
            lang=(body.get("lang") or "schinese").strip(),
            out_dir=(body.get("out_dir") or "").strip() or None,
        )
        handler._send_json(200, {"result": res})
        return True

    if action == "export-ntpack":
        res = export_ntpack(proj, out_path=(body.get("out_path") or "").strip() or None)
        handler._send_json(200, {"result": res})
        return True

    if action == "import-ntpack":
        res = import_ntpack(proj, (body.get("path") or "").strip(), overwrite=body.get("overwrite") is True,
                            mode=body.get("mode"), confirm_restore=body.get("confirm_restore") is True)
        handler._send_json(200, {"result": res, "project": proj.stats()})
        return True

    if action == "import-csv":
        cp = (body.get("path") or "").strip() or os.path.join(proj.dir, "review.csv")
        if not os.path.exists(cp):
            handler._send_json(400, {"error": f"CSV 不存在：{cp}"})
            return True
        handler._send_json(200, {"result": import_review_csv(proj, cp), "project": proj.stats()})
        return True

    if action == "qa":
        rep = run_qa(proj)
        handler._send_json(200, {
            "counts": rep["counts"],
            "total_checked": rep["total_checked"],
            "summary": rep.get("summary"),
        })
        return True

    if action == "export-mtool":
        handler._send_json(200, {"result": ad.export_mtool(proj, template_path=body.get("template_path") or None)})
        return True

    if action == "import-dict-preview":
        sp = (body.get("path") or "").strip()
        try:
            res = preview_dict_import(
                proj, sp,
                mode=(body.get("mode") or "fill_blank").strip(),
                category=(body.get("category") or "").strip(),
                offset=int(body.get("offset") or 0),
                limit=int(body.get("limit")) if body.get("limit") is not None else 200,
            )
            handler._send_json(200, {"preview": res})
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
        return True

    if action == "import-dict":
        sp = (body.get("path") or "").strip()
        if not sp or not os.path.exists(sp):
            handler._send_json(400, {"error": f"词库文件不存在：{sp}"})
            return True
        mode = (body.get("mode") or "fill_blank").strip()
        if mode in ("names_only", "polish_base"):
            handler._send_json(200, {"result": _import_any_dict(proj, sp, mode=mode), "project": proj.stats()})
            return True
        try:
            res = apply_dict_import(
                proj, sp, mode=mode,
                preview_token=(body.get("preview_token") or "").strip(),
                expected_file_fingerprint=(body.get("file_fingerprint") or "").strip(),
                expected_project_fingerprint=(body.get("project_fingerprint") or "").strip(),
                sync_names=bool(body.get("sync_names", True)),
                create_snapshot=bool(body.get("create_snapshot", True)),
            )
            handler._send_json(200, {"result": res, "project": proj.stats()})
        except StalePreviewError as e:
            handler._send_json(409, {
                "error": str(e), "stale": True,
                "change_reasons": e.change_reasons, "preview": e.preview,
            })
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
        return True

    if action == "import-dict-rollback":
        try:
            res = rollback_dict_import(
                proj,
                snapshot_id=(body.get("snapshot_id") or "").strip(),
                snapshot_path=(body.get("snapshot_path") or "").strip(),
            )
            handler._send_json(200, {"result": res, "project": proj.stats()})
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
        return True

    if action == "glossary":
        save_json(proj.glossary_path, body.get("glossary") or [])
        handler._send_json(200, {"result": {"saved": len(body.get("glossary") or [])}})
        return True

    if action == "terms":
        save_json(proj.terms_path, body.get("terms") or {})
        handler._send_json(200, {"result": {"saved": len(body.get("terms") or {})}})
        return True

    if action == "cache-update":
        src, dst = body.get("src", ""), body.get("dst", "")
        err = validate(src, dst)
        if err:
            handler._send_json(400, {"error": err})
            return True
        cache = proj.load_cache()
        cache[src] = dst
        proj.save_cache(cache)
        handler._send_json(200, {"result": {"ok": True}, "project": proj.stats()})
        return True

    if action == "import-missed":
        mp = os.path.join(gdir, "nexttrans_missed.json")
        if not os.path.exists(mp):
            handler._send_json(200, {"result": {"imported": 0, "note": "未发现 nexttrans_missed.json"}})
            return True
        missed = load_json(mp, {})
        ui = load_json(proj.ui_path, {"count": 0, "items": []})
        exist = {x["text"] for x in ui["items"]}
        added = 0
        for k in missed:
            if k not in exist:
                ui["items"].append({
                    "id": f"runtime:{len(ui['items'])}",
                    "file": "runtime_missed",
                    "type": "runtime",
                    "text": k,
                    "dst": "",
                })
                exist.add(k)
                added += 1
        ui["count"] = len(ui["items"])
        save_json(proj.ui_path, ui)
        handler._send_json(200, {"result": {"imported": added}, "project": proj.stats()})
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
        proj.update_cache({src: dst}, source="manual", status="locked", respect_locked=False)
        _record_live_override(proj.id, src, dst, live_lock, live_recent, live_overrides)
        handler._send_json(200, {"ok": True, "src": src, "dst": dst, "locked": True})
        return True

    if action == "live-retranslate":
        src = body.get("src") or ""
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
        res = retranslate_single_line(proj, src, cfg, old_dst=body.get("old_dst") or "", note=body.get("note") or "")
        _record_live_override(proj.id, res["src"], res["dst"], live_lock, live_recent, live_overrides)
        handler._send_json(200, {"ok": True, **res})
        return True

    if action in ("translate", "retranslate", "profiles", "extract-terms", "auto-pipeline", "upgrade-version"):
        st = load_settings_fn()
        eng = body.get("engine") or st.get("engine", "llm")
        proto = body.get("protocol") or st.get("protocol", "openai")
        cfg = {
            "engine": eng,
            "protocol": proto,
            "api_base": body.get("api_base") or st["api_base"],
            "api_key": _resolve_secret(body.get("api_key"), st["api_key"]) if "api_key" in body else st["api_key"],
            "model": body.get("model") or st["model"],
            "temperature": float(body.get("temperature") if body.get("temperature") is not None else st.get("temperature", 0.3)),
            "batch_size": int(body.get("batch_size") or st.get("batch_size", 30)),
            "window": int(body.get("window") or 50),
            "workers": int(body.get("workers") or st.get("workers", 4)),
            "timeout": int(body.get("timeout") or st.get("timeout", 90)),
            "custom_prompt": body.get("custom_prompt") if "custom_prompt" in body else st.get("custom_prompt", ""),
            "source_lang": body.get("source_lang") or proj.meta.get("source_lang") or "auto",
            "prompt_preset": body.get("prompt_preset") or st.get("prompt_preset", ""),
            "output_format": body.get("output_format") or st.get("output_format", "json"),
            "max_batch_chars": int(body.get("max_batch_chars") or st.get("max_batch_chars", 2200)),
            "context_mode": body.get("context_mode") or st.get("context_mode", "window"),
            "polish_all": bool(body.get("polish_all", False)),
            "reset_polish": bool(body.get("reset_polish", False)),
            "google_fallback": True,
        }
        fb_pid = (body.get("fallback_profile_id") or st.get("fallback_profile_id") or "").strip()
        if fb_pid:
            fb_p = next((x for x in (st.get("llm_profiles") or []) if x.get("id") == fb_pid), None)
            if fb_p:
                cfg["fallback_cfg"] = dict(fb_p)
        need_llm_key = not (action == "upgrade-version" and not bool(body.get("auto_translate", True)))
        if need_llm_key and eng != "google" and proto != "ollama" and not cfg["api_key"]:
            handler._send_json(400, {"error": "请先在「大模型配置」中填写 API Key，或切换为本地 Ollama / 免费 Google 模式"})
            return True

        pname = proj.meta.get("name") or proj.id
        try:
            if action == "profiles":
                tid = start_bg_task(
                    lambda cb, _s: build_profiles(proj, cfg, force=bool(body.get("force")), progress_cb=cb),
                    task_type="profiles",
                    project_id=proj.id,
                    title=f"角色人设生成 · {pname}",
                    exclusive=True,
                )
            elif action == "extract-terms":
                tid = start_bg_task(
                    lambda cb, _s: extract_terms(proj, cfg, progress_cb=cb),
                    task_type="extract_terms",
                    project_id=proj.id,
                    title=f"术语提取 · {pname}",
                    exclusive=True,
                )
            elif action == "auto-pipeline":
                tid = start_bg_task(
                    lambda cb, stop_ev: run_auto_pipeline(
                        proj, cfg, adapter=ad, game_dir=gdir,
                        force_extract=bool(body.get("force_extract", False)),
                        auto_profiles=bool(body.get("auto_profiles", True)),
                        auto_terms=bool(body.get("auto_terms", True)),
                        auto_mount=bool(body.get("auto_mount", True)),
                        mount_on_partial_failure=bool(body.get("mount_on_partial_failure", True)),
                        auto_font=bool(body.get("auto_font", st.get("auto_font", True))),
                        capture_missed=bool(body.get("capture_missed", st.get("capture_missed", True))),
                        progress_cb=cb, stop_event=stop_ev,
                    ),
                    task_type="translate",
                    project_id=proj.id,
                    title=f"一键全自动流水线 · {pname}",
                    exclusive=True,
                )
            elif action == "upgrade-version":
                new_dir = (body.get("new_game_dir") or "").strip().strip('"')
                if not new_dir or not os.path.isdir(new_dir):
                    handler._send_json(400, {"error": "请先选择新版本游戏目录"})
                    return True
                tid = start_bg_task(
                    lambda cb, stop_ev: upgrade_project_version(
                        proj, new_dir, cfg,
                        vault_dir=st.get("save_backup_dir", ""),
                        migrate_saves=bool(body.get("migrate_saves", True)),
                        auto_translate=bool(body.get("auto_translate", True)),
                        auto_mount=bool(body.get("auto_mount", True)),
                        translate_only_added=bool(body.get("translate_only_added", False)),
                        auto_font=bool(body.get("auto_font", st.get("auto_font", True))),
                        capture_missed=bool(body.get("capture_missed", st.get("capture_missed", True))),
                        progress_cb=cb, stop_event=stop_ev,
                    ),
                    task_type="upgrade",
                    project_id=proj.id,
                    title=f"跨版本升级 · {pname}",
                    exclusive=True,
                )
            else:
                if action == "retranslate":
                    src_kind = body.get("source") or "qa"
                    cfg["retranslate"] = (
                        proj.failed_path if src_kind == "failed"
                        else (proj.google_path if src_kind == "google" else proj.qa_path)
                    )
                    cfg["category"] = body.get("category", "")
                tid = start_bg_task(
                    lambda cb, stop_ev: translate_project(proj, cfg, progress_cb=cb, stop_event=stop_ev),
                    task_type="translate",
                    project_id=proj.id,
                    title=f"{'定向重翻' if action == 'retranslate' else '智能翻译'} · {pname}",
                    exclusive=True,
                )
        except TaskConflictError as e:
            handler._send_json(409, {"error": str(e)})
            return True
        handler._send_json(200, {"task_id": tid})
        return True

    return False
