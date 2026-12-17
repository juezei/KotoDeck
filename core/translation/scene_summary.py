"""B3 章节/场景剧情摘要生成与持久化，供翻译与独立校对阶段注入上下文语境。"""
from __future__ import annotations

import json
import os
import re
import time

from core.common import load_json, save_json
from core.llm import call_llm_with_usage
from core.translation.budget import record_actual_usage, resolve_model_pricing

SCENE_SUMMARIES_FILENAME = "scene_summaries.json"
SCENE_SUMMARIES_SCHEMA_VERSION = 1

SCENE_SUMMARY_PROMPT = """你是视觉小说剧情整理助手。请根据给出的场景抽样台词，用简洁中文总结本场景的剧情背景、出场人物关系与情绪氛围。
严格要求：
1. 控制在 40~100 字以内，只陈述台词中可确认的信息，不要凭空捏造剧情。
2. 若输入给出了 characters 固定中文名，摘要中人名必须与之保持一致。
3. 只输出合法 JSON 对象：{"summary": "一句话或两句话的场景摘要"}，不要任何多余解释。"""


def scene_summaries_path(proj) -> str:
    return os.path.join(proj.dir, SCENE_SUMMARIES_FILENAME)


def load_scene_summaries(proj) -> dict[str, dict]:
    """返回 {scene_id: {"summary": str, "updated_at": int, "model": str}}。"""
    p = scene_summaries_path(proj)
    if not os.path.isfile(p):
        return {}
    raw = load_json(p, {})
    items = raw.get("summaries") if isinstance(raw, dict) else {}
    if not isinstance(items, dict):
        return {}
    out: dict[str, dict] = {}
    for sid, val in items.items():
        if not isinstance(sid, str) or not sid.strip():
            continue
        if isinstance(val, str) and val.strip():
            out[sid] = {"summary": val.strip(), "updated_at": 0, "model": ""}
        elif isinstance(val, dict) and str(val.get("summary") or "").strip():
            out[sid] = {
                "summary": str(val["summary"]).strip(),
                "updated_at": int(val.get("updated_at") or 0),
                "model": str(val.get("model") or ""),
            }
    return out


def load_scene_summary_texts(proj) -> dict[str, str]:
    return {sid: row["summary"] for sid, row in load_scene_summaries(proj).items() if row.get("summary")}


def save_scene_summaries(proj, summaries: dict) -> dict[str, dict]:
    now = int(time.time())
    clean: dict[str, dict] = {}
    for sid, val in (summaries or {}).items():
        if not isinstance(sid, str) or not sid.strip():
            continue
        if isinstance(val, str):
            txt = val.strip()
            if txt:
                clean[sid.strip()] = {"summary": txt, "updated_at": now, "model": "manual"}
        elif isinstance(val, dict):
            txt = str(val.get("summary") or "").strip()
            if txt:
                clean[sid.strip()] = {
                    "summary": txt,
                    "updated_at": int(val.get("updated_at") or now),
                    "model": str(val.get("model") or ""),
                }
    save_json(scene_summaries_path(proj), {
        "schema_version": SCENE_SUMMARIES_SCHEMA_VERSION,
        "updated_at": now,
        "summaries": clean,
    })
    return clean


def _sample_scene_dialogue(entries: list[dict], max_lines: int = 30) -> list[dict]:
    valid = [e for e in (entries or []) if isinstance(e, dict) and str(e.get("text") or "").strip()]
    if len(valid) <= max_lines:
        picked = valid
    else:
        step = len(valid) / max_lines
        picked = [valid[int(i * step)] for i in range(max_lines)]
    return [
        {"speaker": str(e.get("speaker") or ""), "text": str(e.get("text") or "").strip()[:160]}
        for e in picked
    ]


def _parse_summary_text(raw: str) -> str:
    txt = (raw or "").strip()
    m = re.search(r"```(?:json)?\s*([\s\S]*?)```", txt)
    if m:
        txt = m.group(1).strip()
    s, e = txt.find("{"), txt.rfind("}")
    if s != -1 and e > s:
        try:
            obj = json.loads(txt[s : e + 1])
            if isinstance(obj, dict) and isinstance(obj.get("summary"), str):
                return obj["summary"].strip()
        except Exception:
            pass
    return txt[:240].strip()


def generate_scene_summaries(
    proj,
    cfg: dict,
    *,
    force: bool = False,
    scene_ids: list[str] | None = None,
    max_lines_per_scene: int = 30,
    progress_cb=None,
    stop_event=None,
) -> dict:
    """按场景抽样调用模型生成章节摘要，支持断点增量与多模型分工。"""
    dc = load_json(proj.contexts_path, {"scenes": []})
    scenes = dc.get("scenes") if isinstance(dc, dict) else []
    glossary = load_json(proj.glossary_path, []) if os.path.isfile(proj.glossary_path) else []
    char_names = {
        str(c.get("name") or "").strip(): str(c.get("zh") or "").strip()
        for c in glossary
        if isinstance(c, dict) and (c.get("name") or "").strip() and (c.get("zh") or "").strip()
    }

    existing = load_scene_summaries(proj)
    filter_set = {str(x).strip() for x in scene_ids if str(x).strip()} if scene_ids else None

    targets = []
    for idx, sc in enumerate(scenes or []):
        if not isinstance(sc, dict):
            continue
        sid = str(sc.get("scene_id") or sc.get("id") or f"scene_{idx}")
        if filter_set is not None and sid not in filter_set:
            continue
        if not force and sid in existing:
            continue
        sample = _sample_scene_dialogue(sc.get("entries") or [], max_lines=max_lines_per_scene)
        if not sample:
            continue
        targets.append((sid, sample))

    total = len(targets)
    generated = 0
    failed = 0
    total_usage = {"prompt_tokens": 0, "completion_tokens": 0, "cached_tokens": 0}
    pricing = resolve_model_pricing(cfg)

    for i, (sid, sample) in enumerate(targets, start=1):
        if stop_event and stop_event.is_set():
            break
        payload = {"scene_id": sid, "lines": sample}
        if char_names:
            payload["characters"] = char_names
        msgs = [
            {"role": "system", "content": SCENE_SUMMARY_PROMPT},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ]
        try:
            from core.translation.prompt_registry import tracked_call
            raw, u = tracked_call(
                proj, cfg, msgs, call_llm_with_usage, "profiles", cfg.get("source_lang") or "auto"
            )
            if isinstance(u, dict):
                for k in ("prompt_tokens", "completion_tokens", "cached_tokens"):
                    total_usage[k] += int(u.get(k) or 0)
            summary_txt = _parse_summary_text(raw)
            if summary_txt:
                existing[sid] = {
                    "summary": summary_txt,
                    "updated_at": int(time.time()),
                    "model": str(cfg.get("model") or ""),
                }
                save_scene_summaries(proj, existing)
                generated += 1
            else:
                failed += 1
        except Exception:
            failed += 1

        if progress_cb:
            progress_cb({
                "phase": "scene_summaries",
                "done_jobs": i,
                "total_jobs": total,
                "percent": int(round(i / total * 100)) if total else 100,
                "generated": generated,
                "failed": failed,
            })

    rec = record_actual_usage(
        proj, total_usage, pricing, run_kind="scene_summary", translated=generated, failed=failed
    )
    return {
        "total_targets": total,
        "generated": generated,
        "failed": failed,
        "total_summaries": len(existing),
        "usage": total_usage,
        "actual_cost_cny": rec["cost_cny"],
        "model": str(cfg.get("model") or ""),
    }
