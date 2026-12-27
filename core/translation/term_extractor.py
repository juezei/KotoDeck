"""自动术语抽取（借鉴 KeywordGacha）：抽样游戏剧情/UI 文本，调用 LLM 提取专有名词并合并至 terms.json。"""
import json
import re

from core.common import load_json, save_json, unique_source_texts
from core.llm import call_llm

TERM_EXTRACT_PROMPT = """你是游戏本地化术语策划。请从给定的游戏文本样本中，抽取需要统一译名的专有名词（地名、组织名、招式/技能名、特殊道具名、世界观专有词，不要抽取普通日常词汇或已存在的词条）。
严格只输出 JSON 对象：{"原文术语": "建议中文译名", ...}，不要输出任何多余解释。"""


def _parse_json_obj(raw):
    text = (raw or "").strip()
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if m:
        text = m.group(1).strip()
    s, e = text.find("{"), text.rfind("}")
    if s != -1 and e > s:
        text = text[s:e + 1]
    obj = json.loads(text)
    return obj if isinstance(obj, dict) else {}


def sample_project_texts(proj, max_samples=160):
    dc = load_json(proj.contexts_path, {"scenes": []})
    ui = load_json(proj.ui_path, {"items": []})
    if dc.get("engine") == "Wolf RPG Editor":
        from core.library.wolf_extraction import translation_ui
        ui = translation_ui(ui)
    pool = [t for t in unique_source_texts(dc, ui) if isinstance(t, str) and 4 <= len(t.strip()) <= 240]
    if len(pool) <= max_samples:
        return pool
    step = len(pool) / max_samples
    return [pool[int(i * step)] for i in range(max_samples)]


def extract_terms(proj, cfg, max_samples=160, batch_size=60, progress_cb=None):
    samples = sample_project_texts(proj, max_samples=max_samples)
    if not samples:
        return {"added": 0, "total_terms": len(load_json(proj.terms_path, {}))}

    existing_terms = load_json(proj.terms_path, {})
    if not isinstance(existing_terms, dict):
        existing_terms = {}
    existing_lower = {k.lower() for k in existing_terms}
    for ch in load_json(proj.glossary_path, []):
        if isinstance(ch, dict) and ch.get("name"):
            existing_lower.add(str(ch["name"]).strip().lower())

    added = 0
    total_batches = (len(samples) + batch_size - 1) // batch_size
    for bi in range(total_batches):
        chunk = samples[bi * batch_size:(bi + 1) * batch_size]
        payload = {
            "existing_terms": list(existing_terms.keys())[:80],
            "samples": chunk,
        }
        msgs = [
            {"role": "system", "content": TERM_EXTRACT_PROMPT},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ]
        from core.translation.prompt_registry import tracked_call
        raw = tracked_call(proj, cfg, msgs, call_llm, "extract_terms", cfg.get("source_lang") or "auto")
        got = _parse_json_obj(raw)
        for k, v in got.items():
            ks, vs = str(k or "").strip(), str(v or "").strip()
            if not ks or not vs or len(ks) > 60 or ks == vs:
                continue
            if ks.lower() in existing_lower:
                continue
            existing_terms[ks] = vs
            existing_lower.add(ks.lower())
            added += 1
        if progress_cb:
            progress_cb({"done_batches": bi + 1, "total_batches": total_batches, "added": added})

    if added:
        save_json(proj.terms_path, existing_terms)
    return {"added": added, "total_terms": len(existing_terms)}
