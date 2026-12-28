"""逐行隔离 KAG/Wolf 控制符。语料、缓存键和上下文定位始终使用原文。"""
import json
import re

from core.common import validate
from core.rules import apply_post_rules, apply_pre_rules

from .engine_tokens import ORDERED_TOKEN_RES, RENPY_RE
from .translation_protocol import parse_json_array

_MARKER = re.compile(r"__KD(?:\d+|REF)_\d+__")
_MARKER_ERROR = "控制符占位符缺失、重复、错序或来自其他行"


def _mask(text, rx, key):
    saved = {}

    def replace(match):
        marker = f"__KD{key}_{len(saved)}__"
        saved[marker] = match[0]
        return marker

    # 将原文里恰好长得像内部占位符的字面量一起保护，单次替换还原，避免递归展开。
    if _MARKER.search(text):
        rx = re.compile(f"{rx.pattern}|{_MARKER.pattern}", rx.flags)
    return rx.sub(replace, text), saved


def _restore(dst, saved):
    if _MARKER.findall(dst) != list(saved):
        return None
    return _MARKER.sub(lambda m: saved[m[0]], dst)


def prepare_line(item, engine, rules):
    src = item["src"]
    rx = ORDERED_TOKEN_RES.get(engine)
    if engine == 'renpy' and any(t.startswith('%') for t in RENPY_RE.findall(src)):
        rx = RENPY_RE
    if rx:
        src, item["_engine_tokens"] = _mask(src, rx, item["key"])
    item["_pre_src"], saved_dnt = apply_pre_rules(src, rules, context=item.get("_ctx"))
    return saved_dnt


def finish_line(item, dst, rules, saved_dnt, engine, source_lang, *, strip=True):
    dst = apply_post_rules(dst, rules, saved_dnt, context=item.get("_ctx"))
    if "_engine_tokens" in item:
        dst = _restore(dst, item["_engine_tokens"])
        if dst is None:
            return None, _MARKER_ERROR
    src = item["src"]
    if strip and src == src.strip():
        dst = dst.strip()
    return dst, validate(src, dst, engine=engine, source_lang=source_lang)


def protect_references(payload, engine):
    """正文在执行规则前已保护。旧译与原文共用编号，其余上下文使用独立编号。"""
    rx = ORDERED_TOKEN_RES.get(engine)
    if not rx:
        return payload

    def protect(value, key="REF"):
        if isinstance(value, str):
            return _mask(value, rx, key)[0]
        if isinstance(value, list):
            return [protect(v) for v in value]
        if isinstance(value, dict):
            result = {}
            for field, v in value.items():
                if field == "src" and "id" in value:
                    result[field] = v
                elif field in ("draft_dst", "old_dst"):
                    result[field] = protect(v, value.get("id", "REF"))
                else:
                    result[field] = protect(v)
            return result
        return value

    result = protect(payload)
    if any("id" in row and _MARKER.search(row.get("src", "")) for row in result.get("lines", [])):
        result["control_tokens"] = "每行须按原顺序逐字保留该行原文的 __KD…__ 占位符和包围的正文范围。"
    return result


def protect_runtime_call(engine, messages, call):
    """局内与单句重翻的用户消息以一行 JSON 数组结尾。保留原有回调和解析协议。"""
    rx = RENPY_RE if engine == 'renpy' else ORDERED_TOKEN_RES[engine]
    prefix, delimiter, raw = messages[-1]["content"].rpartition("\n")
    hints, separator, instruction = prefix.rpartition("\n")
    prefix = rx.sub("", hints) + separator + instruction
    rows = json.loads(raw)
    masks = {}
    for row in rows:
        field = "text" if "text" in row else "src"
        key = str(row["id"])
        row[field], masks[key] = _mask(row[field], rx, key)
        for field in ("old_dst", "last_error"):
            if field in row:
                row[field] = _mask(row[field], rx, row["id"])[0]
    content = prefix + delimiter + json.dumps(rows, ensure_ascii=False)
    protected = [*messages[:-1], {**messages[-1], "content": content}]
    got = parse_json_array(call(protected))
    restored = []
    for key, saved in masks.items():
        if key in got:
            dst = _restore(got[key], saved)
            if dst is not None:
                restored.append({"id": key, "dst": dst})
    return json.dumps(restored, ensure_ascii=False)


def call_with_protection(proj, cfg, messages, fn, kind):
    if kind not in ("runtime", "retranslate", "proofread", "profiles", "extract_terms"):
        return fn(cfg, messages)
    engine = str((getattr(proj, "meta", None) or {}).get("engine") or "").strip().lower()
    has_format = engine == 'renpy' and any(t.startswith('%') for t in RENPY_RE.findall(messages[-1]['content']))
    if engine in ORDERED_TOKEN_RES or has_format:
        content = messages[-1]["content"]
        if kind in ("profiles", "extract_terms"):
            samples = protect_references(json.loads(content), engine)
            messages = [*messages[:-1], {**messages[-1], "content": json.dumps(samples, ensure_ascii=False)}]
        elif not content.startswith("{"):
            # 批量翻译和校对使用结构化对象，在译前/译后规则外层保护；局内入口为带前缀的数组。
            return protect_runtime_call(engine, messages, lambda protected: fn(cfg, protected))
    return fn(cfg, messages)
