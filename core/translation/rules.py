"""项目级字典规则体系：译前替换（pre_replace）、禁翻表（dnt）、译后替换（post_replace）与条件词典（conditional）。"""
import os
import re

from core.common import load_json, save_json
from core.library.storage_migration import RULES_SCHEMA_VERSION, check_json_schema_version

EMPTY_RULES = {"pre_replace": [], "post_replace": [], "dnt": [], "conditional": []}


def _norm_cond_list(v):
    if isinstance(v, str):
        s = v.strip()
        return [s] if s else []
    if isinstance(v, list):
        return [str(x).strip() for x in v if isinstance(x, str) and x.strip()]
    return []


def normalize_rules(data):
    if not isinstance(data, dict):
        return {"pre_replace": [], "post_replace": [], "dnt": [], "conditional": []}
    out = {"pre_replace": [], "post_replace": [], "dnt": [], "conditional": []}
    for sec in ("pre_replace", "post_replace"):
        for it in data.get(sec) or []:
            if isinstance(it, dict) and isinstance(it.get("src"), str) and it["src"]:
                out[sec].append({
                    "src": it["src"],
                    "dst": str(it.get("dst") or ""),
                    "regex": bool(it.get("regex", False)),
                    "once": bool(it.get("once", False)),
                })
    seen = set()
    for term in data.get("dnt") or []:
        if isinstance(term, str):
            t = term.strip()
            if t and t not in seen:
                seen.add(t)
                out["dnt"].append(t)
    raw_cond = data.get("conditional") or data.get("rules") or []
    for it in raw_cond:
        if not isinstance(it, dict) or not isinstance(it.get("src"), str) or not it["src"]:
            continue
        phase = str(it.get("phase") or "pre").strip().lower()
        if phase not in ("pre", "post"):
            phase = "pre"
        scope = str(it.get("scope") or "global").strip().lower()
        if scope not in ("global", "dialogue", "narration", "ui"):
            scope = "global"
        cond_raw = it.get("condition") if isinstance(it.get("condition"), dict) else {}
        cond = {
            "contains": _norm_cond_list(cond_raw.get("contains")),
            "prev_contains": _norm_cond_list(cond_raw.get("prev_contains")),
            "next_contains": _norm_cond_list(cond_raw.get("next_contains")),
        }
        try:
            prio = int(it.get("priority") if it.get("priority") is not None else 100)
        except (TypeError, ValueError):
            prio = 100
        out["conditional"].append({
            "src": it["src"],
            "dst": str(it.get("dst") or ""),
            "phase": phase,
            "scope": scope,
            "speaker": str(it.get("speaker") or "").strip(),
            "scene": str(it.get("scene") or "").strip(),
            "condition": cond,
            "priority": prio,
            "regex": bool(it.get("regex", False)),
            "once": bool(it.get("once", False)),
            "enabled": bool(it.get("enabled", True)),
        })
    return out


def load_rules(proj):
    path = getattr(proj, "rules_path", os.path.join(proj.dir, "rules.json"))
    raw = load_json(path, EMPTY_RULES)
    check_json_schema_version(raw, "rules.json", RULES_SCHEMA_VERSION)
    return normalize_rules(raw)


def save_rules(proj, data):
    path = getattr(proj, "rules_path", os.path.join(proj.dir, "rules.json"))
    if os.path.isfile(path):
        check_json_schema_version(load_json(path, {}), "rules.json", RULES_SCHEMA_VERSION)
    check_json_schema_version(data, "rules.json", RULES_SCHEMA_VERSION)
    norm = normalize_rules(data)
    norm["schema_version"] = RULES_SCHEMA_VERSION
    save_json(path, norm)
    return norm


def _apply_one_replace(cur, it):
    src, dst = it.get("src", ""), it.get("dst", "")
    if not src:
        return cur
    once = bool(it.get("once", False))
    if it.get("regex"):
        try:
            return re.sub(src, dst, cur, count=1 if once else 0)
        except re.error:
            return cur
    return cur.replace(src, dst, 1) if once else cur.replace(src, dst)


def _apply_replace_list(text, items):
    cur = text
    for it in items or []:
        cur = _apply_one_replace(cur, it)
    return cur


def _match_conditional(rule, cur_text, context):
    if not rule.get("enabled", True):
        return False
    ctx = context if isinstance(context, dict) else {}
    scope = rule.get("scope", "global")
    if scope != "global":
        ctx_scope = str(ctx.get("scope") or "").strip().lower()
        if ctx_scope != scope:
            return False
    req_speaker = (rule.get("speaker") or "").strip().lower()
    if req_speaker:
        ctx_speaker = str(ctx.get("speaker") or "").strip().lower()
        if ctx_speaker != req_speaker:
            return False
    req_scene = (rule.get("scene") or "").strip().lower()
    if req_scene:
        ctx_scene = str(ctx.get("scene_id") or ctx.get("scene") or "").strip().lower()
        if req_scene not in ctx_scene:
            return False
    cond = rule.get("condition") if isinstance(rule.get("condition"), dict) else {}
    orig_src = str(ctx.get("orig_src") or cur_text)
    prev_src = str(ctx.get("prev_src") or "")
    next_src = str(ctx.get("next_src") or "")
    for kw in cond.get("contains") or []:
        if kw not in cur_text and kw not in orig_src:
            return False
    for kw in cond.get("prev_contains") or []:
        if kw not in prev_src:
            return False
    for kw in cond.get("next_contains") or []:
        if kw not in next_src:
            return False
    return True


def _apply_conditional_rules(text, rules, phase, context=None):
    conds = [r for r in (rules.get("conditional") or []) if r.get("phase") == phase]
    if not conds:
        return text
    # 按优先级降序、长词优先
    conds.sort(key=lambda r: (-int(r.get("priority", 100)), -len(r.get("src", ""))))
    cur = text
    for rule in conds:
        if _match_conditional(rule, cur, context):
            cur = _apply_one_replace(cur, rule)
    return cur


def apply_pre_rules(text, rules, context=None):
    """执行译前替换与条件词典，并将禁翻词保护为占位符，返回 (处理后文本, 禁翻还原表)。"""
    if not isinstance(text, str) or not rules:
        return text, []
    ctx = dict(context) if isinstance(context, dict) else {}
    ctx.setdefault("orig_src", text)
    cur = _apply_conditional_rules(text, rules, "pre", ctx)
    cur = _apply_replace_list(cur, rules.get("pre_replace"))
    saved = []
    dnt_list = sorted((rules.get("dnt") or []), key=len, reverse=True)
    for term in dnt_list:
        if term in cur:
            token = f"__DNT{len(saved)}__"
            saved.append((token, term))
            cur = cur.replace(term, token)
    return cur, saved


def apply_post_rules(text, rules, saved_dnt=None, context=None):
    """还原禁翻词占位符，并执行译后条件词典与全局译后替换。"""
    if not isinstance(text, str):
        return text
    cur = text
    for token, term in saved_dnt or []:
        cur = cur.replace(token, term)
    if rules:
        cur = _apply_conditional_rules(cur, rules, "post", context)
        cur = _apply_replace_list(cur, rules.get("post_replace"))
    return cur
