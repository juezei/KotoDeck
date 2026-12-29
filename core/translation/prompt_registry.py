"""Prompt versioning, provenance metadata, and offline quality evaluation harness (F10)."""
from __future__ import annotations

from contextlib import nullcontext
import hashlib
import logging
import threading
import json
import os
import time
from typing import Any

from core.common import load_json, save_json, unique_source_texts
from core.library.project_lifecycle import ProjectConflict
from core.translation.qa import run_qa
from core.translation.token_protection import call_with_protection
from core.translation.translation_protocol import (
    SAKURA_SYSTEM_PROMPT,
    SYSTEM_PROMPT,
    build_system_prompt,
)

PROMPT_VERSIONS: dict[str, dict[str, str]] = {
    "translate": {
        "version": "1.2.0",
        "description": "Batch dialogue/UI localization prompt with character/term hints, control-token preservation, and password safety.",
    },
    "translate_sakura": {
        "version": "1.1.0",
        "description": "Sakura light-novel style Japanese-to-Simplified-Chinese prompt.",
    },
    "profiles": {
        "version": "1.0.0",
        "description": "Character persona tone and relationship summary prompt.",
    },
    "extract_terms": {
        "version": "1.0.0",
        "description": "Domain proper-noun and terminology extraction prompt.",
    },
    "retranslate": {
        "version": "1.1.0",
        "description": "Targeted QA-guided line retranslation and polish prompt.",
    },
    "runtime": {"version": "1.0.0", "description": "Runtime dialogue translation"},
    "proofread": {
        "version": "1.0.0",
        "description": "Scene context proofreader single-line/overlay refinement prompt.",
    },
}


def compute_text_digest(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:12]


def resolve_prompt_kind(cfg: dict[str, Any]) -> str:
    explicit = str(cfg.get("prompt_kind") or "").strip().lower()
    if explicit in PROMPT_VERSIONS:
        return explicit
    if cfg.get("retranslate") or cfg.get("polish_all"):
        return "retranslate"
    preset = str(cfg.get("prompt_preset") or "").strip().lower()
    model_low = str(cfg.get("model") or "").strip().lower()
    if preset == "sakura" or "sakura" in model_low:
        return "translate_sakura"
    return "translate"


def get_prompt_spec(kind: str, system_prompt_text: str = "") -> dict[str, str]:
    info = PROMPT_VERSIONS.get(kind) or PROMPT_VERSIONS["translate"]
    if not system_prompt_text:
        if kind == "translate_sakura":
            system_prompt_text = SAKURA_SYSTEM_PROMPT
        elif kind == "profiles":
            from core.translation.profiler import PROFILE_PROMPT
            system_prompt_text = PROFILE_PROMPT
        elif kind == "extract_terms":
            from core.translation.term_extractor import TERM_EXTRACT_PROMPT
            system_prompt_text = TERM_EXTRACT_PROMPT
        else:
            system_prompt_text = SYSTEM_PROMPT
    return {
        "kind": kind,
        "version": info["version"],
        "digest": compute_text_digest(system_prompt_text),
    }


def compute_glossary_version(glossary: Any, terms: Any) -> dict[str, Any]:
    g_list = glossary if isinstance(glossary, list) else []
    t_dict = terms if isinstance(terms, dict) else {}
    canon = json.dumps({"glossary": g_list, "terms": t_dict}, ensure_ascii=False, sort_keys=True)
    return {
        "hash": compute_text_digest(canon),
        "glossary_count": len(g_list),
        "terms_count": len(t_dict),
    }


def build_run_provenance(
    proj,
    cfg: dict[str, Any],
    *,
    prompt_kind: str | None = None,
    system_prompt_text: str = "",
    source_lang: str = "auto",
) -> dict[str, Any]:
    """Build reproducible provenance metadata for a translation or extraction run."""
    kind = prompt_kind or resolve_prompt_kind(cfg)
    if not system_prompt_text and kind in ("translate", "translate_sakura", "retranslate"):
        system_prompt_text = build_system_prompt(cfg, source_lang=source_lang or "en")
    pspec = get_prompt_spec(kind, system_prompt_text=system_prompt_text)

    glossary = load_json(getattr(proj, "glossary_path", ""), []) if proj is not None else []
    terms = load_json(getattr(proj, "terms_path", ""), {}) if proj is not None else {}
    gver = compute_glossary_version(glossary, terms)

    engine = str(cfg.get("engine") or "llm").strip().lower()
    protocol = str(cfg.get("protocol") or ("google" if engine == "google" else "openai")).strip().lower()
    model = "google-free" if engine == "google" else str(cfg.get("model") or "").strip()

    return {
        "recorded_at": int(time.time()),
        "prompt": pspec,
        "model": {
            "engine": engine,
            "protocol": protocol,
            "name": model,
            "preset": str(cfg.get("prompt_preset") or "").strip(),
        },
        "parameters": {
            "temperature": float(cfg.get("temperature", 0.3)),
            "batch_size": int(cfg.get("batch_size", 30)),
            "max_batch_chars": int(cfg.get("max_batch_chars", 2200)),
            "context_mode": str(cfg.get("context_mode") or "window").strip().lower(),
            "output_format": str(cfg.get("output_format") or "json").strip().lower(),
            "source_lang": str(source_lang or cfg.get("source_lang") or "auto").strip().lower(),
        },
        "glossary_version": gver,
    }


_history_lock = threading.Lock()


def tracked_call(proj, cfg, messages, fn, kind, source_lang='auto'):
    """Trace only model metadata, never the dialogue or credentials."""
    try:
        record = build_run_provenance(proj, cfg, prompt_kind=kind,
                                        system_prompt_text=messages[0]['content'], source_lang=source_lang)
    except (TypeError, ValueError, OSError):
        logging.getLogger('kotodeck.prompts').warning('Unable to build prompt metadata')
        return call_with_protection(proj, cfg, messages, fn, kind)
    metrics = {'call_status': 'error'}
    try:
        answer = call_with_protection(proj, cfg, messages, fn, kind)
        metrics['call_status'] = 'returned'
        if isinstance(answer, tuple) and isinstance(answer[1], dict):
            metrics['usage'] = answer[1]
        return answer
    finally:
        append_prompt_run_record(proj, record, metrics)


def append_prompt_run_record(
    proj,
    provenance: dict[str, Any],
    metrics: dict[str, Any] | None = None,
    *,
    max_records: int = 100,
) -> dict[str, Any]:
    """Persist provenance + quality/cost metrics into `<project_dir>/prompt_runs.json`."""
    record = {
        **provenance,
        "metrics": dict(metrics or {}),
    }
    if proj is None or not getattr(proj, "dir", None):
        return record
    path = os.path.join(proj.dir, "prompt_runs.json")
    try:
        with getattr(proj, "write_scope", nullcontext)(), _history_lock:
            history = load_json(path, [])
            if not isinstance(history, list):
                history = []
            history.append(record)
            if len(history) > max_records:
                history = history[-max_records:]
            save_json(path, history)
    except ProjectConflict:
        return record
    except (OSError, TypeError, ValueError):
        logging.getLogger('kotodeck.prompts').warning('Unable to persist prompt metadata')
    return record


def estimate_run_cost_usd(
    usage: dict[str, Any] | None,
    *,
    input_per_1m_usd: float = 0.15,
    output_per_1m_usd: float = 0.60,
    cached_discount: float = 0.5,
) -> float:
    u = usage or {}
    prompt_toks = max(0, int(u.get("prompt_tokens") or 0))
    cached_toks = min(prompt_toks, max(0, int(u.get("cached_tokens") or 0)))
    uncached_toks = max(0, prompt_toks - cached_toks)
    comp_toks = max(0, int(u.get("completion_tokens") or 0))
    cost = (
        (uncached_toks + cached_toks * cached_discount) / 1_000_000.0 * input_per_1m_usd
        + comp_toks / 1_000_000.0 * output_per_1m_usd
    )
    return round(cost, 6)


def evaluate_project_quality(
    proj,
    *,
    baseline_cache: dict[str, str] | None = None,
    reviewed_cache: dict[str, str] | None = None,
    usage: dict[str, Any] | None = None,
    provenance: dict[str, Any] | None = None,
    pricing: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Compare character-name accuracy, token preservation, rework rate, and cost on a fixed project."""
    report = run_qa(proj, check_names=True)
    counts = report.get("counts") or {}
    summary = report.get("summary") or {}
    cache = proj.load_cache()
    dc = load_json(proj.contexts_path, {"scenes": []})
    ui = load_json(proj.ui_path, {"items": []})
    srcs = unique_source_texts(dc, ui)
    total = len(srcs)

    name_issues = int(counts.get("name_mismatch", 0)) + int(counts.get("term_mismatch", 0))
    token_issues = int(counts.get("validate_error", 0)) + int(counts.get("newline_mismatch", 0))

    # Compare generated text with the previous version and with explicit human review separately.
    def changes(reference):
        if reference is None:
            return None, None, 0
        keys = [key for key in srcs if key in cache and key in reference]
        changed = sum(cache[key].strip() != str(reference[key]).strip() for key in keys)
        return changed, round(100 * changed / len(keys), 2) if keys else None, len(keys)

    change_count, change_rate, compared_count = changes(baseline_cache)
    rework_count, rework_rate, reviewed_count = changes(reviewed_cache)

    price_cfg = pricing or {}
    est_cost = estimate_run_cost_usd(
        usage,
        input_per_1m_usd=float(price_cfg.get("input_per_1m_usd", 0.15)),
        output_per_1m_usd=float(price_cfg.get("output_per_1m_usd", 0.60)),
    )

    return {
        "provenance": provenance or {},
        "total_unique": total,
        "total_checked": int(report.get("total_checked") or 0),
        "missing": int(report.get("missing") or 0),
        "score": int(summary.get("score") or 0),
        "grade": str(summary.get("grade") or "-"),
        "name_consistency_issues": name_issues,
        "name_accuracy_pct": round((1.0 - name_issues / max(1, total)) * 100.0, 2) if total else 100.0,
        "token_issues": token_issues,
        "token_preservation_pct": round((1.0 - token_issues / max(1, total)) * 100.0, 2) if total else 100.0,
        "rework_count": rework_count,
        "rework_rate_pct": rework_rate,
        "reviewed_count": reviewed_count,
        "change_count": change_count,
        "change_rate_pct": change_rate,
        "compared_count": compared_count,
        "usage": dict(usage or {}),
        "estimated_cost_usd": est_cost,
        "counts": dict(counts),
    }


def compare_eval_runs(baseline_eval: dict[str, Any], candidate_eval: dict[str, Any]) -> dict[str, Any]:
    """Produce a structured delta comparison between two prompt/model evaluation snapshots."""
    def delta(metric, denominator):
        if not all(run.get(denominator) and run.get(metric) is not None for run in (baseline_eval, candidate_eval)):
            return None
        return round(candidate_eval[metric] - baseline_eval[metric], 2)

    return {
        "baseline_prompt": (baseline_eval.get("provenance") or {}).get("prompt", {}),
        "candidate_prompt": (candidate_eval.get("provenance") or {}).get("prompt", {}),
        "baseline_model": (baseline_eval.get("provenance") or {}).get("model", {}),
        "candidate_model": (candidate_eval.get("provenance") or {}).get("model", {}),
        "score_delta": int(candidate_eval.get("score", 0)) - int(baseline_eval.get("score", 0)),
        "name_issues_delta": int(candidate_eval.get("name_consistency_issues", 0))
        - int(baseline_eval.get("name_consistency_issues", 0)),
        "token_issues_delta": int(candidate_eval.get("token_issues", 0))
        - int(baseline_eval.get("token_issues", 0)),
        "rework_rate_delta_pct": delta('rework_rate_pct', 'reviewed_count'),
        "change_rate_delta_pct": delta('change_rate_pct', 'compared_count'),
        "cost_delta_usd": round(
            float(candidate_eval.get("estimated_cost_usd", 0.0)) - float(baseline_eval.get("estimated_cost_usd", 0.0)),
            6,
        ),
    }
