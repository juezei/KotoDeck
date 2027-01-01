"""Per-job prompt construction and contextual translation dispatch."""
from .name_enforcement import build_locked_name_hints
from .translation_jobs import _speaker_label, scene_window


class TranslationWorker:
    def run(self, job):
        kind = job["kind"]
        ran = False
        if kind == "scene":
            for b in job["batches"]:
                if not self._slot():
                    return ran
                ran = True
                seg, s, e = b["seg"], b["start"], b["end"]
                hist, win, nxt = scene_window(b, self.cfg)
                items, i2k = [], {}
                for idx_in_win, row in enumerate(win):
                    abs_idx = s + idx_in_win
                    prev_s = row.get('translation_prev_src',
                                     row.get("context_prev_src", seg[abs_idx - 1]["text"] if abs_idx > 0 else ""))
                    next_s = row.get('translation_next_src',
                                     row.get("context_next_src", seg[abs_idx + 1]["text"] if abs_idx + 1 < len(seg) else ""))
                    spk = _speaker_label(row)
                    ctx_meta = {
                        "speaker": spk,
                        "scene_id": job["label"],
                        "prev_src": prev_s,
                        "next_src": next_s,
                        "scope": "dialogue" if spk else "narration",
                    }
                    if abs_idx in b["pending"] and not self.is_done(row["text"]):
                        ctx_hit = self.proj.resolve_cached(
                            row["text"], speaker=spk, scene_id=job["label"],
                            prev_src=prev_s, next_src=next_s,
                            engine=self.engine or "", source_lang=self.source_lang,
                        )
                        if self.cfg.get('translation_scope') in ('full', 'changed') and ctx_hit and ctx_hit.get('tier') == 'context_locked':
                            continue
                        if self.preserve_names_retranslate:
                            if ctx_hit and ctx_hit.get("tier") == "context_locked":
                                self.commit({row["text"]: ctx_hit["dst"]}, source=ctx_hit.get("source", "manual"))
                                continue
                        elif not self.polish_all and self.cfg.get('translation_scope') not in ('full', 'changed'):
                            if ctx_hit and ctx_hit.get("tier") in ("context_locked", "context_auto"):
                                self.commit({row["text"]: ctx_hit["dst"]}, source=ctx_hit.get("source", "llm"))
                                continue
                        k = str(len(items) + 1)
                        it = {"key": k, "src": row["text"], "_ctx": ctx_meta}
                        include_old = self.polish_all or (self.preserve_names_retranslate and self.keep_old_style)
                        if include_old and self.get(row["text"]):
                            it["old_dst"] = self.get(row["text"])
                        items.append(it)
                        i2k[idx_in_win] = k
                if not items:
                    continue
                chars, terms = self.hints.build(hist + win + nxt)
                locked_names = build_locked_name_hints(hist + win + nxt, self.name_locks, engine=self.engine)
                ch_summary = (getattr(self, "scene_summaries", None) or {}).get(job["label"], "")
                def _bp(ak, fb, hist=hist, win=win, nxt=nxt, b=b, i2k=i2k, chars=chars, terms=terms, locked_names=locked_names, ch_summary=ch_summary, items=items):
                    p = {"scene": job["label"]}
                    if b["branch"]: p["branch"] = b["branch"]
                    if ch_summary: p["chapter_summary"] = ch_summary
                    if chars: p["characters"] = chars
                    if terms: p["terms"] = terms
                    if locked_names: p["locked_names"] = locked_names
                    if hist: p["previous_lines"] = [{"speaker": _speaker_label(h), "src": h["text"], "dst": self.get_context_ref(h["text"])} for h in hist]
                    old_map = {x["key"]: x.get("old_dst", "") for x in items}
                    pre_map = {x["key"]: x.get("_pre_src", x["src"]) for x in items}
                    lines = []
                    for idx, r in enumerate(win):
                        k, d = i2k.get(idx), {"speaker": _speaker_label(r), "src": r["text"]}
                        if k in ak:
                            d["id"] = k
                            d["src"] = pre_map.get(k, r["text"])
                            if old_map.get(k): d["old_dst"] = old_map[k]
                            if k in fb: d["last_error"] = fb[k]
                        else:
                            ref_dst = self.get_context_ref(r["text"])
                            if ref_dst:
                                d["dst"] = ref_dst
                        lines.append(d)
                    p["lines"] = lines
                    if nxt: p["next_lines"] = [{"speaker": _speaker_label(x), "src": x["text"]} for x in nxt]
                    return p
                sess_key = (job["label"], "retranslate_names" if self.preserve_names_retranslate else ("polish" if self.polish_all else "translate"))
                self._translate_items(items, _bp, session_key=sess_key, batch_span=(s, e))
            return ran
        else:
            if not self._slot():
                return False
            ran = True
            include_old = self.polish_all or (self.preserve_names_retranslate and self.keep_old_style)
            if kind == "short_common":
                items = []
                for i, s in enumerate(job["items"]):
                    if not self.is_done(s):
                        it = {"key": str(len(items) + 1), "src": s}
                        if include_old and self.get(s): it["old_dst"] = self.get(s)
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
                        if include_old and self.get(x["text"]): it["old_dst"] = self.get(x["text"])
                        items.append(it)
                cat = f"游戏界面 / 按钮 / 提示 ({job['label']})"
            if not items:
                return ran
            chars, terms = self.hints.build([{"text": it["src"]} for it in items])
            locked_names = build_locked_name_hints([{"text": it["src"]} for it in items], self.name_locks, engine=self.engine)
            def _bp2(ak, fb, items=items, chars=chars, terms=terms, locked_names=locked_names, cat=cat):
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
                if locked_names: p["locked_names"] = locked_names
                return p
            role_cfg = getattr(self, "ui_cfg", None) if kind in ("ui", "short_common") else None
            self._translate_items(items, _bp2, call_cfg=role_cfg)
            return ran
