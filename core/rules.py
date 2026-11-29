"""项目级三层字典规则体系：译前替换（pre_replace）、禁翻表（dnt）、译后替换（post_replace）。"""
import os
import re

from core.common import load_json, save_json

EMPTY_RULES = {"pre_replace": [], "post_replace": [], "dnt": []}


def normalize_rules(data):
    if not isinstance(data, dict):
        return {"pre_replace": [], "post_replace": [], "dnt": []}
    out = {"pre_replace": [], "post_replace": [], "dnt": []}
    for sec in ("pre_replace", "post_replace"):
        for it in data.get(sec) or []:
            if isinstance(it, dict) and isinstance(it.get("src"), str) and it["src"]:
                out[sec].append({
                    "src": it["src"],
                    "dst": str(it.get("dst") or ""),
                    "regex": bool(it.get("regex", False)),
                })
    seen = set()
    for term in data.get("dnt") or []:
        if isinstance(term, str):
            t = term.strip()
            if t and t not in seen:
                seen.add(t)
                out["dnt"].append(t)
    return out


def load_rules(proj):
    path = getattr(proj, "rules_path", os.path.join(proj.dir, "rules.json"))
    return normalize_rules(load_json(path, EMPTY_RULES))


def save_rules(proj, data):
    norm = normalize_rules(data)
    path = getattr(proj, "rules_path", os.path.join(proj.dir, "rules.json"))
    save_json(path, norm)
    return norm


def _apply_replace_list(text, items):
    cur = text
    for it in items or []:
        src, dst = it.get("src", ""), it.get("dst", "")
        if not src:
            continue
        if it.get("regex"):
            try:
                cur = re.sub(src, dst, cur)
            except re.error:
                pass
        else:
            cur = cur.replace(src, dst)
    return cur


def apply_pre_rules(text, rules):
    """执行译前替换，并将禁翻词保护为占位符，返回 (处理后文本, 禁翻还原表)。"""
    if not isinstance(text, str) or not rules:
        return text, []
    cur = _apply_replace_list(text, rules.get("pre_replace"))
    saved = []
    dnt_list = sorted((rules.get("dnt") or []), key=len, reverse=True)
    for term in dnt_list:
        if term in cur:
            token = f"__DNT{len(saved)}__"
            saved.append((token, term))
            cur = cur.replace(term, token)
    return cur, saved


def apply_post_rules(text, rules, saved_dnt=None):
    """还原禁翻词占位符，并执行译后替换。"""
    if not isinstance(text, str):
        return text
    cur = text
    for token, term in saved_dnt or []:
        cur = cur.replace(token, term)
    if rules:
        cur = _apply_replace_list(cur, rules.get("post_replace"))
    return cur
