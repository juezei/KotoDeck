"""B3 独立校对管线：使用独立校对模型按场景上下文、角色语气、章节摘要与锁定译名审校已有初翻。"""
from __future__ import annotations

import json
import os

from core.common import detect_source_lang, load_json, validate
from core.llm import call_llm_with_usage
from core.rules import apply_post_rules, apply_pre_rules, load_rules
from core.translation.budget import BudgetGuard, record_actual_usage, resolve_model_pricing
from core.translation.name_enforcement import (
    NAME_LOCK_PROMPT_RULE,
    build_locked_name_hints,
    check_locked_names_in_line,
)
from core.translation.name_locks import load_name_locks
from core.translation.prompt_registry import tracked_call
from core.translation.quality_presets import get_style_preset_instruction
from core.translation.scene_summary import load_scene_summary_texts
from core.translation.translation_jobs import _speaker_label
from core.translation.translation_protocol import Hints, is_refusal_text, parse_json_array

PROOFREAD_BATCH_SYSTEM_PROMPT = """你是专业的视觉小说/游戏本地化终审校对员。请结合章节摘要、角色语气设定、术语表和上下文，对已有中文初翻（draft_dst）进行审校润色。
输入 JSON 字段说明：
- chapter_summary：当前章节/场景剧情摘要；characters：角色固定译名、语气与称谓；terms / locked_names：必须严格遵守的固定译名。
- lines：包含 id、speaker、src（原文）、draft_dst（初翻译文）；若存在 qa_issue 则表示初翻触发了质检告警。
严格要求：
1. 若初翻已经自然准确且符合角色语气与术语规范，保持原译文不变即可，不要为改而改。
2. 必须修正：人物语气偏差、称谓/人名与术语不一致、翻译腔或生硬直译、标点与上下文不连贯。
3. 严禁改动、删漏或新增任何游戏控制符与占位符（如 [mc]、{i}、\\N[1]、__DNT0__），保留原文换行。
4. 只输出 JSON 数组：[{"id": "1", "dst": "审校后译文"}, ...]，每个输入 id 都必须返回。"""


def build_proofread_system_prompt(cfg: dict, *, has_locked_names: bool = False) -> str:
    base = PROOFREAD_BATCH_SYSTEM_PROMPT
    style_inst = get_style_preset_instruction(cfg)
    if style_inst:
        base += f"\n\n{style_inst}"
    if has_locked_names:
        base += NAME_LOCK_PROMPT_RULE
    extra = (cfg.get("custom_prompt") or "").strip()
    if extra:
        base += f"\n\n补充校对要求：\n{extra}"
    return base


def proofread_project(
    proj,
    cfg: dict,
    *,
    scope_scenes: list[str] | None = None,
    only_issues: bool = False,
    respect_locked: bool = True,
    batch_size: int = 20,
    progress_cb=None,
    stop_event=None,
) -> dict:
    """对项目已有译文执行独立校对，保护人工锁定项，校验控制符与锁名并记录实际费用。"""
    dc = load_json(proj.contexts_path, {"scenes": []})
    scenes = dc.get("scenes") if isinstance(dc, dict) else []
    cache = proj.load_cache()
    locked_keys = proj.get_locked_keys() if respect_locked else set()
    qa_map = {
        x.get("src"): x.get("detail", "")
        for x in (load_json(proj.qa_path, {}).get("issues") or [])
        if isinstance(x, dict) and x.get("src")
    }
    hints = Hints(load_json(proj.glossary_path, []), load_json(proj.terms_path, {}))
    name_locks = load_name_locks(proj)
    has_locks = any(r.get("locked", True) for r in name_locks)
    summaries = load_scene_summary_texts(proj)
    rules = load_rules(proj)

    engine = (proj.meta.get("engine") or "").strip().lower() or None
    src_lang = (cfg.get("source_lang") or proj.meta.get("source_lang") or "auto").strip().lower()
    if src_lang == "auto":
        samples = [e["text"] for sc in scenes[:6] for e in sc.get("entries", [])[:30] if isinstance(e, dict) and e.get("text")]
        src_lang = detect_source_lang(samples)

    scope_set = {str(x).strip() for x in scope_scenes if str(x).strip()} if scope_scenes else None
    bs = max(1, int(batch_size or cfg.get("batch_size") or 20))
    pricing = resolve_model_pricing(cfg)
    budget = BudgetGuard(pricing, float(cfg.get("budget_limit_cny") or 0.0), stop_event=stop_event)

    # 收集待校对的场景批次（去重原文）
    batches: list[dict] = []
    seen_srcs: set[str] = set()
    skipped_locked = 0
    for idx, sc in enumerate(scenes or []):
        if not isinstance(sc, dict):
            continue
        sid = str(sc.get("scene_id") or sc.get("id") or f"scene_{idx}")
        if scope_set is not None and sid not in scope_set:
            continue
        scene_rows = []
        for e in sc.get("entries") or []:
            if not isinstance(e, dict):
                continue
            src = str(e.get("text") or "")
            if not src or src in seen_srcs:
                continue
            draft = cache.get(src, "")
            if not draft:
                continue
            seen_srcs.add(src)
            if respect_locked and src in locked_keys:
                skipped_locked += 1
                continue
            if only_issues and src not in qa_map:
                continue
            scene_rows.append({
                "src": src,
                "draft_dst": draft,
                "speaker": _speaker_label(e),
                "speaker_var": e.get("speaker_var", ""),
                "qa_issue": qa_map.get(src, ""),
            })
        for k in range(0, len(scene_rows), bs):
            batches.append({
                "scene_id": sid,
                "summary": summaries.get(sid, ""),
                "rows": scene_rows[k : k + bs],
            })

    total_batches = len(batches)
    checked = revised = unchanged = failed = 0
    revised_map: dict[str, str] = {}
    conflicts: list[dict] = []
    sys_prompt = build_proofread_system_prompt(cfg, has_locked_names=has_locks)

    for b_idx, batch in enumerate(batches, start=1):
        if stop_event and stop_event.is_set():
            break
        rows = batch["rows"]
        dnt_map = {}
        payload_lines = []
        for idx_in_b, row in enumerate(rows, start=1):
            key = str(idx_in_b)
            pre_src, saved_dnt = apply_pre_rules(row["src"], rules, context={"scene_id": batch["scene_id"], "speaker": row["speaker"]})
            if saved_dnt:
                dnt_map[key] = saved_dnt
            item = {
                "id": key,
                "speaker": row["speaker"],
                "src": pre_src,
                "draft_dst": row["draft_dst"],
            }
            if row["qa_issue"]:
                item["qa_issue"] = row["qa_issue"]
            payload_lines.append(item)

        hint_entries = [{"text": r["src"], "speaker": r["speaker"], "speaker_var": r["speaker_var"]} for r in rows]
        chars, terms = hints.build(hint_entries)
        locked_names = build_locked_name_hints(hint_entries, name_locks, engine=engine)

        user_payload: dict = {"scene": batch["scene_id"], "lines": payload_lines}
        if batch["summary"]:
            user_payload["chapter_summary"] = batch["summary"]
        if chars:
            user_payload["characters"] = chars
        if terms:
            user_payload["terms"] = terms
        if locked_names:
            user_payload["locked_names"] = locked_names

        msgs = [
            {"role": "system", "content": sys_prompt},
            {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False, indent=1)},
        ]
        try:
            raw_out, u = tracked_call(proj, cfg, msgs, call_llm_with_usage, "proofread", src_lang)
            budget.record_usage(u)
            got = parse_json_array(raw_out)
        except Exception:
            failed += len(rows)
            continue

        batch_updates: dict[str, str] = {}
        for idx_in_b, row in enumerate(rows, start=1):
            key = str(idx_in_b)
            src = row["src"]
            draft = row["draft_dst"]
            checked += 1
            new_dst = got.get(key)
            if new_dst is None or is_refusal_text(new_dst):
                failed += 1
                continue
            new_dst = apply_post_rules(new_dst, rules, dnt_map.get(key), context={"scene_id": batch["scene_id"], "speaker": row["speaker"]})
            if src == src.strip():
                new_dst = new_dst.strip()
            if validate(src, new_dst, engine=engine, source_lang=src_lang):
                failed += 1
                continue
            if has_locks:
                n_confs = check_locked_names_in_line(src, new_dst, name_locks, engine=engine, speaker=row["speaker"])
                if n_confs:
                    conflicts.extend(n_confs)
                    failed += 1
                    continue
            if new_dst != draft:
                batch_updates[src] = new_dst
                revised_map[src] = new_dst
                revised += 1
            else:
                unchanged += 1

        if batch_updates:
            proj.update_cache(batch_updates, source="proofread", status="auto", respect_locked=respect_locked, return_dict=False)

        if progress_cb:
            progress_cb({
                "phase": "proofread",
                "done_jobs": b_idx,
                "total_jobs": total_batches,
                "percent": int(round(b_idx / total_batches * 100)) if total_batches else 100,
                "checked": checked,
                "revised": revised,
                "failed": failed,
                "actual_cost_cny": budget.actual_cost_cny,
            })

    snap = budget.snapshot()
    rec = record_actual_usage(
        proj, snap["usage"], pricing, run_kind="proofread",
        translated=revised, failed=failed, paused_by_budget=snap["paused"],
    )
    return {
        "checked": checked,
        "revised": revised,
        "unchanged": unchanged,
        "failed": failed,
        "skipped_locked": skipped_locked,
        "name_conflicts": conflicts,
        "usage": snap["usage"],
        "actual_cost_cny": rec["cost_cny"],
        "pricing": pricing,
        "paused_by_budget": snap["paused"],
        "pause_reason": snap["pause_reason"],
        "model": str(cfg.get("model") or ""),
        "partial_failure": bool(failed or conflicts or snap["paused"]),
    }
