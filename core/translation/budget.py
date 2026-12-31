"""B2 模型定价、预估与实际用量分离、预算暂停守卫及限流指数退避。"""
import os
import random
import re
import threading
import time

from core.common import load_json, save_json, unique_source_texts

USAGE_LEDGER_FILENAME = "usage_ledger.json"
RETRY_AFTER_RE = re.compile(r"retry[-_\s]*after[:=\s]+(\d+(?:\.\d+)?)", re.I)

# 内置参考单价（人民币 / 百万 tokens）
BUILTIN_MODEL_PRICING = (
    ("deepseek", 2.0, 8.0, 0.5, "DeepSeek 参考价"),
    ("4o-mini", 1.1, 4.4, 0.55, "GPT-4o-mini 参考价"),
    ("mini", 1.1, 4.4, 0.55, "Mini 模型参考价"),
    ("gemini-flash", 0.75, 3.0, 0.19, "Gemini Flash 参考价"),
    ("claude-sonnet", 22.0, 110.0, 2.2, "Claude Sonnet 参考价"),
    ("gpt-4o", 18.0, 72.0, 9.0, "GPT-4o 参考价"),
)


def _to_nonneg_float(val):
    if val is None or val == "":
        return None
    try:
        num = float(val)
        return max(0.0, num)
    except (TypeError, ValueError):
        return None


def resolve_model_pricing(cfg: dict) -> dict:
    """按配置解析模型单价（元 / 百万 tokens）：优先自定义价格，其次 model_pricing 映射，最后内置参考价。"""
    st = cfg or {}
    eng = str(st.get("engine") or "llm").strip().lower()
    proto = str(st.get("protocol") or "openai").strip().lower()
    model = str(st.get("model") or "").strip()
    model_low = model.lower()

    if eng == "google" or proto == "ollama":
        return {
            "input_cny_per_m": 0.0,
            "output_cny_per_m": 0.0,
            "cached_cny_per_m": 0.0,
            "label": "免费 Google" if eng == "google" else "本地 Ollama 免费",
            "pricing_source": "free",
            "model": model,
        }

    # 1. 直接配置在当前 profile / cfg 中的价格
    c_in = _to_nonneg_float(st.get("price_input_per_m"))
    c_out = _to_nonneg_float(st.get("price_output_per_m"))
    c_cached = _to_nonneg_float(st.get("price_cached_per_m"))
    if c_in is not None or c_out is not None:
        in_p = c_in if c_in is not None else 0.0
        out_p = c_out if c_out is not None else 0.0
        cached_p = c_cached if c_cached is not None else round(in_p * 0.25, 4)
        return {
            "input_cny_per_m": in_p,
            "output_cny_per_m": out_p,
            "cached_cny_per_m": cached_p,
            "label": f"自定义单价（{model or '当前模型'}）",
            "pricing_source": "custom",
            "model": model,
        }

    # 2. 按模型名称映射表 model_pricing: {model_name: {input_cny_per_m, output_cny_per_m, cached_cny_per_m}}
    mp = st.get("model_pricing")
    if isinstance(mp, dict) and model:
        hit = mp.get(model) or mp.get(model_low)
        if isinstance(hit, dict):
            m_in = _to_nonneg_float(hit.get("input_cny_per_m") if "input_cny_per_m" in hit else hit.get("price_input_per_m"))
            m_out = _to_nonneg_float(hit.get("output_cny_per_m") if "output_cny_per_m" in hit else hit.get("price_output_per_m"))
            m_cached = _to_nonneg_float(hit.get("cached_cny_per_m") if "cached_cny_per_m" in hit else hit.get("price_cached_per_m"))
            if m_in is not None or m_out is not None:
                in_p = m_in if m_in is not None else 0.0
                out_p = m_out if m_out is not None else 0.0
                cached_p = m_cached if m_cached is not None else round(in_p * 0.25, 4)
                return {
                    "input_cny_per_m": in_p,
                    "output_cny_per_m": out_p,
                    "cached_cny_per_m": cached_p,
                    "label": f"模型价格表（{model}）",
                    "pricing_source": "custom",
                    "model": model,
                }

    # 3. 内置参考价
    if "gemini" in model_low and "flash" in model_low:
        return {
            "input_cny_per_m": 0.75, "output_cny_per_m": 3.0, "cached_cny_per_m": 0.19,
            "label": "Gemini Flash 参考价", "pricing_source": "builtin", "model": model,
        }
    if "claude" in model_low and "sonnet" in model_low:
        return {
            "input_cny_per_m": 22.0, "output_cny_per_m": 110.0, "cached_cny_per_m": 2.2,
            "label": "Claude Sonnet 参考价", "pricing_source": "builtin", "model": model,
        }
    for kw, in_p, out_p, cached_p, lbl in BUILTIN_MODEL_PRICING:
        if kw in model_low:
            return {
                "input_cny_per_m": in_p,
                "output_cny_per_m": out_p,
                "cached_cny_per_m": cached_p,
                "label": lbl,
                "pricing_source": "builtin",
                "model": model,
            }
    return {
        "input_cny_per_m": 2.0,
        "output_cny_per_m": 8.0,
        "cached_cny_per_m": 0.5,
        "label": "通用模型参考价",
        "pricing_source": "builtin",
        "model": model,
    }


def calculate_actual_cost(usage: dict | None, pricing: dict | None) -> float:
    """根据实际返回 tokens 与模型单价计算实际费用（元，保留 4 位小数）。"""
    u = usage or {}
    p = pricing or {}
    prompt_tok = max(0, int(u.get("prompt_tokens") or 0))
    completion_tok = max(0, int(u.get("completion_tokens") or 0))
    cached_tok = min(prompt_tok, max(0, int(u.get("cached_tokens") or 0)))
    billable_in = max(0, prompt_tok - cached_tok)

    in_p = float(p.get("input_cny_per_m") or 0.0)
    out_p = float(p.get("output_cny_per_m") or 0.0)
    cached_p = float(p.get("cached_cny_per_m") if p.get("cached_cny_per_m") is not None else in_p)

    cost = (
        (billable_in / 1_000_000.0) * in_p
        + (cached_tok / 1_000_000.0) * cached_p
        + (completion_tok / 1_000_000.0) * out_p
    )
    return round(cost, 4)


def _ledger_path(proj) -> str:
    return os.path.join(proj.dir, USAGE_LEDGER_FILENAME)


def load_usage_ledger(proj) -> dict:
    """只读读取项目的实际用量累计账本。"""
    p = _ledger_path(proj)
    empty = {
        "total_prompt_tokens": 0,
        "total_completion_tokens": 0,
        "total_cached_tokens": 0,
        "total_tokens": 0,
        "total_cost_cny": 0.0,
        "runs_count": 0,
        "recent_runs": [],
    }
    if not os.path.isfile(p):
        return empty
    raw = load_json(p, {})
    if not isinstance(raw, dict):
        return empty
    return {
        "total_prompt_tokens": int(raw.get("total_prompt_tokens") or 0),
        "total_completion_tokens": int(raw.get("total_completion_tokens") or 0),
        "total_cached_tokens": int(raw.get("total_cached_tokens") or 0),
        "total_tokens": int(raw.get("total_tokens") or 0),
        "total_cost_cny": round(float(raw.get("total_cost_cny") or 0.0), 4),
        "runs_count": int(raw.get("runs_count") or 0),
        "recent_runs": list(raw.get("recent_runs") or [])[-20:],
    }


def record_actual_usage(
    proj,
    usage: dict,
    pricing: dict,
    *,
    run_kind: str = "translate",
    translated: int = 0,
    failed: int = 0,
    paused_by_budget: bool = False,
    actual_cost_cny: float | None = None,
) -> dict:
    """将单次翻译任务的实际 token 与费用追加记入项目 usage_ledger.json。"""
    pt = max(0, int((usage or {}).get("prompt_tokens") or 0))
    ct = max(0, int((usage or {}).get("completion_tokens") or 0))
    cat = max(0, int((usage or {}).get("cached_tokens") or 0))
    cost = calculate_actual_cost(usage, pricing) if actual_cost_cny is None else actual_cost_cny

    ledger = load_usage_ledger(proj)
    ledger["total_prompt_tokens"] += pt
    ledger["total_completion_tokens"] += ct
    ledger["total_cached_tokens"] += cat
    ledger["total_tokens"] = ledger["total_prompt_tokens"] + ledger["total_completion_tokens"]
    ledger["total_cost_cny"] = round(ledger["total_cost_cny"] + cost, 4)
    ledger["runs_count"] += 1
    runs = list(ledger.get("recent_runs") or [])
    runs.append({
        "ts": int(time.time()),
        "kind": run_kind,
        "model": str((pricing or {}).get("model") or ""),
        "prompt_tokens": pt,
        "completion_tokens": ct,
        "cached_tokens": cat,
        "cost_cny": cost,
        "translated": int(translated or 0),
        "failed": int(failed or 0),
        "paused_by_budget": bool(paused_by_budget),
    })
    ledger["recent_runs"] = runs[-30:]
    save_json(_ledger_path(proj), ledger)
    return {"cost_cny": cost, "ledger": ledger}


def _estimate_plan(proj, dc, ui, cache, cfg):
    from .scene_summary import load_scene_summary_texts
    from .translation_jobs import build_jobs, job_sources, scene_window

    summaries = load_scene_summary_texts(proj)
    batches = lines = chars = 0
    ui_sources = []
    for job in build_jobs(dc, ui, cache, cfg):
        if job['kind'] != 'scene':
            batches += 1
            ui_sources.extend(job_sources(job))
            continue
        for batch in job['batches']:
            batches += 1
            history, window, ahead = scene_window(batch, cfg)
            refs = history + [row for idx, row in enumerate(window, batch['start']) if idx not in batch['pending']]
            lines += len(refs) + len(ahead)
            chars += sum(len(row['text']) + len(cache.get(row['text']) or '') for row in refs)
            chars += sum(len(row['text']) for row in ahead) + len(summaries.get(job['label'], ''))
    return batches, lines, chars, ui_sources


def _target_tokens(chars, count):
    base = int(chars / 3.8)
    return int(base * 1.85) + count * 14, int(base * 1.1) + count * 6


def estimate_project_translation(proj, st: dict, *, sources=None) -> dict:
    """区分预估用量与实际累计用量：保留所有历史字段，同时返回 estimated 与 actual 结构。"""
    dc, ui = load_json(proj.contexts_path, {"scenes": []}), load_json(proj.ui_path, {"items": []})
    if dc.get("engine") == "Wolf RPG Editor":
        from core.library.wolf_extraction import translation_ui
        ui = translation_ui(ui)
    srcs = unique_source_texts(dc, ui)
    if sources is not None:
        scope = set(sources)
        srcs = [src for src in srcs if src in scope]
    cache = proj.load_cache()
    if sources is not None:
        from .translation_scope import drop_blank_auto_entries
        drop_blank_auto_entries(proj, cache, srcs)
    missing = [s for s in srcs if s not in cache]
    chars = sum(len(s) for s in missing)
    from .quality_presets import resolve_role_cfg
    pricing = resolve_model_pricing(st)
    ui_pricing = resolve_model_pricing(resolve_role_cfg(st, st, 'ui'))
    bs = max(1, int(st.get("batch_size") or 30))
    batches = context_lines = context_chars = 0
    ui_sources = []
    if missing:
        plan = dict(st, batch_size=bs, window=int(st.get('window') or 50), scope_sources=missing)
        batches, context_lines, context_chars, ui_sources = _estimate_plan(proj, dc, ui, cache, plan)
    ui_chars = sum(map(len, ui_sources))
    ui_in, ui_out = _target_tokens(ui_chars, len(ui_sources))
    in_tok, out_tok = _target_tokens(chars - ui_chars, len(missing) - len(ui_sources))
    context_tokens = int(context_chars / 3.8 * 1.85) + context_lines * 14
    in_tok += context_tokens

    est_cost_cny = round(
        (in_tok / 1_000_000.0) * pricing["input_cny_per_m"]
        + (out_tok / 1_000_000.0) * pricing["output_cny_per_m"]
        + (ui_in / 1_000_000.0) * ui_pricing['input_cny_per_m']
        + (ui_out / 1_000_000.0) * ui_pricing['output_cny_per_m'],
        4,
    )
    in_tok += ui_in
    out_tok += ui_out
    if ui_sources and ui_pricing != pricing:
        label = ui_pricing['label'] if len(ui_sources) == len(missing) else f"{pricing['label']} + {ui_pricing['label']}"
        pricing = dict(pricing, ui=ui_pricing, label=label)
    actual = load_usage_ledger(proj)
    return {
        "missing_lines": len(missing),
        "total_chars": chars,
        "est_input_tokens": in_tok,
        "est_output_tokens": out_tok,
        "est_total_tokens": in_tok + out_tok,
        "est_batches": batches,
        "est_cost_cny": round(est_cost_cny, 3),
        "price_label": pricing["label"],
        "pricing": pricing,
        "model": st.get("model", ""),
        "engine": st.get("engine", "llm"),
        "protocol": (st.get("protocol") or "openai").lower(),
        "estimated": {
            "missing_lines": len(missing),
            "total_chars": chars,
            "input_tokens": in_tok,
            "context_lines": context_lines,
            "context_chars": context_chars,
            "context_tokens": context_tokens,
            "context_cost_cny": round(context_tokens * pricing['input_cny_per_m'] / 1_000_000, 4),
            "output_tokens": out_tok,
            "total_tokens": in_tok + out_tok,
            "batches": batches,
            "cost_cny": est_cost_cny,
        },
        "actual": actual,
    }


class BudgetGuard:
    """线程安全的任务预算守卫：累加实际用量并在触达 budget_limit_cny 时触发优雅暂停。"""

    def __init__(self, pricing: dict, budget_limit_cny: float = 0.0, stop_event: threading.Event | None = None):
        self.pricing = dict(pricing or {})
        self.limit_cny = max(0.0, float(budget_limit_cny or 0.0))
        self._stop_event = stop_event
        self._lock = threading.Lock()
        self.usage = {"prompt_tokens": 0, "completion_tokens": 0, "cached_tokens": 0}
        self._usage_by_rate = {}
        self.actual_cost_cny = 0.0
        self.paused = False
        self.pause_reason = ""

    def record_usage(self, delta: dict | None, pricing=None) -> bool:
        """记录单次调用实际用量；返回 True 表示已触达预算上限并触发暂停。"""
        with self._lock:
            prices = pricing or self.pricing
            rates = tuple(prices.get(k) for k in ('input_cny_per_m', 'output_cny_per_m', 'cached_cny_per_m'))
            _, group = self._usage_by_rate.setdefault(rates, (prices, dict.fromkeys(self.usage, 0)))
            if isinstance(delta, dict):
                for k in ("prompt_tokens", "completion_tokens", "cached_tokens"):
                    amount = max(0, int(delta.get(k) or 0))
                    self.usage[k] += amount
                    group[k] += amount
            self.actual_cost_cny = round(sum(calculate_actual_cost(tokens, rate)
                                             for rate, tokens in self._usage_by_rate.values()), 4)
            if self.limit_cny > 0 and self.actual_cost_cny >= self.limit_cny:
                if not self.paused:
                    self.paused = True
                    if self._stop_event is not None:
                        self._stop_event.set()
                self.pause_reason = (
                    f"已达到预算上限（实际 ¥{self.actual_cost_cny:.4f} / 上限 ¥{self.limit_cny:.4f}），任务已暂停，可调整预算后续传"
                )
            return self.paused

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "limit_cny": self.limit_cny,
                "actual_cost_cny": self.actual_cost_cny,
                "usage": dict(self.usage),
                "paused": self.paused,
                "pause_reason": self.pause_reason,
            }


class RateLimitBackoff:
    """线程安全的限流指数退避器（支持 Retry-After 与抖动，可响应取消信号提前中断等待）。"""

    def __init__(self, base_delay: float = 1.0, max_delay: float = 30.0, jitter: float = 0.25, sleep_fn=None):
        self.base_delay = max(0.05, float(base_delay))
        self.max_delay = max(self.base_delay, float(max_delay))
        self.jitter = max(0.0, min(0.5, float(jitter)))
        self._sleep_fn = sleep_fn
        self._lock = threading.Lock()
        self._consecutive = 0
        self.events_count = 0
        self.total_sleep_sec = 0.0

    def next_delay(self, exc=None) -> float:
        with self._lock:
            self._consecutive += 1
            self.events_count += 1
            attempt = self._consecutive
        hint = None
        if exc is not None:
            m = RETRY_AFTER_RE.search(str(exc))
            if m:
                try:
                    hint = float(m.group(1))
                except ValueError:
                    hint = None
        if hint is not None and hint > 0:
            delay = min(self.max_delay, hint)
        else:
            raw = min(self.max_delay, self.base_delay * (2 ** (attempt - 1)))
            factor = 1.0 + random.uniform(-self.jitter, self.jitter) if self.jitter > 0 else 1.0
            delay = max(0.05, min(self.max_delay, raw * factor))
        return round(delay, 3)

    def wait(self, exc=None, stop_event: threading.Event | None = None) -> float:
        delay = self.next_delay(exc=exc)
        if self._sleep_fn is not None:
            self._sleep_fn(delay)
        elif stop_event is not None:
            stop_event.wait(delay)
        else:
            time.sleep(delay)
        with self._lock:
            self.total_sleep_sec = round(self.total_sleep_sec + delay, 3)
        return delay

    def on_success(self) -> None:
        with self._lock:
            self._consecutive = 0
