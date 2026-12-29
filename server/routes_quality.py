"""B3 翻译质量路由模块：风格预设、章节摘要生成/编辑与独立校对任务。"""
from core.project import Project
from core.translation.proofreader import proofread_project
from core.translation.quality_presets import list_style_presets, resolve_role_cfg
from core.translation.scene_summary import (
    generate_scene_summaries,
    load_scene_summaries,
    save_scene_summaries,
)
from server.routes_queue import build_translate_cfg
from server.tasks import TaskConflictError, start_bg_task


def handle_quality_get(handler, path: str, _qs: str) -> bool:
    if path == "/api/llm/style-presets":
        handler._send_json(200, {"presets": list_style_presets()})
        return True
    return False


def handle_project_quality_get(handler, proj: Project, sub: str, _qs: str) -> bool:
    if sub == "scene-summaries":
        handler._send_json(200, {"summaries": load_scene_summaries(proj)})
        return True
    return False


def handle_project_quality_post(handler, proj: Project, action: str, body: dict, *, load_settings_fn) -> bool:
    if action == "scene-summaries":
        mode = str(body.get("action") or ("save" if isinstance(body.get("summaries"), dict) else "generate")).strip().lower()
        if mode == "save":
            saved = save_scene_summaries(proj, body.get("summaries") or {})
            handler._send_json(200, {"summaries": saved, "count": len(saved)})
            return True

        st = load_settings_fn()
        base_cfg = build_translate_cfg(proj, body, st)
        sum_cfg = resolve_role_cfg(base_cfg, st, "summary")
        if sum_cfg["engine"] != "google" and sum_cfg["protocol"] != "ollama" and not sum_cfg["api_key"]:
            handler._send_json(400, {"error": "请先在「大模型配置」中填写 API Key，或切换为本地 Ollama"})
            return True
        pname = proj.meta.get("name") or proj.id
        try:
            tid = start_bg_task(
                lambda cb, stop_ev: generate_scene_summaries(
                    proj,
                    sum_cfg,
                    force=bool(body.get("force", False)),
                    scene_ids=body.get("scene_ids") if isinstance(body.get("scene_ids"), list) else None,
                    progress_cb=cb,
                    stop_event=stop_ev,
                ),
                task_type="scene_summaries",
                project_id=proj.id,
                project=proj,
                title=f"生成章节摘要 · {pname}",
                exclusive=True,
            )
        except TaskConflictError as e:
            handler._send_json(409, {"error": str(e)})
            return True
        handler._send_json(200, {"task_id": tid})
        return True

    if action == "proofread":
        st = load_settings_fn()
        base_cfg = build_translate_cfg(proj, body, st)
        pr_cfg = resolve_role_cfg(base_cfg, st, "proofread")
        if pr_cfg["engine"] != "google" and pr_cfg["protocol"] != "ollama" and not pr_cfg["api_key"]:
            handler._send_json(400, {"error": "请先在「大模型配置」中填写 API Key，或切换为本地 Ollama"})
            return True
        pname = proj.meta.get("name") or proj.id
        try:
            tid = start_bg_task(
                lambda cb, stop_ev: proofread_project(
                    proj,
                    pr_cfg,
                    scope_scenes=body.get("scope_scenes") if isinstance(body.get("scope_scenes"), list) else None,
                    only_issues=bool(body.get("only_issues", False)),
                    respect_locked=bool(body.get("respect_locked", True)),
                    batch_size=int(body.get("batch_size") or pr_cfg.get("batch_size") or 20),
                    progress_cb=cb,
                    stop_event=stop_ev,
                ),
                task_type="proofread",
                project_id=proj.id,
                project=proj,
                title=f"独立审校润色 · {pname}",
                exclusive=True,
            )
        except TaskConflictError as e:
            handler._send_json(409, {"error": str(e)})
            return True
        handler._send_json(200, {"task_id": tid})
        return True

    return False
