"""B0 习惯译名锁定、候选提取与保留旧人名重译全文路由模块。"""
import os

from core.common import load_json
from core.project import Project
from core.translation.name_locks import (
    confirm_name_locks,
    extract_name_candidates,
    load_name_locks,
    name_conflicts_path,
    unlock_name_lock,
)
from core.translation.retranslate_preserve import (
    list_retranslate_snapshots,
    rollback_retranslate_snapshot,
    run_preserve_names_retranslate,
)
from server.settings_store import resolve_secret as _resolve_secret
from server.tasks import TaskConflictError, start_bg_task


def handle_project_name_locks_get(handler, proj: Project, sub: str, _qs: str) -> bool:
    if sub == "name-locks":
        nc_path = name_conflicts_path(proj)
        conflicts = load_json(nc_path, {}).get("conflicts", []) if os.path.isfile(nc_path) else []
        handler._send_json(200, {
            "locks": load_name_locks(proj),
            "conflicts": conflicts,
        })
        return True
    if sub == "retranslate-snapshots":
        handler._send_json(200, {"snapshots": list_retranslate_snapshots(proj)})
        return True
    return False


def _build_llm_cfg(proj: Project, body: dict, st: dict) -> dict:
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
        "google_fallback": bool(body.get("google_fallback", False)),
    }
    fb_pid = (body.get("fallback_profile_id") or st.get("fallback_profile_id") or "").strip()
    if fb_pid:
        fb_p = next((x for x in (st.get("llm_profiles") or []) if x.get("id") == fb_pid), None)
        if fb_p:
            cfg["fallback_cfg"] = dict(fb_p)
    return cfg


def handle_project_name_locks_post(handler, proj: Project, action: str, body: dict, *, load_settings_fn) -> bool:
    if action == "name-locks-extract":
        sp = (body.get("path") or "").strip()
        try:
            res = extract_name_candidates(proj, sp)
            handler._send_json(200, {"extraction": res})
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
        return True

    if action == "name-locks-confirm":
        items = body.get("items") if isinstance(body.get("items"), list) else []
        res = confirm_name_locks(proj, items, unlock=bool(body.get("unlock", False)))
        handler._send_json(200, {"result": res})
        return True

    if action == "name-locks-unlock":
        try:
            res = unlock_name_lock(
                proj,
                (body.get("src") or "").strip(),
                remove=bool(body.get("remove", False)),
            )
            handler._send_json(200, {"result": res})
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
        return True

    if action == "retranslate-rollback":
        try:
            res = rollback_retranslate_snapshot(
                proj,
                snapshot_id=(body.get("snapshot_id") or "").strip(),
                snapshot_path=(body.get("snapshot_path") or "").strip(),
            )
            handler._send_json(200, {"result": res, "project": proj.stats()})
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
        return True

    if action == "retranslate-preserve-names":
        st = load_settings_fn()
        cfg = _build_llm_cfg(proj, body, st)
        if cfg["engine"] != "google" and cfg["protocol"] != "ollama" and not cfg["api_key"]:
            handler._send_json(400, {"error": "请先在「大模型配置」中填写 API Key，或切换为本地 Ollama / 免费 Google 模式"})
            return True
        pname = proj.meta.get("name") or proj.id
        old_dict_path = (body.get("old_dict_path") or "").strip()
        keep_old_style = bool(body.get("keep_old_style", False))
        incremental = bool(body.get("incremental", False))
        reset_progress = bool(body.get("reset_progress", False))
        scope_scenes = body.get("scope_scenes") if isinstance(body.get("scope_scenes"), list) else None
        scope_sources = body.get("scope_sources") if isinstance(body.get("scope_sources"), list) else None
        try:
            tid = start_bg_task(
                lambda cb, stop_ev: run_preserve_names_retranslate(
                    proj,
                    cfg,
                    old_dict_path=old_dict_path,
                    keep_old_style=keep_old_style,
                    incremental=incremental,
                    scope_scenes=scope_scenes,
                    scope_sources=scope_sources,
                    reset_progress=reset_progress,
                    progress_cb=cb,
                    stop_event=stop_ev,
                ),
                task_type="translate",
                project_id=proj.id,
                project=proj,
                title=f"保留旧人名重译全文 · {pname}",
                exclusive=True,
            )
        except TaskConflictError as e:
            handler._send_json(409, {"error": str(e)})
            return True
        handler._send_json(200, {"task_id": tid})
        return True

    return False
