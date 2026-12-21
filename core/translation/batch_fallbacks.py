"""批次翻译的备用 LLM 双通道重试与 Google 翻译兜底逻辑。"""
from __future__ import annotations

import json
import sys
import time

from core.common import validate
from core.rules import apply_post_rules
from core.translation_protocol import build_system_prompt, is_refusal_text, parse_json_array

from .name_enforcement import check_locked_names_in_line, format_name_conflict_feedback


def run_fallback_llm_batch(
    tr,
    pending: list[dict],
    build_payload,
    fb: dict,
    dnt_map: dict,
    reasons: dict,
    last_name_conflicts: dict,
    *,
    has_locks: bool,
    call_llm_fn,
) -> list[dict]:
    """主模型风控拒答或空返导致剩余条目未完成时，切换备用 LLM 通道再尝试一次。"""
    fb_cfg = tr.cfg.get("fallback_cfg")
    if not (
        pending
        and not tr.stop.is_set()
        and isinstance(fb_cfg, dict)
        and (fb_cfg.get("api_key") or fb_cfg.get("protocol") == "ollama")
    ):
        return pending

    still_fb, fb_ok, fb_ctx = [], {}, []
    try:
        msgs_fb = [
            {"role": "system", "content": build_system_prompt(fb_cfg, tr.source_lang, has_locked_names=has_locks)},
            {"role": "user", "content": json.dumps(build_payload({it["key"] for it in pending}, fb), ensure_ascii=False, indent=1)},
        ]
        from core.translation.prompt_registry import resolve_prompt_kind, tracked_call

        raw_fb, u_fb = tracked_call(
            tr.proj,
            fb_cfg,
            msgs_fb,
            call_llm_fn,
            resolve_prompt_kind(fb_cfg),
            tr.source_lang,
        )
        tr._record_usage(u_fb)
        got_fb = parse_json_array(raw_fb)
    except Exception as e:
        got_fb = {}
        sys.stderr.write(f"[NextTrans] fallback LLM failed: {e}\n")

    for it in pending:
        key, src = it["key"], it["src"]
        dst = got_fb.get(key)
        if dst is not None and not is_refusal_text(dst):
            dst = apply_post_rules(dst, tr.rules, dnt_map.get(key), context=it.get("_ctx"))
            if src == src.strip():
                dst = dst.strip()
            if not validate(src, dst, engine=tr.engine, source_lang=tr.source_lang):
                fb_confs = (
                    check_locked_names_in_line(
                        src, dst, tr.name_locks, engine=tr.engine, speaker=(it.get("_ctx") or {}).get("speaker", "")
                    )
                    if has_locks
                    else []
                )
                if not fb_confs:
                    last_name_conflicts.pop(key, None)
                    fb_ok[src] = dst
                    ci = tr._make_ctx_item(it, dst)
                    if ci:
                        fb_ctx.append(ci)
                    continue
                last_name_conflicts[key] = fb_confs
                reasons[key] = format_name_conflict_feedback(fb_confs)
        still_fb.append(it)

    if fb_ok:
        tr.commit(fb_ok, source="llm_fallback", ctx_items=fb_ctx)
    return still_fb


def run_google_fallback_batch(
    tr,
    pending: list[dict],
    dnt_map: dict,
    reasons: dict,
    last_name_conflicts: dict,
    *,
    has_locks: bool,
    google_translate_fn,
) -> list[dict]:
    """当开启 google_fallback 时，对多轮 LLM 仍未通过校验的残留句子逐句兜底。"""
    if not (pending and not tr.stop.is_set() and tr.cfg.get("google_fallback", True)):
        return pending

    still, g_ok, g_ctx = [], {}, []
    for it in pending:
        src, dst, g_err = it["src"], None, None
        pre_src = it.get("_pre_src", src)
        for _ in range(2):
            try:
                raw_g = google_translate_fn(pre_src, engine=tr.engine, source_lang=tr.source_lang)
                dst = apply_post_rules(raw_g, tr.rules, dnt_map.get(it["key"]), context=it.get("_ctx"))
                g_err = validate(src, dst, engine=tr.engine, source_lang=tr.source_lang)
                if not g_err and has_locks:
                    g_confs = check_locked_names_in_line(
                        src, dst, tr.name_locks, engine=tr.engine, speaker=(it.get("_ctx") or {}).get("speaker", "")
                    )
                    if g_confs:
                        last_name_conflicts[it["key"]] = g_confs
                        g_err = format_name_conflict_feedback(g_confs)
                if not g_err:
                    last_name_conflicts.pop(it["key"], None)
                    break
            except Exception as e:
                g_err = f"Google 兜底失败：{e}"[:120]
                time.sleep(1)
        if dst is not None and not g_err:
            g_ok[src] = dst
            ci = tr._make_ctx_item(it, dst)
            if ci:
                g_ctx.append(ci)
        else:
            reasons[it["key"]] = f"{reasons.get(it['key'], '失败')} | {g_err}"
            still.append(it)

    if g_ok:
        tr.commit(g_ok, source="google", ctx_items=g_ctx)
        with tr.lock:
            tr.google_used.update(g_ok)
    return still
