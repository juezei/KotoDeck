"""B3 固定样本翻译质量对比评估：比较术语一致性、控制符错误、人工返工量与实际费用。"""
from __future__ import annotations

from core.translation.budget import calculate_actual_cost, resolve_model_pricing
from core.translation.prompt_registry import evaluate_project_quality


def compare_quality_runs(
    proj,
    candidates: list[dict],
    *,
    reviewed_cache: dict[str, str] | None = None,
) -> dict:
    """在固定项目样本上依次评估多个候选译文方案并输出对比报告（不污染原项目词库）。

    每个 candidate 需包含:
    - label: 方案名称（如 "baseline" / "b3_enhanced"）
    - cache: 该方案生成的 {src: dst} 译文映射
    - usage: 实际 token 用量字典（可选）
    - cfg / pricing: 模型配置或单价字典（可选）
    """
    if not candidates:
        return {"runs": [], "best_label": "", "deltas": {}}

    orig_cache = proj.load_cache()
    orig_meta = proj.get_cache_meta()
    runs: list[dict] = []

    try:
        for cand in candidates:
            label = str(cand.get("label") or f"run_{len(runs) + 1}")
            cache_map = cand.get("cache") if isinstance(cand.get("cache"), dict) else {}
            usage = cand.get("usage") if isinstance(cand.get("usage"), dict) else {}
            pricing = cand.get("pricing") if isinstance(cand.get("pricing"), dict) else resolve_model_pricing(cand.get("cfg") or {})

            proj.save_cache(cache_map)
            ev = evaluate_project_quality(
                proj,
                reviewed_cache=reviewed_cache,
                usage=usage,
            )
            cost_cny = calculate_actual_cost(usage, pricing)
            total_lines = max(1, int(ev.get("total_unique") or len(cache_map) or 1))
            term_issues = int(ev.get("name_consistency_issues") or 0)
            token_errors = int(ev.get("token_issues") or 0)
            term_consistency_pct = round(max(0.0, (1.0 - term_issues / total_lines) * 100.0), 2)

            runs.append({
                "label": label,
                "total_lines": int(ev.get("total_unique") or 0),
                "qa_score": ev.get("score"),
                "term_issues": term_issues,
                "term_consistency_pct": term_consistency_pct,
                "token_errors": token_errors,
                "human_rework_count": ev.get("rework_count"),
                "human_rework_rate_pct": ev.get("rework_rate_pct"),
                "cost_cny": cost_cny,
                "usage": dict(usage),
                "pricing_label": pricing.get("label", ""),
            })
    finally:
        # 完整还原原项目词库及其锁定状态
        proj.save_cache(orig_cache)
        locked_restore = {
            k: orig_cache[k]
            for k, m in orig_meta.items()
            if k in orig_cache and (m.get("status") == "locked" or m.get("source") == "manual")
        }
        if locked_restore:
            proj.update_cache(locked_restore, source="manual", status="locked", respect_locked=False, return_dict=False)

    base = runs[0]
    deltas: dict[str, dict] = {}
    for r in runs[1:]:
        rework_delta = None
        if base["human_rework_rate_pct"] is not None and r["human_rework_rate_pct"] is not None:
            rework_delta = round(r["human_rework_rate_pct"] - base["human_rework_rate_pct"], 2)
        deltas[r["label"]] = {
            "term_issues_delta": r["term_issues"] - base["term_issues"],
            "token_errors_delta": r["token_errors"] - base["token_errors"],
            "human_rework_rate_delta": rework_delta,
            "cost_cny_delta": round(r["cost_cny"] - base["cost_cny"], 4),
        }

    # 按控制符零错误、术语错误最少、返工率最低、费用最低综合排序
    def _rank(r: dict):
        rework = r["human_rework_rate_pct"] if r["human_rework_rate_pct"] is not None else 999.0
        return (r["token_errors"], r["term_issues"], rework, r["cost_cny"])

    best = min(runs, key=_rank)
    return {
        "baseline_label": base["label"],
        "best_label": best["label"],
        "runs": runs,
        "deltas": deltas,
    }
