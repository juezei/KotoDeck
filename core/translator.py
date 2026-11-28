"""上下文翻译管线（可供 CLI 与本地 Web 服务共用，支持实时进度回调）。"""
import json
import math
import os
import random
import re
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed

from core.common import TOKEN_RE, google_translate, load_json, save_json, validate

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


class NonRetryableHTTP(Exception):
    pass


def call_llm(cfg, messages):
    url = cfg["api_base"].rstrip("/") + "/chat/completions"
    body = json.dumps({
        "model": cfg["model"],
        "messages": messages,
        "temperature": cfg.get("temperature", 0.3),
    }).encode("utf-8")
    headers = {"Content-Type": "application/json", "Authorization": f"Bearer {cfg['api_key']}"}
    retries = cfg.get("http_retries", 5)
    timeout = cfg.get("timeout", 90)
    last_err = None
    for attempt in range(retries):
        wait = min(60, 2 ** attempt * 2) + random.uniform(0, 1)
        try:
            req = urllib.request.Request(url, data=body, headers=headers, method="POST")
            opener = (urllib.request.build_opener(urllib.request.ProxyHandler({}))
                      if ("127.0.0.1" in url or "localhost" in url) else urllib.request.build_opener())
            with opener.open(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            return data["choices"][0]["message"].get("content") or ""
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:300]
            last_err = f"HTTP {e.code}: {detail}"
            if e.code in (401, 403, 404):
                raise NonRetryableHTTP(last_err)
            ra = e.headers.get("Retry-After") if e.headers else None
            if ra and ra.isdigit():
                wait = max(wait, int(ra))
        except Exception as e:
            last_err = f"{type(e).__name__}: {e}"
        if attempt < retries - 1:
            time.sleep(wait)
    raise RuntimeError(f"接口请求失败（已重试 {retries} 次）：{last_err}")


def parse_json_array(raw_text):
    text = (raw_text or "").strip()
    if not text:
        raise ValueError("模型空返（可能触发风控）")
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if m:
        text = m.group(1).strip()
    s, e = text.find("["), text.rfind("]")
    if s != -1 and e > s:
        text = text[s:e + 1]
    arr = json.loads(text)
    return {str(x["id"]): x["dst"] for x in (arr if isinstance(arr, list) else [])
            if isinstance(x, dict) and "id" in x and isinstance(x.get("dst"), str)}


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


def build_jobs(dc, ui, cache, cfg):
    batch_size = cfg.get("batch_size", 30)
    window = cfg.get("window", 50)
    ui_bs = cfg.get("ui_batch_size", 40)
    short_freq = cfg.get("short_freq", 5)

    freq, owner = Counter(), {}
    for sc in dc.get("scenes", []):
        for e in sc.get("entries", []):
            freq[e["text"]] += 1
            owner.setdefault(e["text"], e["id"])
    for x in ui.get("items", []):
        owner.setdefault(x["text"], x["id"])

    short_pool = [t for t, c in freq.items() if short_freq > 0 and c >= short_freq and t not in cache and _is_short(t)]
    short_set = set(short_pool)
    need = lambda e: e["text"] not in cache and e["text"] not in short_set and owner[e["text"]] == e["id"]

    jobs = [{"kind": "short_common", "label": f"short_{k}", "items": short_pool[k:k + ui_bs]}
            for k in range(0, len(short_pool), ui_bs)]
    for sc in dc.get("scenes", []):
        batches = []
        for br, seg in _split_branches(sc.get("entries", [])):
            i = 0
            while i < len(seg):
                j, pend = i, set()
                while j < len(seg) and len(pend) < batch_size and j - i < window:
                    if need(seg[j]):
                        pend.add(seg[j]["id"])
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
    def __init__(self, proj, cfg, cache, hints, stop_event=None):
        self.proj, self.cfg, self.cache, self.hints = proj, cfg, cache, hints
        self.lock = threading.Lock()
        self.stop = stop_event or threading.Event()
        self.unsaved = self.batches = self.translated = 0
        self.failed, self.google_used = {}, {}

    def get(self, src):
        with self.lock:
            return self.cache.get(src)

    def commit(self, mapping):
        with self.lock:
            self.cache.update(mapping)
            self.translated += len(mapping)
            self.unsaved += len(mapping)
            for s in mapping:
                self.failed.pop(s, None)
            if self.unsaved >= self.cfg.get("save_every", 50):
                self.proj.save_cache(self.cache)
                self.unsaved = 0

    def save(self):
        with self.lock:
            self.proj.save_cache(self.cache)
            self.unsaved = 0

    def _slot(self):
        lim = self.cfg.get("limit", 0)
        with self.lock:
            if self.stop.is_set() or (lim and self.batches >= lim):
                return False
            self.batches += 1
            return True

    def _translate_items(self, items, build_payload):
        pending, fb, reasons = list(items), {}, {}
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
                    msgs = [{"role": "system", "content": SYSTEM_PROMPT},
                            {"role": "user", "content": json.dumps(build_payload({it["key"] for it in chunk}, fb), ensure_ascii=False, indent=1)}]
                    got = parse_json_array(call_llm(self.cfg, msgs))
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
                    if src == src.strip():
                        dst = dst.strip()
                    err = validate(src, dst)
                    if err:
                        fb[key] = reasons[key] = err
                        nxt.append(it)
                    else:
                        ok[src] = dst
                if ok:
                    self.commit(ok)
            pending = nxt
        if pending and not self.stop.is_set() and self.cfg.get("google_fallback", True):
            still, g_ok = [], {}
            for it in pending:
                src, dst, g_err = it["src"], None, None
                for _ in range(2):
                    try:
                        dst = google_translate(src)
                        g_err = validate(src, dst)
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
                self.commit(g_ok)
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
                    if row["id"] in b["pending"] and self.get(row["text"]) is None:
                        k = str(len(items) + 1)
                        items.append({"key": k, "src": row["text"]})
                        i2k[row["id"]] = k
                if not items:
                    continue
                chars, terms = self.hints.build(hist + win + nxt)
                def _bp(ak, fb, hist=hist, win=win, nxt=nxt, b=b, i2k=i2k, chars=chars, terms=terms):
                    p = {"scene": job["label"]}
                    if b["branch"]: p["branch"] = b["branch"]
                    if chars: p["characters"] = chars
                    if terms: p["terms"] = terms
                    if hist: p["previous_lines"] = [{"speaker": _speaker_label(h), "src": h["text"], "dst": self.get(h["text"]) or ""} for h in hist]
                    lines = []
                    for r in win:
                        k, d = i2k.get(r["id"]), {"speaker": _speaker_label(r), "src": r["text"]}
                        if k in ak:
                            d["id"] = k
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
                items = [{"key": str(i + 1), "src": s} for i, s in enumerate(job["items"]) if self.get(s) is None]
                cat = "高频通用短句：请给出多场景通用的中性译法"
            elif kind == "retranslate":
                items = [{"key": str(i + 1), **x} for i, x in enumerate(job["items"])]
                cat = "定向修正/润色：请按 last_error 修正或润色 old_dst，保留占位符与固定人名"
            else:
                items = [{"key": str(i + 1), "src": x["text"], "type": x.get("type", "ui")} for i, x in enumerate(job["items"]) if self.get(x["text"]) is None]
                cat = f"游戏界面 / 按钮 / 提示 ({job['label']})"
            if not items:
                return
            chars, terms = self.hints.build([{"text": it["src"]} for it in items])
            def _bp2(ak, fb, items=items, chars=chars, terms=terms, cat=cat):
                lines = []
                for it in items:
                    if it["key"] not in ak: continue
                    row = {"id": it["key"], "src": it["src"]}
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
    jobs = build_retranslate_jobs(cfg["retranslate"], cache, cfg) if cfg.get("retranslate") else build_jobs(dc, ui, cache, cfg)
    total_items = sum(j["size"] for j in jobs)
    if progress_cb:
        progress_cb({"phase": "start", "total_jobs": len(jobs), "total_items": total_items, "done_jobs": 0, "translated": 0, "failed": 0})
    if not jobs:
        return {"translated": 0, "failed": 0, "google_fallback": 0, "cache_size": len(cache)}

    tr = Translator(proj, cfg, cache, hints, stop_event=stop_event)
    done = 0
    pool = ThreadPoolExecutor(max_workers=cfg.get("workers", 4))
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
                             "done_jobs": done, "translated": tr.translated, "failed": len(tr.failed), "google_fallback": len(tr.google_used)})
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
    return {"translated": tr.translated, "failed": len(tr.failed), "google_fallback": len(tr.google_used), "cache_size": len(tr.cache)}
