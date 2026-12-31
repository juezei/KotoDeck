"""B2 持久化翻译队列与重启续传路由模块。"""
import math
import urllib.parse

from core.library.runtime_sources import RuntimeConflict
from core.translation.translation_scope import queue_binding, require_queue_binding
from core.pipeline import run_auto_pipeline
from core.project import Project
from core.translation.task_queue import DEFAULT_TASK_QUEUE
from core.translator import translate_project
from server.settings_store import resolve_secret as _resolve_secret
from server.tasks import TaskConflictError, start_bg_task
from server.translation_retry import pipeline_guard, prepare_payload, retry_preview, scoped_config
from core.library.project_lifecycle import project_write_activity


def _budget_limit(limit):
    if isinstance(limit, bool):
        raise ValueError('预算必须是非负有限数字')
    try:
        limit = float(limit)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError('预算必须是非负有限数字') from exc
    if limit < 0 or not math.isfinite(limit):
        raise ValueError('预算必须是非负有限数字')
    return limit


def build_translate_cfg(proj: Project, body: dict, st: dict) -> dict:
    eng = body.get("engine") or st.get("engine", "llm")
    proto = body.get("protocol") or st.get("protocol", "openai")
    limit = body.get('budget_limit_cny')
    cfg = {
        "engine": eng,
        "protocol": proto,
        "api_base": body.get("api_base") or st.get("api_base", ""),
        "api_key": _resolve_secret(body.get("api_key"), st.get("api_key", "")) if "api_key" in body else st.get("api_key", ""),
        "model": body.get("model") or st.get("model", ""),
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
        "budget_limit_cny": _budget_limit(limit if limit is not None else st.get('budget_limit_cny') or 0),
        "price_input_per_m": body.get("price_input_per_m") if "price_input_per_m" in body else st.get("price_input_per_m"),
        "price_output_per_m": body.get("price_output_per_m") if "price_output_per_m" in body else st.get("price_output_per_m"),
        "price_cached_per_m": body.get("price_cached_per_m") if "price_cached_per_m" in body else st.get("price_cached_per_m"),
        "model_pricing": st.get("model_pricing") if isinstance(st.get("model_pricing"), dict) else {},
    }
    if 'translation_scope' in body:
        cfg['translation_scope'] = body['translation_scope']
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


def preview_failed_translation(proj, body, cfg):
    with proj.write_scope():
        return retry_preview(proj, body, cfg, DEFAULT_TASK_QUEUE)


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
    budget_limit = float(cfg.get("budget_limit_cny") or 0.0)
    with proj.write_scope():
        body = prepare_payload(proj, action, body, cfg, qstore, resume=bool(existing_queue_id))
    prior = qstore.get(existing_queue_id) if existing_queue_id else {}
    if existing_queue_id:
        qid = existing_queue_id
        if not prior or not qstore.update(qid, status="running", task_id="", budget_limit_cny=budget_limit,
                                          pause_reason="", error="", payload=body):
            raise RuntimeConflict('队列任务已移除，请刷新')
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

    def persist_snapshot():
        binding = queue_binding(dict(id=qid, project_id=proj.id, action=action, payload=body))
        qstore.update(qid, payload=body, scope_binding=binding)

    completed = set(prior.get('completed_sources') or [])
    attempt = {'budget_limit_cny': budget_limit}

    def totals(cost, usage):
        previous = prior.get('actual_usage') or {}
        return dict(actual_cost_cny=round((prior.get('actual_cost_cny') or 0) + cost, 4),
                    actual_usage={key: previous.get(key, 0) + usage.get(key, 0)
                                  for key in ('prompt_tokens', 'completion_tokens', 'cached_tokens')})

    def checkpoint(sources):
        completed.update(sources)
        qstore.update(qid, completed_sources=sorted(completed),
                      **totals(attempt.get('actual_cost_cny', 0), attempt.get('usage', {})))

    def _wrapped(cb, stop_ev):
        failed_sources = []
        run_cfg = dict(cfg, _failed_sources=failed_sources, _attempt=attempt)
        if body.get('selection_kind') or action == 'retranslate' or body.get('translation_scope') in ('full', 'changed'):
            run_cfg['_checkpoint_sources'] = checkpoint
            run_cfg['scope_completed'] = completed
        try:
            if action == "auto-pipeline":
                run_cfg['_pipeline_guard'] = guard
                res = run_auto_pipeline(
                    proj, run_cfg, adapter=ad, game_dir=gdir,
                    force_extract=not existing_queue_id and bool(body.get("force_extract", False)),
                    auto_profiles=bool(body.get("auto_profiles", True)),
                    auto_terms=bool(body.get("auto_terms", True)),
                    auto_mount=bool(body.get("auto_mount", True)),
                    mount_on_partial_failure=bool(body.get("mount_on_partial_failure", True)),
                    auto_font=bool(body.get("auto_font", st.get("auto_font", True))),
                    capture_missed=bool(body.get("capture_missed", st.get("capture_missed", True))),
                    progress_cb=cb, stop_event=stop_ev,
                )
            else:
                with proj.write_scope():
                    estimated = scoped_config(proj, body, run_cfg, completed)
                    if estimated is not None:
                        attempt['estimated'] = estimated
                        if completed:
                            checkpoint(())
                if action == "retranslate" and 'retry_selection' not in body:
                    src_kind = body.get("source") or "qa"
                    run_cfg['scope_completed'] = completed
                    run_cfg["retranslate"] = proj.google_path if src_kind == "google" else proj.qa_path
                    run_cfg["category"] = body.get("category", "")
                res = translate_project(proj, run_cfg, progress_cb=cb, stop_event=stop_ev)

                if estimated is not None:
                    res['estimated'] = estimated
            paused, reason, cost, usage = _extract_tr_metrics(res)
            if paused:
                status = 'paused_budget'
            elif stop_ev.is_set():
                status, reason = 'cancelled', '用户已取消'
            else:
                status = 'done'
            cumulative = totals(cost, usage)
            summary = ((res.get('stages') or {}).get('translate') or res) if isinstance(res, dict) else {}
            fields = ('estimated', 'actual_cost_cny', 'usage', 'reused', 'translated', 'skipped', 'failed',
                      'total_items', 'budget_limit_cny', 'paused_by_budget', 'worker_errors')
            report = {key: summary[key] for key in fields if key in summary}
            qstore.update(qid, status=status, pause_reason=reason, payload=body, failed_sources=failed_sources,
                          report=report, completed_sources=sorted(completed), **cumulative)
            if isinstance(res, dict):
                res.update(queue_id=qid, queue_cost_cny=cumulative['actual_cost_cny'], queue_usage=cumulative['actual_usage'])
            return res
        except Exception as exc:
            cumulative = totals(attempt.get('actual_cost_cny', 0), attempt.get('usage', {}))
            attempt['failed'] = len(failed_sources)
            qstore.update(qid, status="error", error=str(exc)[:240], failed_sources=failed_sources,
                          report=attempt, completed_sources=sorted(completed), **cumulative)
            exc.task_result = dict(attempt, queue_id=qid, queue_cost_cny=cumulative['actual_cost_cny'],
                                   queue_usage=cumulative['actual_usage'])
            raise

    try:
        if action == 'auto-pipeline':
            ad, gdir, guard = pipeline_guard(proj, body, persist_snapshot, resume=bool(existing_queue_id))
        tid = start_bg_task(
            _wrapped,
            task_type="translate",
            project_id=proj.id,
            project=proj,
            queue_id=qid,
            title=title,
            exclusive=True,
        )
    except Exception:
        if existing_queue_id:
            qstore.update(qid, **prior)
        else:
            qstore.remove(qid, failed_start=True)
        raise

    qstore.update(qid, task_id=tid)
    return tid, qid


def handle_queue_get(handler, path: str, qs: str, *, queue_store=None) -> bool:
    if path == "/api/queue":
        qstore = queue_store or DEFAULT_TASK_QUEUE
        params = urllib.parse.parse_qs(qs)
        pid = (params.get("project_id") or [""])[0].strip()
        inc = (params.get("include_finished") or ["0"])[0].strip().lower() in ("1", "true", "yes")
        items = qstore.list_items(project_id=pid, include_finished=inc)
        for item in items:
            item['failed_count'] = len(item.pop('failed_sources', None) or [])
            item.pop('completed_sources', None)
            item.pop('scope_binding', None)
            if params.get('summary') == ['1']:
                item.pop('payload', None)
        handler._send_json(200, {"items": items})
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
        qstore.recover_interrupted()
        item = qstore.get(qid)
        if not item:
            handler._send_json(404, {"error": f"未找到队列任务：{qid}"})
            return True
        proj = Project(item["project_id"], must_exist=True)
        st = load_settings_fn()
        try:
            require_queue_binding(item)
        except RuntimeConflict as exc:
            handler._send_json(409, {'error': str(exc)})
            return True
        merged_body = dict(item['payload'])
        limit = body.get('budget_limit_cny', item.get('budget_limit_cny', merged_body.get('budget_limit_cny', 0)))
        if type(limit) not in (int, float):
            handler._send_json(400, {'error': '预算必须是非负有限数字'})
            return True
        merged_body['budget_limit_cny'] = limit
        merged_body['reset_polish'] = False
        try:
            cfg = build_translate_cfg(proj, merged_body, st)
        except ValueError as exc:
            handler._send_json(400, {'error': str(exc)})
            return True
        if cfg["engine"] != "google" and cfg["protocol"] != "ollama" and not cfg["api_key"]:
            handler._send_json(400, {"error": "请先在「大模型配置」中填写 API Key，或切换为本地 Ollama / 免费 Google 模式"})
            return True
        try:
            with project_write_activity(proj), proj.write_scope():
                if qstore.get(qid) != item or item.get('status') not in ('paused_budget', 'interrupted', 'queued'):
                    raise RuntimeConflict('队列状态已变化，请刷新后重试')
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
