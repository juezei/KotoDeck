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

from core.common import TOKEN_RE, detect_source_lang, google_translate, load_json, save_json, validate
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

def _speaker_label(e):
    if e.get("speaker"):
        return e["speaker"]
    return {"narration": "旁白", "centered": "旁白", "choice": "选项", "extend": "（接上句）"}.get(e.get("type"), e.get("type"))


def _split_branches(entries):
    segs, cur, cur_br = [], [], None
    for e in entries:
        br = e.get("branch", "")
        if cur and br != cur_br:
            segs.append((cur_br, cur))
            cur = []
        cur_br = br
        cur.append(e)
    if cur:
        segs.append((cur_br, cur))
    return segs


def _is_short(text):
    words = re.sub(r"[^\w\s'-]", " ", TOKEN_RE.sub("", text)).strip().split()
    return 1 <= len(words) <= 3


def build_jobs(dc, ui, cache, cfg, done_set=None):
    batch_size = cfg.get("batch_size", 30)
    max_batch_chars = int(cfg.get("max_batch_chars") or 2200)
    window = max(cfg.get("window", 50), batch_size)
    ui_bs = cfg.get("ui_batch_size", 40)
    short_freq = cfg.get("short_freq", 5)
    skip_set = cache if done_set is None else done_set

    freq, owner = Counter(), {}
    for sc in dc.get("scenes", []):
        for e in sc.get("entries", []):
            freq[e["text"]] += 1
            owner.setdefault(e["text"], e["id"])
    for x in ui.get("items", []):
        owner.setdefault(x["text"], x["id"])

    short_pool = [t for t, c in freq.items() if short_freq > 0 and c >= short_freq and t not in skip_set and _is_short(t)]
    short_set = set(short_pool)
    need = lambda e: e["text"] not in skip_set and e["text"] not in short_set and owner[e["text"]] == e["id"]
    jobs = [{"kind": "short_common", "label": f"short_{k}", "items": short_pool[k:k + ui_bs]}
            for k in range(0, len(short_pool), ui_bs)]
    for sc in dc.get("scenes", []):
        batches = []
        for br, seg in _split_branches(sc.get("entries", [])):
            i = 0
            while i < len(seg):
                j, pend, chars = i, set(), 0
                while j < len(seg) and len(pend) < batch_size and j - i < window:
                    if need(seg[j]):
                        tlen = len(seg[j].get("text") or "")
                        if pend and max_batch_chars > 0 and chars + tlen > max_batch_chars:
                            break
                        pend.add(seg[j]["id"])
                        chars += tlen
                    j += 1
                if pend:
                    batches.append({"branch": br, "seg": seg, "start": i, "end": j, "pending": pend})
                i = j
        if batches:
            jobs.append({"kind": "scene", "label": sc["scene_id"], "batches": batches})
    if not cfg.get("skip_ui"):
        by_file = {}
        for x in ui.get("items", []):
            if need(x):
                by_file.setdefault(x.get("file", "ui"), []).append(x)
        for fn, items in by_file.items():
            for k in range(0, len(items), ui_bs):
                jobs.append({"kind": "ui", "label": f"UI:{fn}", "items": items[k:k + ui_bs]})
    for j in jobs:
        j["size"] = sum(len(b["pending"]) for b in j["batches"]) if j["kind"] == "scene" else len(j["items"])
    jobs.sort(key=lambda j: -j["size"])
    return jobs


def build_retranslate_jobs(path, cache, cfg):
    data = load_json(path, {})
    cat = cfg.get("category", "")
    seen, items = set(), []
    if isinstance(data, dict) and isinstance(data.get("issues"), list):
        for it in data["issues"]:
            if (cat and it.get("category") != cat) or it["src"] in seen:
                continue
            seen.add(it["src"])
            items.append({"src": it["src"], "old_dst": it.get("dst") or cache.get(it["src"], ""), "issue": it.get("detail", "")})
    elif isinstance(data, dict):
        for src, v in data.items():
            if src in seen:
                continue
            seen.add(src)
            old = cache.get(src, "")
            items.append({"src": src, "old_dst": old, "issue": "请润色为自然中文口语，保留人名与占位符" if old else str(v)})
    bs = cfg.get("batch_size", 20)
    return [{"kind": "retranslate", "label": f"re_{k}", "items": items[k:k + bs], "size": len(items[k:k + bs])}
            for k in range(0, len(items), bs)]


class _TranslationSession:
    """单文件/单模式隔离的多轮翻译会话（借鉴 GalTransl MultiTurnTranslate 设计）。"""

    def __init__(self, max_turns: int = 6, max_chars: int = 12000):
        self.max_turns = max(1, int(max_turns))
        self.max_chars = max(1000, int(max_chars))
        self.messages = []
        self.turns = 0
        self.chars = 0
        self.last_end_idx = None

    def reset(self):
        self.messages.clear()
        self.turns = 0
        self.chars = 0
        self.last_end_idx = None

    def prepare_history(self, batch_span=None):
        """检查连续性与预算；不连续或超限时自动重置，返回可拼接的历史消息副本。"""
        if self.turns >= self.max_turns or self.chars >= self.max_chars:
            self.reset()
        elif batch_span is not None and self.last_end_idx is not None:
            if batch_span[0] != self.last_end_idx:
                self.reset()
        return list(self.messages)

    def record_turn(self, user_content: str, assistant_content: str, batch_span=None):
        self.messages.append({"role": "user", "content": user_content})
        self.messages.append({"role": "assistant", "content": assistant_content})
        self.turns += 1
        self.chars += len(user_content) + len(assistant_content)
        if batch_span is not None:
            self.last_end_idx = batch_span[1]



class Translator:
    def __init__(self, proj, cfg, cache, hints, stop_event=None, polished_set=None, source_lang="en", rules=None):
        self.proj, self.cfg, self.cache, self.hints = proj, cfg, cache, hints
        self.engine = (proj.meta.get("engine") or "").strip().lower() or None
        self.source_lang = (source_lang or cfg.get("source_lang") or "en").strip().lower()
        self.rules = rules if rules is not None else load_rules(proj)
        self.polish_all = bool(cfg.get("polish_all"))
        self.polished_set = polished_set if polished_set is not None else set()
        self.polished_path = os.path.join(proj.dir, "polished_keys.json")
        self.lock = threading.Lock()
        self.stop = stop_event or threading.Event()
        self.unsaved = self.batches = self.translated = 0
        self._dirty = {}
        self._dirty_ctx = []
        self.failed, self.google_used = {}, {}
        self.failure_stats = {}
        self.usage = {"prompt_tokens": 0, "completion_tokens": 0, "cached_tokens": 0}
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

    def _record_failure_kind(self, kind: str):
        with self.lock:
            self.failure_stats[kind] = self.failure_stats.get(kind, 0) + 1

    def get(self, src):
        with self.lock:
            return self.cache.get(src)

    def is_done(self, src):
        with self.lock:
            return (src in self.polished_set) if self.polish_all else (src in self.cache)

    def commit(self, mapping, source="llm", ctx_items=None):
        with self.lock:
            self.cache.update(mapping)
            self._dirty.update({k: (v, source) for k, v in mapping.items()})
            if ctx_items:
                for ci in ctx_items:
                    row = dict(ci)
                    row.setdefault("source", source)
                    row.setdefault("status", "auto")
                    self._dirty_ctx.append(row)
            if self.polish_all:
                self.polished_set.update(mapping.keys())
            self.translated += len(mapping)
            self.unsaved += len(mapping)
            for s in mapping:
                self.failed.pop(s, None)
            if self.unsaved >= self.cfg.get("save_every", 50):
                self._flush_locked()

    def _flush_locked(self):
        if self._dirty:
            by_src = {}
            for k, (v, src_t) in self._dirty.items():
                by_src.setdefault(src_t, {})[k] = v
            for src_t, mp in by_src.items():
                self.proj.update_cache(mp, source=src_t, status="auto", respect_locked=True)
            self._dirty.clear()
        if self._dirty_ctx:
            self.proj.update_context_cache(self._dirty_ctx, respect_locked=True)
            self._dirty_ctx.clear()
        if self.polish_all:
            save_json(self.polished_path, sorted(self.polished_set))
        self.unsaved = 0

    def save(self):
        with self.lock:
            self._flush_locked()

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

    def _translate_items(self, items, build_payload, session_key=None, batch_span=None):
        pending, fb, reasons = list(items), {}, {}
        dnt_map = {}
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
                chunk = pending[k:k + sz]
                req_err = None
                req_exc = None
                raw_out = ""
                user_content = json.dumps(build_payload({it["key"] for it in chunk}, fb), ensure_ascii=False, indent=1)
                sys_prompt = build_system_prompt(self.cfg, self.source_lang)
                if use_xml_protocol:
                    sys_prompt += XML_FALLBACK_INSTRUCTION
                try:
                    msgs = [{"role": "system", "content": sys_prompt}]
                    if sess is not None and rnd == 0 and len(chunk) == len(pending):
                        msgs.extend(sess.prepare_history(batch_span=batch_span))
                    msgs.append({"role": "user", "content": user_content})
                    raw_out, u = call_llm_with_usage(self.cfg, msgs)
                    if isinstance(u, dict):
                        with self.lock:
                            for uk in ("prompt_tokens", "completion_tokens", "cached_tokens"):
                                self.usage[uk] += int(u.get(uk) or 0)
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
                    else:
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
                if not chunk_all_ok:
                    fkind = classify_translation_failure(
                        exc=req_exc, raw_out=raw_out, got=got,
                        has_refusal=chunk_had_refusal, has_token_err=chunk_had_token_err,
                    )
                    self._record_failure_kind(fkind)
                    if fkind == "format_error":
                        use_xml_protocol = True
                    elif fkind in ("rate_limit", "timeout_net"):
                        time.sleep(min(2.0, 0.4 * (rnd + 1)))
            pending = nxt
        # 防风控备用模型双通道：主模型拒答或空返导致未完成时，自动切换备用模型（如 DeepSeek / 本地 Ollama / Sakura）
        fb_cfg = self.cfg.get("fallback_cfg")
        if pending and not self.stop.is_set() and isinstance(fb_cfg, dict) and (fb_cfg.get("api_key") or fb_cfg.get("protocol") == "ollama"):
            still_fb, fb_ok, fb_ctx = [], {}, []
            try:
                msgs_fb = [
                    {"role": "system", "content": build_system_prompt(fb_cfg, self.source_lang)},
                    {"role": "user", "content": json.dumps(build_payload({it["key"] for it in pending}, fb), ensure_ascii=False, indent=1)},
                ]
                raw_fb, u_fb = call_llm_with_usage(fb_cfg, msgs_fb)
                if isinstance(u_fb, dict):
                    with self.lock:
                        for uk in ("prompt_tokens", "completion_tokens", "cached_tokens"):
                            self.usage[uk] += int(u_fb.get(uk) or 0)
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
                        fb_ok[src] = dst
                        ci = self._make_ctx_item(it, dst)
                        if ci:
                            fb_ctx.append(ci)
                        continue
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
                        if not g_err:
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
        if pending:
            with self.lock:
                for it in pending:
                    self.failed[it["src"]] = reasons.get(it["key"], "未完成")
    def run(self, job):
        kind = job["kind"]
        if kind == "scene":
            hist_n, look_n = self.cfg.get("history", 5), self.cfg.get("lookahead", 3)
            for b in job["batches"]:
                if not self._slot():
                    return
                seg, s, e = b["seg"], b["start"], b["end"]
                win, hist = seg[s:e], seg[max(0, s - hist_n):s]
                nxt = seg[e:e + look_n] if look_n > 0 else []
                items, i2k = [], {}
                for idx_in_win, row in enumerate(win):
                    abs_idx = s + idx_in_win
                    prev_s = seg[abs_idx - 1]["text"] if abs_idx > 0 else ""
                    next_s = seg[abs_idx + 1]["text"] if abs_idx + 1 < len(seg) else ""
                    spk = _speaker_label(row)
                    ctx_meta = {
                        "speaker": spk,
                        "scene_id": job["label"],
                        "prev_src": prev_s,
                        "next_src": next_s,
                        "scope": "dialogue" if spk else "narration",
                    }
                    if row["id"] in b["pending"] and not self.is_done(row["text"]):
                        if not self.polish_all:
                            ctx_hit = self.proj.resolve_cached(
                                row["text"], speaker=spk, scene_id=job["label"],
                                prev_src=prev_s, next_src=next_s,
                                engine=self.engine or "", source_lang=self.source_lang,
                            )
                            if ctx_hit and ctx_hit.get("tier") in ("context_locked", "context_auto"):
                                self.commit({row["text"]: ctx_hit["dst"]}, source=ctx_hit.get("source", "llm"))
                                continue
                        k = str(len(items) + 1)
                        it = {"key": k, "src": row["text"], "_ctx": ctx_meta}
                        if self.polish_all and self.get(row["text"]):
                            it["old_dst"] = self.get(row["text"])
                        items.append(it)
                        i2k[row["id"]] = k
                if not items:
                    continue
                chars, terms = self.hints.build(hist + win + nxt)
                def _bp(ak, fb, hist=hist, win=win, nxt=nxt, b=b, i2k=i2k, chars=chars, terms=terms, items=items):
                    p = {"scene": job["label"]}
                    if b["branch"]: p["branch"] = b["branch"]
                    if chars: p["characters"] = chars
                    if terms: p["terms"] = terms
                    if hist: p["previous_lines"] = [{"speaker": _speaker_label(h), "src": h["text"], "dst": self.get(h["text"]) or ""} for h in hist]
                    old_map = {x["key"]: x.get("old_dst", "") for x in items}
                    pre_map = {x["key"]: x.get("_pre_src", x["src"]) for x in items}
                    lines = []
                    for r in win:
                        k, d = i2k.get(r["id"]), {"speaker": _speaker_label(r), "src": r["text"]}
                        if k in ak:
                            d["id"] = k
                            d["src"] = pre_map.get(k, r["text"])
                            if old_map.get(k): d["old_dst"] = old_map[k]
                            if k in fb: d["last_error"] = fb[k]
                        elif self.get(r["text"]):
                            d["dst"] = self.get(r["text"])
                        lines.append(d)
                    p["lines"] = lines
                    if nxt: p["next_lines"] = [{"speaker": _speaker_label(x), "src": x["text"]} for x in nxt]
                    return p
                sess_key = (job["label"], "polish" if self.polish_all else "translate")
                self._translate_items(items, _bp, session_key=sess_key, batch_span=(s, e))
        else:
            if not self._slot():
                return
            if kind == "short_common":
                items = []
                for i, s in enumerate(job["items"]):
                    if not self.is_done(s):
                        it = {"key": str(len(items) + 1), "src": s}
                        if self.polish_all and self.get(s): it["old_dst"] = self.get(s)
                        items.append(it)
                cat = "高频通用短句：请给出多场景通用的中性译法"
            elif kind == "retranslate":
                items = [{"key": str(i + 1), **x} for i, x in enumerate(job["items"])]
                cat = "定向修正/润色：请按 last_error 修正或润色 old_dst，保留占位符与固定人名"
            else:
                items = []
                for x in job["items"]:
                    if not self.is_done(x["text"]):
                        it = {"key": str(len(items) + 1), "src": x["text"], "type": x.get("type", "ui"), "_ctx": {"scope": "ui", "scene_id": job["label"]}}
                        if self.polish_all and self.get(x["text"]): it["old_dst"] = self.get(x["text"])
                        items.append(it)
                cat = f"游戏界面 / 按钮 / 提示 ({job['label']})"
            if not items:
                return
            chars, terms = self.hints.build([{"text": it["src"]} for it in items])
            def _bp2(ak, fb, items=items, chars=chars, terms=terms, cat=cat):
                lines = []
                for it in items:
                    if it["key"] not in ak: continue
                    row = {"id": it["key"], "src": it.get("_pre_src", it["src"])}
                    if it.get("type"): row["type"] = it["type"]
                    if it.get("old_dst"): row["old_dst"] = it["old_dst"]
                    err = fb.get(it["key"]) or it.get("issue")
                    if err: row["last_error"] = err
                    lines.append(row)
                p = {"category": cat, "lines": lines}
                if chars: p["characters"] = chars
                if terms: p["terms"] = terms
                return p
            self._translate_items(items, _bp2)


_LOGGER = logging.getLogger("kotodeck.translator")


def translate_project(proj, cfg, progress_cb=None, stop_event=None):
    dc = load_json(proj.contexts_path, {"scenes": []})
    ui = load_json(proj.ui_path, {"items": []})
    cache = proj.load_cache()
    hints = Hints(load_json(proj.glossary_path, []), load_json(proj.terms_path, {}))
    polished_path = os.path.join(proj.dir, "polished_keys.json")
    polish_all = bool(cfg.get("polish_all"))
    if polish_all:
        if cfg.get("reset_polish") and os.path.exists(polished_path):
            os.remove(polished_path)
        polished_set = set(load_json(polished_path, [])) | proj.get_locked_keys()
        jobs = build_jobs(dc, ui, cache, cfg, done_set=polished_set)
    else:
        polished_set = set()
        jobs = build_retranslate_jobs(cfg["retranslate"], cache, cfg) if cfg.get("retranslate") else build_jobs(dc, ui, cache, cfg)
    total_items = sum(j["size"] for j in jobs)
    if progress_cb:
        progress_cb({"phase": "start", "total_jobs": len(jobs), "total_items": total_items, "done_jobs": 0, "translated": 0, "failed": 0})
    if not jobs:
        return {"translated": 0, "failed": 0, "google_fallback": 0, "cache_size": len(cache)}

    src_lang = (cfg.get("source_lang") or proj.meta.get("source_lang") or "auto").strip().lower()
    if src_lang == "auto":
        samples = [e["text"] for sc in dc.get("scenes", [])[:8] for e in sc.get("entries", [])[:40]]
        samples += [x["text"] for x in ui.get("items", [])[:60]]
        src_lang = detect_source_lang(samples)
    rules = load_rules(proj)

    tr = Translator(proj, cfg, cache, hints, stop_event=stop_event, polished_set=polished_set, source_lang=src_lang, rules=rules)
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
                             "google_fallback": len(tr.google_used), "usage": dict(tr.usage)})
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
    return {
        "translated": tr.translated,
        "failed": len(tr.failed),
        "google_fallback": len(tr.google_used),
        "cache_size": len(tr.cache),
        "source_lang": src_lang,
        "usage": dict(tr.usage),
        "worker_errors": worker_errors,
        "partial_failure": bool(worker_errors or tr.failed),
    }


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
