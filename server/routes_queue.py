"""B2 持久化翻译队列与重启续传路由模块。"""
import urllib.parse

from adapters import get_adapter
from core.library.runtime_sources import RuntimeConflict, runtime_selection
from core.pipeline import run_auto_pipeline
from core.project import Project
from core.translation.task_queue import DEFAULT_TASK_QUEUE
from core.translator import translate_project
from server.settings_store import resolve_secret as _resolve_secret
from server.tasks import TaskConflictError, start_bg_task
from core.library.project_lifecycle import project_write_activity


def build_translate_cfg(proj: Project, body: dict, st: dict) -> dict:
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
        "style_preset": body.get("style_preset") or st.get("style_preset", "default"),
        "role_profile_ids": body.get("role_profile_ids") if isinstance(body.get("role_profile_ids"), dict) else (st.get("role_profile_ids") if isinstance(st.get("role_profile_ids"), dict) else {}),
        "output_format": body.get("output_format") or st.get("output_format", "json"),
        "max_batch_chars": int(body.get("max_batch_chars") or st.get("max_batch_chars", 2200)),
        "context_mode": body.get("context_mode") or st.get("context_mode", "window"),
        "polish_all": bool(body.get("polish_all", False)),
        "reset_polish": bool(body.get("reset_polish", False)),
        "google_fallback": True,
        "budget_limit_cny": max(0.0, float(body.get("budget_limit_cny") if body.get("budget_limit_cny") is not None else st.get("budget_limit_cny", 0.0))),
        "price_input_per_m": body.get("price_input_per_m") if "price_input_per_m" in body else st.get("price_input_per_m"),
        "price_output_per_m": body.get("price_output_per_m") if "price_output_per_m" in body else st.get("price_output_per_m"),
        "price_cached_per_m": body.get("price_cached_per_m") if "price_cached_per_m" in body else st.get("price_cached_per_m"),
        "model_pricing": st.get("model_pricing") if isinstance(st.get("model_pricing"), dict) else {},
    }
    fb_pid = (body.get("fallback_profile_id") or st.get("fallback_profile_id") or "").strip()
    if fb_pid:
        fb_p = next((x for x in (st.get("llm_profiles") or []) if x.get("id") == fb_pid), None)
        if fb_p:
            cfg["fallback_cfg"] = dict(fb_p)
    from core.translation.quality_presets import resolve_role_cfg
    ui_pid = str((cfg.get("role_profile_ids") or {}).get("ui") or "").strip()
    if ui_pid:
        cfg["role_cfgs"] = {"ui": resolve_role_cfg(cfg, st, "ui")}
    return cfg


def _extract_tr_metrics(res) -> tuple[bool, str, float, dict]:
    if not isinstance(res, dict):
        return False, "", 0.0, {}
    tr = (res.get("stages") or {}).get("translate") if isinstance(res.get("stages"), dict) else res
    if not isinstance(tr, dict):
        tr = res
    paused = bool(res.get("paused_by_budget") or tr.get("paused_by_budget"))
    reason = str(res.get("pause_reason") or tr.get("pause_reason") or "")
    cost = float(res.get("actual_cost_cny") or tr.get("actual_cost_cny") or 0.0)
    usage = dict(tr.get("usage") or {})
    return paused, reason, cost, usage


def start_queued_translation(
    proj: Project,
    action: str,
    body: dict,
    cfg: dict,
    st: dict,
    *,
    title: str,
    queue_store=None,
    existing_queue_id: str = "",
) -> tuple[str, str]:
    """启动翻译/全自动任务并同步写入持久化队列，支持预算暂停与重启续传。"""
    qstore = queue_store or DEFAULT_TASK_QUEUE
    ad = get_adapter(proj.meta.get("engine", "renpy"))
    gdir = proj.meta.get("game_dir", "")
    budget_limit = float(cfg.get("budget_limit_cny") or 0.0)
    selection = None
    if action == 'translate' and 'runtime_selection' in body:
        selection = body['runtime_selection']
        if not isinstance(selection, dict) or selection.get('confirmed') is not True:
            raise ValueError('送译运行期原文需要明确确认')
        texts = runtime_selection(proj, selection, require_observed=not existing_queue_id)
        selection = {**selection, 'texts': texts}
        body = {**body, 'runtime_selection': selection}

    if existing_queue_id:
        qid = existing_queue_id
        qstore.update(qid, status="running", budget_limit_cny=budget_limit, pause_reason="", error="", payload=body)
    else:
        qitem = qstore.enqueue(
            project_id=proj.id,
            action=action,
            title=title,
            payload=body,
            status="running",
            budget_limit_cny=budget_limit,
        )
        qid = qitem["id"]

    def _wrapped(cb, stop_ev):
        try:
            if action == "auto-pipeline":
                res = run_auto_pipeline(
                    proj, cfg, adapter=ad, game_dir=gdir,
                    force_extract=bool(body.get("force_extract", False)),
                    auto_profiles=bool(body.get("auto_profiles", True)),
                    auto_terms=bool(body.get("auto_terms", True)),
                    auto_mount=bool(body.get("auto_mount", True)),
                    mount_on_partial_failure=bool(body.get("mount_on_partial_failure", True)),
                    auto_font=bool(body.get("auto_font", st.get("auto_font", True))),
                    capture_missed=bool(body.get("capture_missed", st.get("capture_missed", True))),
                    progress_cb=cb, stop_event=stop_ev,
                )
            else:
                run_cfg = dict(cfg)
                if selection is not None:
                    run_cfg.update(scope_sources=runtime_selection(proj, selection, require_observed=False),
                                   runtime_installation=selection['installation'],
                                   polish_all=False, reset_polish=False)
                if action == "retranslate":
                    src_kind = body.get("source") or "qa"
                    run_cfg["retranslate"] = (
                        proj.failed_path if src_kind == "failed"
                        else (proj.google_path if src_kind == "google" else proj.qa_path)
                    )
                    run_cfg["category"] = body.get("category", "")
                res = translate_project(proj, run_cfg, progress_cb=cb, stop_event=stop_ev)

            paused, reason, cost, usage = _extract_tr_metrics(res)
            if paused:
                qstore.update(
                    qid, status="paused_budget", pause_reason=reason,
                    actual_cost_cny=cost, actual_usage=usage,
                )
            elif stop_ev.is_set():
                qstore.update(
                    qid, status="cancelled", pause_reason="用户已取消",
                    actual_cost_cny=cost, actual_usage=usage,
                )
            else:
                qstore.update(
                    qid, status="done", pause_reason="",
                    actual_cost_cny=cost, actual_usage=usage,
                )
            if isinstance(res, dict):
                res["queue_id"] = qid
            return res
        except Exception as exc:
            qstore.update(qid, status="error", error=str(exc)[:240])
            raise

    try:
        tid = start_bg_task(
            _wrapped,
            task_type="translate",
            project_id=proj.id,
            project=proj,
            title=title,
            exclusive=True,
        )
    except Exception:
        qstore.update(qid, status="interrupted", pause_reason="任务启动冲突，可稍后续传")
        raise

    qstore.update(qid, task_id=tid)
    return tid, qid


def handle_queue_get(handler, path: str, qs: str, *, queue_store=None) -> bool:
    if path == "/api/queue":
        qstore = queue_store or DEFAULT_TASK_QUEUE
        params = urllib.parse.parse_qs(qs)
        pid = (params.get("project_id") or [""])[0].strip()
        inc = (params.get("include_finished") or ["0"])[0].strip().lower() in ("1", "true", "yes")
        handler._send_json(200, {"items": qstore.list_items(project_id=pid, include_finished=inc)})
        return True
    return False


def handle_queue_post(handler, path: str, body: dict, *, load_settings_fn, queue_store=None) -> bool:
    qstore = queue_store or DEFAULT_TASK_QUEUE
    if path == "/api/queue/remove":
        qid = str(body.get("queue_id") or "").strip()
        if not qid:
            handler._send_json(400, {"error": "缺少 queue_id"})
            return True
        ok = qstore.remove(qid)
        handler._send_json(200, {"ok": ok, "queue_id": qid})
        return True

    if path == "/api/queue/resume":
        qid = str(body.get("queue_id") or "").strip()
        item = qstore.get(qid)
        if not item:
            handler._send_json(404, {"error": f"未找到队列任务：{qid}"})
            return True
        proj = Project(item["project_id"], must_exist=True)
        st = load_settings_fn()
        merged_body = dict(item.get("payload") or {})
        if "budget_limit_cny" in body and body.get("budget_limit_cny") is not None:
            merged_body["budget_limit_cny"] = float(body["budget_limit_cny"])
        cfg = build_translate_cfg(proj, merged_body, st)
        if cfg["engine"] != "google" and cfg["protocol"] != "ollama" and not cfg["api_key"]:
            handler._send_json(400, {"error": "请先在「大模型配置」中填写 API Key，或切换为本地 Ollama / 免费 Google 模式"})
            return True
        try:
            with project_write_activity(proj):
                if not qstore.get(qid):
                    handler._send_json(404, {"error": f"未找到队列任务：{qid}"})
                    return True
                tid, _ = start_queued_translation(
                    proj, item["action"], merged_body, cfg, st,
                    title=f"续传 · {item.get('title') or item['action']}",
                    queue_store=qstore,
                    existing_queue_id=qid,
                )
        except (TaskConflictError, RuntimeConflict) as e:
            handler._send_json(409, {"error": str(e)})
            return True
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
            return True
        handler._send_json(200, {"task_id": tid, "queue_id": qid})
        return True

    return False
