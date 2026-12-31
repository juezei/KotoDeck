"""Batch scheduling, scene segmentation and multi-turn session state."""
import re
from collections import Counter

from core.common import TOKEN_RE, load_json


def _speaker_label(e):
    if e.get("role"):
        return e["role"]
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


def job_sources(job):
    if job['kind'] == 'scene':
        for batch in job['batches']:
            for index in sorted(batch['pending']):
                yield batch['seg'][index]['text']
    else:
        for item in job['items']:
            yield item if isinstance(item, str) else item.get('src') or item.get('text')


def scene_window(batch, cfg):
    seg, start, end = batch['seg'], batch['start'], batch['end']
    history, ahead = cfg.get('history', 5), cfg.get('lookahead', 3)
    return seg[max(0, start - history):start], seg[start:end], seg[end:end + ahead] if ahead > 0 else []


def build_jobs(dc, ui, cache, cfg, done_set=None):
    batch_size = max(1, int(cfg.get("batch_size") or 30))
    max_batch_chars = int(cfg.get("max_batch_chars") or 2200)
    window = max(cfg.get("window", 50), batch_size)
    ui_bs = cfg.get("ui_batch_size", 40)
    short_freq = cfg.get("short_freq", 5)
    skip_set = cache if done_set is None else done_set
    scope_scenes = set(cfg.get("scope_scenes") or [])
    scope_sources = set(cfg.get("scope_sources") or [])
    # An explicit empty upgrade diff means there are no new targets.
    if 'scope_sources' in cfg and not scope_sources:
        return []
    in_scope = lambda txt: (not scope_sources) or (txt in scope_sources)

    freq, owner, contextual = Counter(), {}, set()
    for sc in dc.get("scenes", []):
        sid = sc.get("scene_id") or sc.get("id") or ""
        if scope_scenes and sid not in scope_scenes:
            continue
        for e in sc.get("entries", []):
            if in_scope(e["text"]):
                if e.get('role'):
                    contextual.add(e['text'])
                freq[e["text"]] += 1
                owner.setdefault(e["text"], e)
    if not scope_scenes:
        for x in ui.get("items", []):
            if in_scope(x["text"]):
                owner.setdefault(x["text"], x)

    short_pool = [t for t, c in freq.items() if short_freq > 0 and c >= short_freq and t not in skip_set and t not in contextual and _is_short(t)]
    short_set = set(short_pool)
    need = lambda e: in_scope(e["text"]) and e["text"] not in skip_set and e["text"] not in short_set and owner.get(e["text"]) is e
    jobs = [{"kind": "short_common", "label": f"short_{k}", "items": short_pool[k:k + ui_bs]}
            for k in range(0, len(short_pool), ui_bs)]
    for sc in dc.get("scenes", []):
        sid = sc.get("scene_id") or sc.get("id") or ""
        if scope_scenes and sid not in scope_scenes:
            continue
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
                        # Reused extraction IDs must not turn context lines into targets.
                        pend.add(j)
                        chars += tlen
                    j += 1
                if pend:
                    batches.append({"branch": br, "seg": seg, "start": i, "end": j, "pending": pend})
                i = j
        if batches:
            jobs.append({"kind": "scene", "label": sid, "batches": batches})
    if not cfg.get("skip_ui") and not scope_scenes:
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
    # QA and Google intentionally include cached entries, but never repeat a completed batch on resume.
    seen, items = set(cfg.get('scope_completed') or ()), []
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
    if 'scope_sources' in cfg:
        allowed = set(cfg['scope_sources'] or [])
        items = [item for item in items if item['src'] in allowed]
    bs = max(1, int(cfg.get("batch_size") or 20))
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
