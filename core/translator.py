"""上下文翻译管线（可供 CLI 与本地 Web 服务共用，支持实时进度回调）。"""
import json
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

LANG_LABELS = {"en": "英文", "ja": "日文", "ko": "韩文", "auto": "外文"}

SAKURA_SYSTEM_PROMPT = """你是一个轻小说/视觉小说翻译模型，可以流畅通顺地以日本轻小说的风格将日文翻译成简体中文，并联系上下文正确使用人称代词，不擅自添加原文中没有的代词。
严格要求：
1. 严格保留所有方括号变量、花括号标签与游戏控制符（如 [mc]、{i}、\\C[2]、\\N[1]、__DNT0__），不得改动或删除。
2. 遵循输入中给出的 characters 人设与 terms 术语表。
3. 只输出 JSON 数组：[{"id": "1", "dst": "译文"}, ...]，不要输出任何解释。"""

SYSTEM_PROMPT = """你是专业的成人向视觉小说/游戏本地化译者，把英文文本翻译成自然、口语化、符合人物语气的简体中文。
输入 JSON 字段说明：
- characters：出场角色、固定中文名、语气风格与称谓，人名和称呼必须严格遵循；terms：固定术语译名。
- previous_lines / next_lines：前文与后文预览，仅供理解语境与衔接，不要翻译。
- lines：按剧情顺序排列的台词。带 "id" 的是需要你翻译的；带 "dst" 的已有译文仅作参考；带 "old_dst" 的是待修正/润色的旧译文。
- 若条目带 "last_error"，说明上次译文存在问题，请按提示修正。
严格要求：
1. 方括号变量与花括号标签必须逐字原样保留，数量一致，不得翻译或改动，例如 [mc]、{i}、{/i}、{size=+10}。
2. 译文中不得出现其他半角 [ ] { }；需要括号时用【】或（）。
3. 保留原文的换行；省略号用“……”，破折号用“——”。
4. 只输出 JSON 数组，不要任何解释：[{"id": "1", "dst": "译文"}, ...]，每个需要翻译的 id 都必须出现。"""


REFUSAL_RE = re.compile(
    r"(?i)(?:i\s+(?:cannot|can't|am unable to|apologize|won't)\s+(?:translate|assist|fulfill|provide|generate)"
    r"|as an ai|explicit content|sexually explicit|violates?\s+(?:my|our)\s+(?:policy|guidelines)"
    r"|抱歉[，,]?\s*我无法|我不能(?:翻译|提供|生成)|无法满足.*请求|违反.*(?:安全|政策|准则))"
)
XML_TAG_ITEM_RE = re.compile(r'<t\s+id\s*=\s*["\']?([^"\'>\s]+)["\']?\s*>([\s\S]*?)</t>', re.I)
JSON_OBJ_FALLBACK_RE = re.compile(r'\{\s*"id"\s*:\s*"([^"]+)"\s*,\s*"dst"\s*:\s*"((?:\\.|[^"\\])*)"\s*\}')


def is_refusal_text(text):
    return isinstance(text, str) and bool(REFUSAL_RE.search(text))


def build_system_prompt(cfg, source_lang="en"):
    preset = (cfg.get("prompt_preset") or "").strip().lower()
    model_low = (cfg.get("model") or "").strip().lower()
    if preset == "sakura" or "sakura" in model_low:
        base = SAKURA_SYSTEM_PROMPT
    else:
        lang_zh = LANG_LABELS.get((source_lang or "en").lower(), "外文")
        base = SYSTEM_PROMPT.replace("把英文文本翻译成", f"把{lang_zh}文本翻译成")
    if (cfg.get("output_format") or "").strip().lower() == "xml_tag":
        base = re.sub(
            r"4\. 只输出 JSON 数组.*$",
            '4. 只按以下标签格式逐条输出，不要任何解释：<t id="1">译文</t>（每个需要翻译的 id 都必须出现）。',
            base,
            flags=re.M,
        )
    extra = (cfg.get("custom_prompt") or "").strip()
    return f"{base}\n\n补充风格要求：\n{extra}" if extra else base


def parse_json_array(raw_text):
    text = (raw_text or "").strip()
    if not text:
        raise ValueError("模型空返（可能触发风控）")
    if is_refusal_text(text) and "<t " not in text and '"dst"' not in text:
        raise ValueError("模型触发风控拒答")
    # 1. 优先支持 <t id="N">译文</t> 高容错标签协议（完全免疫未转义引号与换行）
    xml_hits = XML_TAG_ITEM_RE.findall(text)
    if xml_hits:
        return {str(k).strip(): v.strip() for k, v in xml_hits}
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if m:
        text = m.group(1).strip()
    s, e = text.find("["), text.rfind("]")
    cand = text[s:e + 1] if (s != -1 and e > s) else text
    try:
        arr = json.loads(cand)
        return {str(x["id"]): x["dst"] for x in (arr if isinstance(arr, list) else [])
                if isinstance(x, dict) and "id" in x and isinstance(x.get("dst"), str)}
    except Exception:
        # 2. JSON 截断或引号损坏时的逐对象正则抢救
        rescued = {}
        for oid, raw_dst in JSON_OBJ_FALLBACK_RE.findall(text):
            try:
                rescued[str(oid)] = json.loads(f'"{raw_dst}"')
            except Exception:
                rescued[str(oid)] = raw_dst.replace('\\n', '\n').replace('\\"', '"')
        if rescued:
            return rescued
        raise


class Hints:
    def __init__(self, glossary, terms):
        self.chars = []
        for ch in glossary:
            name = ch.get("name", "")
            nre = re.compile(r"\b" + re.escape(name) + r"\b") if re.fullmatch(r"[A-Za-z][\w' .-]*", name) else None
            vns = [v for v in [ch.get("var", "")] + ch.get("aliases", []) if v]
            vre = re.compile(r"\[(?:" + "|".join(map(re.escape, vns)) + r")[!\]]") if vns else None
            self.chars.append((ch, nre, set(vns), vre))
        self.terms = [(en, zh, re.compile(r"\b" + re.escape(en) + r"\b", re.I)) for en, zh in terms.items()]

    def build(self, entries):
        spks = {e.get("speaker") for e in entries}
        svs = {e.get("speaker_var") for e in entries}
        blob = "\n".join(e["text"] for e in entries)
        chars = []
        for ch, nre, vns, vre in self.chars:
            if ch.get("name") in spks or (vns & svs) or (nre and nre.search(blob)) or (vre and vre.search(blob)):
                desc = ch.get("name", "") + (f" → {ch['zh']}" if ch.get("zh") else "")
                ex = [x for x in (ch.get("style"), ch.get("relations"), ch.get("note")) if x]
                if ex:
                    desc += "（" + "；".join(ex) + "）"
                chars.append(desc)
        return chars, {en: zh for en, zh, rx in self.terms if rx.search(blob)}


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
        self.failed, self.google_used = {}, {}
        self.usage = {"prompt_tokens": 0, "completion_tokens": 0, "cached_tokens": 0}
    def get(self, src):
        with self.lock:
            return self.cache.get(src)

    def is_done(self, src):
        with self.lock:
            return (src in self.polished_set) if self.polish_all else (src in self.cache)

    def commit(self, mapping, source="llm"):
        with self.lock:
            self.cache.update(mapping)
            self._dirty.update({k: (v, source) for k, v in mapping.items()})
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

    def _translate_items(self, items, build_payload):
        pending, fb, reasons = list(items), {}, {}
        dnt_map = {}
        for it in items:
            pre_txt, saved_dnt = apply_pre_rules(it["src"], self.rules)
            it["_pre_src"] = pre_txt
            if saved_dnt:
                dnt_map[it["key"]] = saved_dnt
        rounds = 0 if self.cfg.get("engine") == "google" else self.cfg.get("rounds", 3)
        for rnd in range(rounds):
            if not pending or self.stop.is_set():
                break
            sz = max(1, math.ceil(len(pending) / (2 ** rnd)))
            nxt = []
            for k in range(0, len(pending), sz):
                chunk = pending[k:k + sz]
                req_err = None
                try:
                    msgs = [{"role": "system", "content": build_system_prompt(self.cfg, self.source_lang)},
                            {"role": "user", "content": json.dumps(build_payload({it["key"] for it in chunk}, fb), ensure_ascii=False, indent=1)}]
                    raw_out, u = call_llm_with_usage(self.cfg, msgs)
                    if isinstance(u, dict):
                        with self.lock:
                            for uk in ("prompt_tokens", "completion_tokens", "cached_tokens"):
                                self.usage[uk] += int(u.get(uk) or 0)
                    got = parse_json_array(raw_out)
                except NonRetryableHTTP:
                    raise
                except Exception as e:
                    got, req_err = {}, f"请求/解析失败：{e}"[:200]
                ok = {}
                for it in chunk:
                    key, src = it["key"], it["src"]
                    dst = got.get(key)
                    if dst is None:
                        reasons[key] = req_err or "模型漏返"
                        nxt.append(it)
                        continue
                    dst = apply_post_rules(dst, self.rules, dnt_map.get(key))
                    if src == src.strip():
                        dst = dst.strip()
                    if is_refusal_text(dst):
                        fb[key] = reasons[key] = "模型触发风控拒答"
                        nxt.append(it)
                        continue
                    err = validate(src, dst, engine=self.engine, source_lang=self.source_lang)
                    if err:
                        fb[key] = reasons[key] = err
                        nxt.append(it)
                    else:
                        ok[src] = dst
                if ok:
                    self.commit(ok)
            pending = nxt
        # 防风控备用模型双通道：主模型拒答或空返导致未完成时，自动切换备用模型（如 DeepSeek / 本地 Ollama / Sakura）
        fb_cfg = self.cfg.get("fallback_cfg")
        if pending and not self.stop.is_set() and isinstance(fb_cfg, dict) and (fb_cfg.get("api_key") or fb_cfg.get("protocol") == "ollama"):
            still_fb, fb_ok = [], {}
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
                    dst = apply_post_rules(dst, self.rules, dnt_map.get(key))
                    if src == src.strip():
                        dst = dst.strip()
                    if not validate(src, dst, engine=self.engine, source_lang=self.source_lang):
                        fb_ok[src] = dst
                        continue
                still_fb.append(it)
            if fb_ok:
                self.commit(fb_ok, source="llm_fallback")
            pending = still_fb
        if pending and not self.stop.is_set() and self.cfg.get("google_fallback", True):
            still, g_ok = [], {}
            for it in pending:
                src, dst, g_err = it["src"], None, None
                pre_src = it.get("_pre_src", src)
                for _ in range(2):
                    try:
                        raw_g = google_translate(pre_src, engine=self.engine, source_lang=self.source_lang)
                        dst = apply_post_rules(raw_g, self.rules, dnt_map.get(it["key"]))
                        g_err = validate(src, dst, engine=self.engine, source_lang=self.source_lang)
                        if not g_err:
                            break
                    except Exception as e:
                        g_err = f"Google 兜底失败：{e}"[:120]
                        time.sleep(1)
                if dst is not None and not g_err:
                    g_ok[src] = dst
                else:
                    reasons[it["key"]] = f"{reasons.get(it['key'], '失败')} | {g_err}"
                    still.append(it)
            if g_ok:
                self.commit(g_ok, source="google")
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
                for row in win:
                    if row["id"] in b["pending"] and not self.is_done(row["text"]):
                        k = str(len(items) + 1)
                        it = {"key": k, "src": row["text"]}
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
                self._translate_items(items, _bp)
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
                        it = {"key": str(len(items) + 1), "src": x["text"], "type": x.get("type", "ui")}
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
    try:
        futs = {pool.submit(tr.run, j): j for j in jobs}
        for fut in as_completed(futs):
            done += 1
            try:
                fut.result()
            except NonRetryableHTTP:
                tr.stop.set()
                raise
            except Exception:
                pass
            if progress_cb:
                progress_cb({"phase": "running", "total_jobs": len(jobs), "total_items": total_items,
                             "done_jobs": done, "translated": tr.translated, "failed": len(tr.failed),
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
    return {"translated": tr.translated, "failed": len(tr.failed), "google_fallback": len(tr.google_used),
            "cache_size": len(tr.cache), "source_lang": src_lang, "usage": dict(tr.usage)}


_RUNTIME_LOCK = threading.Lock()
_INFLIGHT_LOCK = threading.Lock()
_INFLIGHT_EVENTS = {}  # (project_id, src) -> threading.Event


def translate_runtime_texts(proj, texts, cfg, source="runtime", source_lang="auto"):
    """运行期实时翻译（低延迟、小批量、支持 singleflight 防并发重复调 LLM）：先查缓存，未命中再调 LLM / Google，并落盘回写。"""
    clean = []
    seen = set()
    for t in (texts or []):
        if isinstance(t, str):
            s = t.strip()
            if s and len(s) <= 500 and s not in seen:
                seen.add(s)
                clean.append(t)
                if len(clean) >= 10:
                    break
    if not clean:
        return {"translations": {}, "newly_translated": 0}
    engine = (proj.meta.get("engine") or "").strip().lower() or None
    src_lang = (source_lang or cfg.get("source_lang") or "auto").strip().lower()
    if src_lang == "auto":
        src_lang = detect_source_lang(clean)
    rules = load_rules(proj)
    cache = proj.load_cache()
    result = {}
    missing = []
    for src in clean:
        hit = cache.get(src)
        if hit and not validate(src, hit, engine=engine, source_lang=src_lang):
            result[src] = hit
        else:
            missing.append(src)
    if not missing:
        return {"translations": result, "newly_translated": 0}

    # singleflight：按 (project_id, src) 去重并发请求，同一文本只触发一次 LLM 调用
    own_missing, own_events, wait_events = [], {}, []
    with _INFLIGHT_LOCK:
        # 二次检查缓存，避免刚好在进锁前已被其他线程写入
        cache2 = proj.load_cache()
        for src in missing:
            hit2 = cache2.get(src)
            if hit2 and not validate(src, hit2, engine=engine, source_lang=src_lang):
                result[src] = hit2
                continue
            key = (proj.id, src)
            ev = _INFLIGHT_EVENTS.get(key)
            if ev is not None:
                wait_events.append((src, ev))
            else:
                new_ev = threading.Event()
                _INFLIGHT_EVENTS[key] = new_ev
                own_events[key] = new_ev
                own_missing.append(src)

    new_map = {}
    if own_missing:
        try:
            pre_missing, dnt_by_idx = [], {}
            for i, src in enumerate(own_missing):
                pre_s, saved_dnt = apply_pre_rules(src, rules)
                pre_missing.append(pre_s)
                if saved_dnt:
                    dnt_by_idx[i] = saved_dnt

            eng = (cfg.get("engine") or "llm").lower()
            proto = (cfg.get("protocol") or "openai").lower()
            has_llm = (eng != "google") and (proto == "ollama" or bool(cfg.get("api_key")))

            if has_llm:
                try:
                    glossary = load_json(proj.glossary_path, [])
                    g_lines = [f"{g['name']}={g['zh']}" for g in glossary if isinstance(g, dict) and g.get("name") and g.get("zh")][:40]
                    terms = load_json(proj.terms_path, {})
                    t_lines = [f"{k}={v}" for k, v in list(terms.items())[:40] if k and v] if isinstance(terms, dict) else []
                    hint = ""
                    if g_lines:
                        hint += "角色译名：" + "，".join(g_lines) + "\n"
                    if t_lines:
                        hint += "固定术语：" + "，".join(t_lines) + "\n"
                    payload = [{"id": str(i), "text": s} for i, s in enumerate(pre_missing)]
                    msgs = [
                        {"role": "system", "content": build_system_prompt(cfg, src_lang)},
                        {"role": "user", "content": (
                            f"{hint}请将下面 JSON 数组中的 text 翻译为自然简体中文，保留所有占位符和格式标签。"
                            f"严格返回等长 JSON 数组 [{{\"id\":\"0\",\"dst\":\"译文\"}}]，不要输出任何多余解释：\n"
                            + json.dumps(payload, ensure_ascii=False)
                        )},
                    ]
                    rt_cfg = dict(cfg)
                    rt_cfg["timeout"] = min(int(cfg.get("timeout") or 30), 25)
                    raw = call_llm(rt_cfg, msgs)
                    by_id = parse_json_array(raw)
                    for i, src in enumerate(own_missing):
                        dst = (by_id.get(str(i)) or "").strip()
                        dst = apply_post_rules(dst, rules, dnt_by_idx.get(i))
                        if dst and not validate(src, dst, engine=engine, source_lang=src_lang):
                            new_map[src] = dst
                except Exception as e:
                    sys.stderr.write(f"[NextTrans] runtime LLM fallback to google: {e}\n")
            # 剩余未译项用 Google 免费翻译兜底（保证局内实时响应）
            for i, src in enumerate(own_missing):
                if src in new_map:
                    continue
                try:
                    raw_g = google_translate(pre_missing[i], engine=engine, source_lang=src_lang)
                    dst = apply_post_rules(raw_g, rules, dnt_by_idx.get(i))
                    if dst and not validate(src, dst, engine=engine, source_lang=src_lang):
                        new_map[src] = dst
                except Exception:
                    pass

            if new_map:
                proj.update_cache(new_map, source=source, status="auto", respect_locked=True)
                result.update(new_map)
        finally:
            with _INFLIGHT_LOCK:
                for key, ev in own_events.items():
                    if _INFLIGHT_EVENTS.get(key) is ev:
                        del _INFLIGHT_EVENTS[key]
                    ev.set()

    if wait_events:
        for _, ev in wait_events:
            ev.wait(timeout=30.0)
        latest = proj.load_cache()
        for src, _ in wait_events:
            hit = latest.get(src)
            if hit and not validate(src, hit, engine=engine, source_lang=src_lang):
                result[src] = hit

    return {"translations": result, "newly_translated": len(new_map)}


def retranslate_single_line(proj, src, cfg, old_dst="", note=""):
    """局内单句即时重翻：带人设卡、术语表、三层规则与用户修改意见，立等可取。"""
    if not isinstance(src, str) or not src.strip():
        raise ValueError("原文不能为空")
    engine = (proj.meta.get("engine") or "").strip().lower() or None
    src_lang = (cfg.get("source_lang") or proj.meta.get("source_lang") or "auto").strip().lower()
    if src_lang == "auto":
        src_lang = detect_source_lang([src])
    rules = load_rules(proj)
    pre_src, saved_dnt = apply_pre_rules(src, rules)

    glossary = load_json(proj.glossary_path, [])
    g_lines = [f"{g['name']}={g['zh']}" for g in glossary if isinstance(g, dict) and g.get("name") and g.get("zh")][:40]
    terms = load_json(proj.terms_path, {})
    t_lines = [f"{k}={v}" for k, v in list(terms.items())[:40] if k and v] if isinstance(terms, dict) else []
    hint = ""
    if g_lines:
        hint += "角色译名：" + "，".join(g_lines) + "\n"
    if t_lines:
        hint += "固定术语：" + "，".join(t_lines) + "\n"
    item = {"id": "0", "src": pre_src}
    if old_dst:
        item["old_dst"] = old_dst
    if note:
        item["last_error"] = f"用户修改要求：{note}"
    msgs = [
        {"role": "system", "content": build_system_prompt(cfg, src_lang)},
        {"role": "user", "content": (
            f"{hint}请重新精翻下面这一句，严格保留所有占位符和标签，只输出 JSON 数组 [{{\"id\":\"0\",\"dst\":\"译文\"}}]：\n"
            + json.dumps([item], ensure_ascii=False)
        )},
    ]
    rt_cfg = dict(cfg)
    rt_cfg["timeout"] = min(int(cfg.get("timeout") or 30), 25)
    raw = call_llm(rt_cfg, msgs)
    by_id = parse_json_array(raw)
    dst = (by_id.get("0") or "").strip()
    dst = apply_post_rules(dst, rules, saved_dnt)
    err = validate(src, dst, engine=engine, source_lang=src_lang)
    if err:
        raise ValueError(f"重翻结果未通过校验：{err}")
    proj.update_cache({src: dst}, source="llm", status="reviewed", respect_locked=False)
    return {"src": src, "dst": dst}
