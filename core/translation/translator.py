"""上下文翻译管线（可供 CLI 与本地 Web 服务共用，支持实时进度回调）。"""
import json
import logging
import math
import os
import random
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed

from core.common import TOKEN_RE, detect_source_lang, google_translate, load_json, save_json, unique_source_texts, validate
from core.llm import NonRetryableHTTP, call_llm, call_llm_with_usage
from core.rules import apply_post_rules, apply_pre_rules, load_rules
from core.runtime_guard import (
    RUNTIME_CIRCUIT,
    RUNTIME_CONCURRENCY,
    RUNTIME_METRICS,
    build_numeric_template_pair,
    lookup_numeric_template,
    lookup_with_ws_normalization,
)
from core.translation_protocol import (
    JSON_OBJ_FALLBACK_RE,
    LANG_LABELS,
    REFUSAL_RE,
    SAKURA_SYSTEM_PROMPT,
    SYSTEM_PROMPT,
    XML_FALLBACK_INSTRUCTION,
    XML_TAG_ITEM_RE,
    Hints,
    build_system_prompt,
    classify_translation_failure,
    is_refusal_text,
    parse_json_array,
)
from core.runtime_translator import (
    _INFLIGHT_EVENTS,
    _INFLIGHT_LOCK,
    _RUNTIME_LOCK,
    retranslate_single_line as _rt_retranslate_single_line,
    translate_runtime_texts as _rt_translate_runtime_texts,
)

from .budget import BudgetGuard, RateLimitBackoff, record_actual_usage, resolve_model_pricing
from .name_enforcement import check_locked_names_in_line, format_name_conflict_feedback
from .name_locks import load_name_locks, name_conflicts_path
from .quality_presets import resolve_role_cfg
from .scene_summary import load_scene_summary_texts
from .translation_jobs import (
    _TranslationSession, _speaker_label, _split_branches, _is_short, build_jobs, build_retranslate_jobs,
)
from .translation_cache import TranslationCacheMixin
from .translation_worker import TranslationWorker


class Translator(TranslationWorker, TranslationCacheMixin):
    def __init__(self, proj, cfg, cache, hints, stop_event=None, polished_set=None, source_lang="en", rules=None, name_locks=None):
        self.proj, self.cfg, self.cache, self.hints = proj, cfg, cache, hints
        self.engine = (proj.meta.get("engine") or "").strip().lower() or None
        self.source_lang = (source_lang or cfg.get("source_lang") or "en").strip().lower()
        self.rules = rules if rules is not None else load_rules(proj)
        self.polish_all = bool(cfg.get("polish_all"))
        self.preserve_names_retranslate = bool(cfg.get("preserve_names_retranslate"))
        self.keep_old_style = bool(cfg.get("keep_old_style", False))
        self.name_locks = list(name_locks) if name_locks is not None else load_name_locks(proj)
        self.scene_summaries = load_scene_summary_texts(proj)
        self.ui_cfg = resolve_role_cfg(cfg, None, "ui")
        self.polished_set = polished_set if polished_set is not None else set()
        self.polished_path = os.path.join(proj.dir, "polished_keys.json")
        self.lock = threading.Lock()
        self.stop = stop_event or threading.Event()
        self.unsaved = self.batches = self.translated = 0
        self._dirty = {}
        self._dirty_ctx = []
        self.failed, self.google_used = {}, {}
        self.name_conflicts = []
        self.failure_stats = {}
        self.usage = {"prompt_tokens": 0, "completion_tokens": 0, "cached_tokens": 0}
        self.pricing = resolve_model_pricing(cfg)
        self.budget = BudgetGuard(self.pricing, float(cfg.get("budget_limit_cny") or 0.0), stop_event=self.stop)
        self.backoff = RateLimitBackoff(
            base_delay=float(cfg.get("rate_limit_base_delay") or 1.0),
            max_delay=float(cfg.get("rate_limit_max_delay") or 30.0),
            sleep_fn=cfg.get("_sleep_fn"),
        )
        cm = str(cfg.get("context_mode") or "window").strip().lower()
        self.context_mode = cm if cm in ("window", "hybrid", "multi_turn") else "window"
        self._sessions = {}

    def _get_session(self, session_key):
        with self.lock:
            sess = self._sessions.get(session_key)
            if sess is None:
                sess = _TranslationSession(
                    max_turns=int(self.cfg.get("session_max_turns") or 6),
                    max_chars=int(self.cfg.get("session_max_chars") or 12000),
                )
                self._sessions[session_key] = sess
            return sess

    def _record_usage(self, u):
        if isinstance(u, dict):
            with self.lock:
                for uk in ("prompt_tokens", "completion_tokens", "cached_tokens"):
                    self.usage[uk] += int(u.get(uk) or 0)
            self.budget.record_usage(u)

    def _record_failure_kind(self, kind: str):
        with self.lock:
            self.failure_stats[kind] = self.failure_stats.get(kind, 0) + 1

    def _slot(self):
        lim = self.cfg.get("limit", 0)
        with self.lock:
            if self.stop.is_set() or (lim and self.batches >= lim):
                return False
            self.batches += 1
            return True

    def _make_ctx_item(self, it, dst):
        ctx = it.get("_ctx")
        if not isinstance(ctx, dict):
            return None
        if not (ctx.get("speaker") or ctx.get("scene_id") or ctx.get("prev_src") or ctx.get("next_src")):
            return None
        return {
            "engine": self.engine or "",
            "source_lang": self.source_lang or "",
            "src": it["src"],
            "dst": dst,
            "speaker": ctx.get("speaker", ""),
            "scene_id": ctx.get("scene_id", ""),
            "prev_src": ctx.get("prev_src", ""),
            "next_src": ctx.get("next_src", ""),
        }

    def _translate_items(self, items, build_payload, session_key=None, batch_span=None, call_cfg=None):
        active_cfg = call_cfg or self.cfg
        pending, fb, reasons = list(items), {}, {}
        last_name_conflicts = {}
        dnt_map = {}
        has_locks = any(r.get("locked", True) for r in self.name_locks)
        for it in items:
            pre_txt, saved_dnt = apply_pre_rules(it["src"], self.rules, context=it.get("_ctx"))
            it["_pre_src"] = pre_txt
            if saved_dnt:
                dnt_map[it["key"]] = saved_dnt
        rounds = 0 if self.cfg.get("engine") == "google" else self.cfg.get("rounds", 3)
        use_xml_protocol = False
        use_session = (self.context_mode in ("hybrid", "multi_turn")) and (session_key is not None)
        sess = self._get_session(session_key) if use_session else None
        for rnd in range(rounds):
            if not pending or self.stop.is_set():
                break
            sz = max(1, math.ceil(len(pending) / (2 ** rnd)))
            nxt = []
            for k in range(0, len(pending), sz):
                if self.stop.is_set():
                    break
                chunk = pending[k:k + sz]
                req_err = None
                req_exc = None
                raw_out = ""
                user_content = json.dumps(build_payload({it["key"] for it in chunk}, fb), ensure_ascii=False, indent=1)
                sys_prompt = build_system_prompt(active_cfg, self.source_lang, has_locked_names=has_locks)
                if use_xml_protocol:
                    sys_prompt += XML_FALLBACK_INSTRUCTION
                try:
                    msgs = [{"role": "system", "content": sys_prompt}]
                    if sess is not None and rnd == 0 and len(chunk) == len(pending):
                        msgs.extend(sess.prepare_history(batch_span=batch_span))
                    msgs.append({"role": "user", "content": user_content})
                    raw_out, u = call_llm_with_usage(active_cfg, msgs)
                    self._record_usage(u)
                    got = parse_json_array(raw_out)
                except NonRetryableHTTP:
                    self._record_failure_kind("auth")
                    if sess is not None:
                        sess.reset()
                    raise
                except Exception as e:
                    req_exc = e
                    got, req_err = {}, f"请求/解析失败：{e}"[:200]
                ok, ok_ctx = {}, []
                chunk_had_refusal = False
                chunk_had_token_err = False
                for it in chunk:
                    key, src = it["key"], it["src"]
                    dst = got.get(key)
                    if dst is None:
                        reasons[key] = req_err or "模型漏返"
                        nxt.append(it)
                        continue
                    dst = apply_post_rules(dst, self.rules, dnt_map.get(key), context=it.get("_ctx"))
                    if src == src.strip():
                        dst = dst.strip()
                    if is_refusal_text(dst):
                        chunk_had_refusal = True
                        fb[key] = reasons[key] = "模型触发风控拒答"
                        nxt.append(it)
                        continue
                    err = validate(src, dst, engine=self.engine, source_lang=self.source_lang)
                    if err:
                        chunk_had_token_err = True
                        fb[key] = reasons[key] = err
                        nxt.append(it)
                        continue
                    n_confs = check_locked_names_in_line(
                        src, dst, self.name_locks, engine=self.engine, speaker=(it.get("_ctx") or {}).get("speaker", "")
                    ) if has_locks else []
                    if n_confs:
                        last_name_conflicts[key] = n_confs
                        fb[key] = reasons[key] = format_name_conflict_feedback(n_confs)
                        nxt.append(it)
                        continue
                    last_name_conflicts.pop(key, None)
                    ok[src] = dst
                    ci = self._make_ctx_item(it, dst)
                    if ci:
                        ok_ctx.append(ci)
                if ok:
                    self.commit(ok, ctx_items=ok_ctx)
                chunk_all_ok = (len(ok) == len(chunk)) and not req_exc
                if sess is not None and rnd == 0 and len(chunk) == len(pending):
                    if chunk_all_ok:
                        sess.record_turn(user_content, raw_out, batch_span=batch_span)
                    else:
                        sess.reset()
                if chunk_all_ok:
                    self.backoff.on_success()
                if not chunk_all_ok:
                    fkind = classify_translation_failure(
                        exc=req_exc, raw_out=raw_out, got=got,
                        has_refusal=chunk_had_refusal, has_token_err=chunk_had_token_err,
                    )
                    self._record_failure_kind(fkind)
                    if fkind == "format_error":
                        use_xml_protocol = True
                    elif fkind == "rate_limit":
                        self.backoff.wait(exc=req_exc, stop_event=self.stop)
                    elif fkind == "timeout_net":
                        time.sleep(min(2.0, 0.4 * (rnd + 1)))
            pending = nxt
        # 防风控备用模型双通道：主模型拒答或空返导致未完成时，自动切换备用模型（如 DeepSeek / 本地 Ollama / Sakura）
        fb_cfg = self.cfg.get("fallback_cfg")
        if pending and not self.stop.is_set() and isinstance(fb_cfg, dict) and (fb_cfg.get("api_key") or fb_cfg.get("protocol") == "ollama"):
            still_fb, fb_ok, fb_ctx = [], {}, []
            try:
                msgs_fb = [
                    {"role": "system", "content": build_system_prompt(fb_cfg, self.source_lang, has_locked_names=has_locks)},
                    {"role": "user", "content": json.dumps(build_payload({it["key"] for it in pending}, fb), ensure_ascii=False, indent=1)},
                ]
                from core.translation.prompt_registry import tracked_call, resolve_prompt_kind
                raw_fb, u_fb = tracked_call(self.proj, fb_cfg, msgs_fb, call_llm_with_usage,
                                             resolve_prompt_kind(fb_cfg), self.source_lang)
                self._record_usage(u_fb)
                got_fb = parse_json_array(raw_fb)
            except Exception as e:
                got_fb = {}
                sys.stderr.write(f"[NextTrans] fallback LLM failed: {e}\n")
            for it in pending:
                key, src = it["key"], it["src"]
                dst = got_fb.get(key)
                if dst is not None and not is_refusal_text(dst):
                    dst = apply_post_rules(dst, self.rules, dnt_map.get(key), context=it.get("_ctx"))
                    if src == src.strip():
                        dst = dst.strip()
                    if not validate(src, dst, engine=self.engine, source_lang=self.source_lang):
                        fb_confs = check_locked_names_in_line(
                            src, dst, self.name_locks, engine=self.engine, speaker=(it.get("_ctx") or {}).get("speaker", "")
                        ) if has_locks else []
                        if not fb_confs:
                            last_name_conflicts.pop(key, None)
                            fb_ok[src] = dst
                            ci = self._make_ctx_item(it, dst)
                            if ci:
                                fb_ctx.append(ci)
                            continue
                        last_name_conflicts[key] = fb_confs
                        reasons[key] = format_name_conflict_feedback(fb_confs)
                still_fb.append(it)
            if fb_ok:
                self.commit(fb_ok, source="llm_fallback", ctx_items=fb_ctx)
            pending = still_fb
        if pending and not self.stop.is_set() and self.cfg.get("google_fallback", True):
            still, g_ok, g_ctx = [], {}, []
            for it in pending:
                src, dst, g_err = it["src"], None, None
                pre_src = it.get("_pre_src", src)
                for _ in range(2):
                    try:
                        raw_g = google_translate(pre_src, engine=self.engine, source_lang=self.source_lang)
                        dst = apply_post_rules(raw_g, self.rules, dnt_map.get(it["key"]), context=it.get("_ctx"))
                        g_err = validate(src, dst, engine=self.engine, source_lang=self.source_lang)
                        if not g_err and has_locks:
                            g_confs = check_locked_names_in_line(
                                src, dst, self.name_locks, engine=self.engine, speaker=(it.get("_ctx") or {}).get("speaker", "")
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
                    ci = self._make_ctx_item(it, dst)
                    if ci:
                        g_ctx.append(ci)
                else:
                    reasons[it["key"]] = f"{reasons.get(it['key'], '失败')} | {g_err}"
                    still.append(it)
            if g_ok:
                self.commit(g_ok, source="google", ctx_items=g_ctx)
                with self.lock:
                    self.google_used.update(g_ok)
            pending = still
        if pending and not self.budget.paused:
            with self.lock:
                for it in pending:
                    self.failed[it["src"]] = reasons.get(it["key"], "未完成")
                    if it["key"] in last_name_conflicts:
                        self.name_conflicts.extend(last_name_conflicts[it["key"]])


_LOGGER = logging.getLogger("kotodeck.translator")


def translate_project(proj, cfg, progress_cb=None, stop_event=None):
    dc = load_json(proj.contexts_path, {"scenes": []})
    ui = load_json(proj.ui_path, {"items": []})
    cache = proj.load_cache()
    all_sources = unique_source_texts(dc, ui)
    hints = Hints(load_json(proj.glossary_path, []), load_json(proj.terms_path, {}))
    name_locks = load_name_locks(proj)
    polished_path = os.path.join(proj.dir, "polished_keys.json")
    polish_all = bool(cfg.get("polish_all"))
    preserve_retranslate = bool(cfg.get("preserve_names_retranslate"))
    is_retranslate = bool(cfg.get("retranslate"))
    if polish_all or preserve_retranslate:
        if cfg.get("reset_polish") and os.path.exists(polished_path):
            os.remove(polished_path)
        polished_set = set(load_json(polished_path, [])) | proj.get_locked_keys()
        jobs = build_jobs(dc, ui, cache, cfg, done_set=polished_set)
    else:
        polished_set = set()
        jobs = build_retranslate_jobs(cfg["retranslate"], cache, cfg) if is_retranslate else build_jobs(dc, ui, cache, cfg)
    total_items = sum(j["size"] for j in jobs)
    if is_retranslate:
        reused_count, skipped_base = 0, 0
    else:
        skip_ref = polished_set if (polish_all or preserve_retranslate) else cache
        reused_count = sum(1 for s in all_sources if s in skip_ref)
        skipped_base = max(0, len(all_sources) - reused_count - total_items)
    if progress_cb:
        progress_cb({"phase": "start", "total_jobs": len(jobs), "total_items": total_items, "done_jobs": 0, "translated": 0, "failed": 0})
    if not jobs:
        return {
            "translated": 0, "reused": reused_count, "failed": 0, "skipped": skipped_base,
            "total_items": 0, "google_fallback": 0, "cache_size": len(cache),
            "partial_failure": False, "all_failed": False, "cancelled": False,
        }

    src_lang = (cfg.get("source_lang") or proj.meta.get("source_lang") or "auto").strip().lower()
    if src_lang == "auto":
        samples = [e["text"] for sc in dc.get("scenes", [])[:8] for e in sc.get("entries", [])[:40]]
        samples += [x["text"] for x in ui.get("items", [])[:60]]
        src_lang = detect_source_lang(samples)
    rules = load_rules(proj)

    from core.translation.prompt_registry import append_prompt_run_record, build_run_provenance
    provenance = build_run_provenance(proj, cfg, source_lang=src_lang)

    tr = Translator(
        proj, cfg, cache, hints, stop_event=stop_event, polished_set=polished_set,
        source_lang=src_lang, rules=rules, name_locks=name_locks,
    )
    pool = ThreadPoolExecutor(max_workers=cfg.get("workers", 4))
    done = 0
    worker_errors = []
    try:
        futs = {pool.submit(tr.run, j): j for j in jobs}
        for fut in as_completed(futs):
            done += 1
            job = futs[fut]
            try:
                fut.result()
            except NonRetryableHTTP:
                tr.stop.set()
                raise
            except Exception as exc:
                label = job.get("label") or job.get("id") or f"job#{done}"
                _LOGGER.exception("Translation worker failed for %s: %s", label, exc)
                worker_errors.append({
                    "job": str(label),
                    "error": f"{type(exc).__name__}: {exc}",
                })
                for it in job.get("items") or []:
                    txt = it.get("text") if isinstance(it, dict) else None
                    if isinstance(txt, str) and txt and txt not in tr.cache:
                        tr.failed.setdefault(txt, f"worker_error: {type(exc).__name__}: {exc}")
            if progress_cb:
                progress_cb({"phase": "running", "total_jobs": len(jobs), "total_items": total_items,
                             "done_jobs": done, "translated": tr.translated, "failed": len(tr.failed),
                             "worker_errors": len(worker_errors),
                             "google_fallback": len(tr.google_used), "usage": dict(tr.usage),
                             "actual_cost_cny": tr.budget.actual_cost_cny, "budget_limit_cny": tr.budget.limit_cny})
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
        tr.save()
        if tr.google_used:
            gf = load_json(proj.google_path, {})
            gf.update(tr.google_used)
            save_json(proj.google_path, gf)
        if tr.failed:
            save_json(proj.failed_path, tr.failed)
        elif os.path.exists(proj.failed_path):
            os.remove(proj.failed_path)
        nc_path = name_conflicts_path(proj)
        if tr.name_conflicts:
            save_json(nc_path, {"conflicts": tr.name_conflicts})
        elif os.path.exists(nc_path):
            os.remove(nc_path)
    paused_by_budget = bool(tr.budget.paused)
    was_cancelled = bool(stop_event and stop_event.is_set()) and not paused_by_budget
    unprocessed = max(0, total_items - tr.translated - len(tr.failed))
    skipped_total = skipped_base + unprocessed
    all_failed = (tr.translated == 0) and (len(tr.failed) > 0 or bool(worker_errors))
    rec_info = record_actual_usage(
        proj, tr.usage, tr.pricing,
        run_kind="retranslate" if is_retranslate else "translate",
        translated=tr.translated, failed=len(tr.failed), paused_by_budget=paused_by_budget,
    )
    result_payload = {
        "translated": tr.translated, "reused": reused_count, "failed": len(tr.failed),
        "skipped": skipped_total, "total_items": total_items,
        "google_fallback": len(tr.google_used), "cache_size": len(tr.cache),
        "source_lang": src_lang, "usage": dict(tr.usage),
        "actual_cost_cny": rec_info["cost_cny"], "pricing": tr.pricing,
        "budget_limit_cny": tr.budget.limit_cny, "paused_by_budget": paused_by_budget,
        "pause_reason": tr.budget.pause_reason, "rate_limit_retries": tr.backoff.events_count,
        "worker_errors": worker_errors, "name_conflicts": list(tr.name_conflicts),
        "partial_failure": bool(worker_errors or tr.failed or tr.name_conflicts or paused_by_budget),
        "all_failed": all_failed, "cancelled": was_cancelled, "provenance": provenance,
    }
    append_prompt_run_record(
        proj,
        provenance,
        metrics={
            "translated": tr.translated,
            "failed": len(tr.failed),
            "google_fallback": len(tr.google_used),
            "usage": dict(tr.usage),
        },
    )
    return result_payload


def translate_runtime_texts(proj, texts, cfg, source="runtime", source_lang="auto"):
    """向后兼容门面：委托至 core.runtime_translator.translate_runtime_texts。"""
    return _rt_translate_runtime_texts(
        proj,
        texts,
        cfg,
        source=source,
        source_lang=source_lang,
        _call_llm=call_llm,
        _google_translate=google_translate,
        _circuit=RUNTIME_CIRCUIT,
        _concurrency=RUNTIME_CONCURRENCY,
        _metrics=RUNTIME_METRICS,
    )


def retranslate_single_line(proj, src, cfg, old_dst="", note=""):
    """向后兼容门面：委托至 core.runtime_translator.retranslate_single_line。"""
    return _rt_retranslate_single_line(
        proj, src, cfg, old_dst=old_dst, note=note, _call_llm=call_llm
    )
