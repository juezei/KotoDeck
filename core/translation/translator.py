"""上下文翻译管线（可供 CLI 与本地 Web 服务共用，支持实时进度回调）。"""
import json
import logging
import math
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

from core.common import (
    TOKEN_RE as TOKEN_RE,
    detect_source_lang,
    google_translate,
    load_json,
    unique_source_texts,
)
from core.library.runtime_sources import RuntimeConflict
from core.llm import NonRetryableHTTP, call_llm, call_llm_with_usage
from core.rules import load_rules
from core.runtime_guard import (
    RUNTIME_CIRCUIT,
    RUNTIME_CONCURRENCY,
    RUNTIME_METRICS,
    build_numeric_template_pair as build_numeric_template_pair,
    lookup_numeric_template as lookup_numeric_template,
    lookup_with_ws_normalization as lookup_with_ws_normalization,
)
from core.translation_protocol import (
    JSON_OBJ_FALLBACK_RE as JSON_OBJ_FALLBACK_RE,
    LANG_LABELS as LANG_LABELS,
    REFUSAL_RE as REFUSAL_RE,
    SAKURA_SYSTEM_PROMPT as SAKURA_SYSTEM_PROMPT,
    SYSTEM_PROMPT as SYSTEM_PROMPT,
    XML_FALLBACK_INSTRUCTION,
    XML_TAG_ITEM_RE as XML_TAG_ITEM_RE,
    Hints,
    build_system_prompt,
    classify_translation_failure,
    is_refusal_text,
    parse_json_array,
)
from core.runtime_translator import (
    _INFLIGHT_EVENTS as _INFLIGHT_EVENTS,
    _INFLIGHT_LOCK as _INFLIGHT_LOCK,
    _RUNTIME_LOCK as _RUNTIME_LOCK,
    retranslate_single_line as _rt_retranslate_single_line,
    translate_runtime_texts as _rt_translate_runtime_texts,
)
from .batch_fallbacks import run_fallback_llm_batch, run_google_fallback_batch
from .budget import BudgetGuard, RateLimitBackoff, record_actual_usage, resolve_model_pricing
from .name_enforcement import check_locked_names_in_line, format_name_conflict_feedback
from .name_locks import load_name_locks
from .translation_scope import checked_scope, snapshot
from .comparison import translation_inputs
from .quality_presets import resolve_role_cfg
from .scene_summary import load_scene_summary_texts
from .token_protection import finish_line, prepare_line, protect_references
from .translation_jobs import (
    _TranslationSession,
    _is_short as _is_short,
    _speaker_label as _speaker_label,
    _split_branches as _split_branches,
    build_jobs,
    build_retranslate_jobs,
    job_sources,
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
        self.completed = set()
        self.failed, self.google_used = {}, {}
        self.name_conflicts = []
        self.failure_stats = {}
        self.usage = {"prompt_tokens": 0, "completion_tokens": 0, "cached_tokens": 0}
        self.pricing = resolve_model_pricing(cfg)
        self.budget = BudgetGuard(self.pricing, float(cfg.get("budget_limit_cny") or 0.0))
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

    @property
    def stopped(self):
        return self.stop.is_set() or self.budget.paused

    def _record_usage(self, u, call_cfg):
        if isinstance(u, dict):
            with self.lock:
                self.budget.record_usage(u, resolve_model_pricing(call_cfg))
                self.usage = dict(self.budget.usage)
                if '_attempt' in self.cfg:
                    self.cfg['_attempt'].update(usage=self.usage, actual_cost_cny=self.budget.actual_cost_cny)

    def _record_failure_kind(self, kind: str):
        with self.lock:
            self.failure_stats[kind] = self.failure_stats.get(kind, 0) + 1

    def _slot(self):
        lim = self.cfg.get("limit", 0)
        with self.lock:
            if self.stopped or (lim and self.batches >= lim):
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
            saved_dnt = prepare_line(it, self.engine, self.rules)
            if saved_dnt:
                dnt_map[it["key"]] = saved_dnt
        rounds = 0 if self.cfg.get("engine") == "google" else self.cfg.get("rounds", 3)
        use_xml_protocol = False
        use_session = (self.context_mode in ("hybrid", "multi_turn")) and (session_key is not None)
        sess = self._get_session(session_key) if use_session else None
        for rnd in range(rounds):
            if not pending or self.stopped:
                break
            sz = max(1, math.ceil(len(pending) / (2 ** rnd)))
            nxt = []
            for k in range(0, len(pending), sz):
                if self.stopped:
                    break
                chunk = self.pending_for_dispatch(pending[k:k + sz])
                if not chunk:
                    continue
                req_err = None
                req_exc = None
                raw_out = ""
                payload = build_payload({it["key"] for it in chunk}, fb)
                user_content = json.dumps(protect_references(payload, self.engine), ensure_ascii=False, indent=1)
                sys_prompt = build_system_prompt(active_cfg, self.source_lang, has_locked_names=has_locks)
                if use_xml_protocol:
                    sys_prompt += XML_FALLBACK_INSTRUCTION
                try:
                    msgs = [{"role": "system", "content": sys_prompt}]
                    if sess is not None and rnd == 0 and len(chunk) == len(pending):
                        msgs.extend(sess.prepare_history(batch_span=batch_span))
                    msgs.append({"role": "user", "content": user_content})
                    raw_out, u = call_llm_with_usage(active_cfg, msgs)
                    self._record_usage(u, active_cfg)
                    got = parse_json_array(raw_out)
                except NonRetryableHTTP as exc:
                    self.stop.set()
                    self.record_worker_failure((it['src'] for it in chunk), exc)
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
                    dst, err = finish_line(it, dst, self.rules, dnt_map.get(key), self.engine, self.source_lang)
                    if is_refusal_text(dst):
                        chunk_had_refusal = True
                        fb[key] = reasons[key] = "模型触发风控拒答"
                        nxt.append(it)
                        continue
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
        pending = run_fallback_llm_batch(
            self,
            pending,
            build_payload,
            fb,
            dnt_map,
            reasons,
            last_name_conflicts,
            has_locks=has_locks,
            call_llm_fn=call_llm_with_usage,
        )
        pending = run_google_fallback_batch(
            self,
            pending,
            dnt_map,
            reasons,
            last_name_conflicts,
            has_locks=has_locks,
            google_translate_fn=google_translate,
        )
        if pending and not self.stopped:
            pending = self.pending_for_dispatch(pending)
            with self.lock:
                for it in pending:
                    self.failed[it["src"]] = reasons.get(it["key"], "未完成")
                    if it["key"] in last_name_conflicts:
                        self.name_conflicts.extend(last_name_conflicts[it["key"]])


_LOGGER = logging.getLogger("kotodeck.translator")


def translate_project(proj, cfg, progress_cb=None, stop_event=None):
    runtime_installation = cfg.get("runtime_installation")
    with checked_scope(proj, cfg):
        if runtime_installation and not cfg.get('translation_snapshot'):
            cfg = dict(cfg, translation_snapshot=snapshot(proj))
        if runtime_installation or cfg.get("translation_snapshot"):
            proj._bind_extraction_files(proj.meta)
        dc = load_json(proj.contexts_path, {"scenes": []})
        ui = load_json(proj.ui_path, {"items": []})
    wolf_language = None
    if dc.get("engine") == "Wolf RPG Editor":
        from core.library.wolf_extraction import retained_extraction, translation_ui
        if hasattr(proj, "extraction_info") and retained_extraction(proj):
            raise ValueError("已保留上次成功的 Wolf 原文，请重新选择来源并提取后再翻译")
        ui = translation_ui(ui)
        wolf_language = dc.get("stats", {}).get("effective_language")
    all_sources = unique_source_texts(dc, ui)
    cache, all_sources = translation_inputs(proj, dc, ui, all_sources, cfg)
    if cfg.get('translation_scope') in ('added', 'changed'):
        cfg = dict(cfg, scope_sources=all_sources)
    if runtime_installation:
        selected = set(cfg.get('scope_sources') or [])
        if not selected or not selected.issubset(all_sources):
            raise RuntimeConflict('所选原文已变更，请刷新')
        all_sources = selected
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
        skip_set = set(cache).union(cfg['scope_completed']) if cfg.get('scope_completed') else cache
        if is_retranslate:
            jobs = build_retranslate_jobs(cfg["retranslate"], cache, cfg)
        else:
            jobs = build_jobs(dc, ui, cache, cfg, done_set=skip_set)
        retry_failed = is_retranslate and os.fspath(cfg['retranslate']) == proj.failed_path
        if is_retranslate and (retry_failed or runtime_installation or dc.get("engine") == "Wolf RPG Editor"):
            # 旧失败清单可能来自另一种语言或另一个安装。
            current = set(all_sources)
            if retry_failed:
                current.difference_update(cache)
                current.difference_update(proj.get_locked_keys())
            for job in jobs:
                job["items"] = [item for item in job["items"] if item["src"] in current]
                job["size"] = len(job["items"])
            jobs = [job for job in jobs if job["size"]]
    total_items = sum(j["size"] for j in jobs)
    if '_attempt' in cfg:
        cfg['_attempt'].update(total_items=total_items, translated=0)
    if is_retranslate:
        reused_count, skipped_base = 0, 0
    else:
        skip_ref = polished_set if (polish_all or preserve_retranslate) else skip_set
        reused_count = sum(1 for s in all_sources if s in skip_ref)
        skipped_base = max(0, len(all_sources) - reused_count - total_items)
    if progress_cb:
        progress_cb({"phase": "start", "total_jobs": len(jobs), "total_items": total_items, "done_jobs": 0, "translated": 0, "failed": 0})
    if not jobs:
        return {
            "translated": 0, "reused": reused_count, "failed": 0, "skipped": skipped_base,
            "total_items": 0, "google_fallback": 0, "cache_size": len(cache),
            "partial_failure": False, "all_failed": False, "cancelled": False,
            "usage": {"prompt_tokens": 0, "completion_tokens": 0, "cached_tokens": 0},
            "actual_cost_cny": 0.0, "budget_limit_cny": cfg.get('budget_limit_cny', 0),
        }

    src_lang = (cfg.get("source_lang") or proj.meta.get("source_lang") or "auto").strip().lower()
    if src_lang == "auto" and wolf_language in ("ja", "en", "ko"):
        src_lang = wolf_language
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
    fatal_error = None
    try:
        futs = {pool.submit(tr.run, j): j for j in jobs}
        for fut in as_completed(futs):
            job = futs[fut]
            ran = True
            try:
                ran = fut.result()
            except NonRetryableHTTP as exc:
                # Drain the other in-flight workers so a concurrent exception retains its targets too.
                tr.stop.set()
                fatal_error = fatal_error or exc
                continue
            except RuntimeConflict:
                tr.stop.set()
                raise
            except Exception as exc:
                tr.record_worker_failure(job_sources(job), exc)
                label = job.get("label") or job.get("id") or f"job#{done + 1}"
                _LOGGER.exception("Translation worker failed for %s: %s", label, exc)
                worker_errors.append({
                    "job": str(label),
                    "error": f"{type(exc).__name__}: {exc}",
                })
            if ran is not False:
                done += 1
                if progress_cb:
                    progress_cb({"phase": "paused_budget" if tr.budget.paused else "running",
                                 "total_jobs": len(jobs), "total_items": total_items,
                                 "done_jobs": done, "translated": tr.translated, "failed": len(tr.failed),
                                 "worker_errors": len(worker_errors),
                                 "google_fallback": len(tr.google_used), "usage": dict(tr.usage),
                                 "actual_cost_cny": tr.budget.actual_cost_cny, "budget_limit_cny": tr.budget.limit_cny})
        if fatal_error:
            raise fatal_error
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
        with checked_scope(proj, cfg):
            tr.save_outcome()
            paused_by_budget = tr.budget.paused and tr.translated + len(tr.failed) < total_items
            rec_info = record_actual_usage(
                proj, tr.usage, tr.pricing, actual_cost_cny=tr.budget.actual_cost_cny,
                run_kind="retranslate" if is_retranslate or cfg.get('_retry_failed_only') else "translate",
                translated=tr.translated, failed=len(tr.failed), paused_by_budget=paused_by_budget,
            )
    was_cancelled = bool(stop_event and stop_event.is_set()) and not paused_by_budget
    if progress_cb:
        progress_cb({
            "phase": "paused_budget" if paused_by_budget else ("cancelled" if was_cancelled else "done"),
            "total_jobs": len(jobs), "total_items": total_items,
            "done_jobs": done, "translated": tr.translated, "failed": len(tr.failed),
            "worker_errors": len(worker_errors), "google_fallback": len(tr.google_used),
            "usage": dict(tr.usage), "actual_cost_cny": tr.budget.actual_cost_cny,
            "budget_limit_cny": tr.budget.limit_cny,
        })
    unprocessed = max(0, total_items - tr.translated - len(tr.failed))
    skipped_total = skipped_base + unprocessed
    all_failed = (tr.translated == 0) and (len(tr.failed) > 0 or bool(worker_errors))
    result_payload = {
        "translated": tr.translated, "reused": reused_count, "failed": len(tr.failed),
        "skipped": skipped_total, "total_items": total_items,
        "google_fallback": len(tr.google_used), "cache_size": len(tr.cache),
        "source_lang": src_lang, "usage": dict(tr.usage),
        "actual_cost_cny": rec_info["cost_cny"], "pricing": tr.pricing,
        "budget_limit_cny": tr.budget.limit_cny, "paused_by_budget": paused_by_budget,
        "pause_reason": tr.budget.pause_reason if paused_by_budget else '', "rate_limit_retries": tr.backoff.events_count,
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


def translate_runtime_texts(proj, texts, cfg, source="runtime", source_lang="auto", *,
                            cache_only=False, _cache_write_guard=None):
    """向后兼容门面：委托至 core.runtime_translator.translate_runtime_texts。"""
    return _rt_translate_runtime_texts(
        proj,
        texts,
        cfg,
        source=source,
        source_lang=source_lang,
        cache_only=cache_only,
        _call_llm=call_llm,
        _google_translate=google_translate,
        _circuit=RUNTIME_CIRCUIT,
        _concurrency=RUNTIME_CONCURRENCY,
        _metrics=RUNTIME_METRICS,
        _cache_write_guard=_cache_write_guard,
    )


def retranslate_single_line(proj, src, cfg, old_dst="", note=""):
    """向后兼容门面：委托至 core.runtime_translator.retranslate_single_line。"""
    return _rt_retranslate_single_line(
        proj, src, cfg, old_dst=old_dst, note=note, _call_llm=call_llm
    )
