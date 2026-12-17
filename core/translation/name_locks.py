"""B0 人名译名候选提取、多译名冲突检测、批量确认与持久化锁定（跨版本沿用）。"""
from collections import Counter, defaultdict
import os
import re
import time

from core.common import load_json, save_json
from core.library.dict_preview import META_KEY_PREFIX, parse_dict_file

NAME_LOCKS_SCHEMA_VERSION = 1
NAME_LOCKS_FILENAME = "name_locks.json"
NAME_CONFLICTS_FILENAME = "name_conflicts.json"

VALID_KINDS = ("full_name", "short_name", "nickname", "honorific", "alias")
SYSTEM_SPEAKERS = {"", "旁白", "选项", "（接上句）", "narration", "centered", "choice", "extend", "system"}
HONORIFIC_SUFFIXES = (
    "お兄ちゃん", "お姉ちゃん", "お兄様", "お姉様", "先輩", "先生", "部長", "会長",
    "ちゃん", "くん", "さん", "さま", "様", "殿", "君", "氏",
)
HONORIFIC_RE = re.compile(r"(" + "|".join(map(re.escape, HONORIFIC_SUFFIXES)) + r")$")
KANA_ONLY_RE = re.compile(r"^[ぁ-ヿー・]+$")
CJK_NAME_RE = re.compile(r"[\u4e00-\u9fff]{1,6}")


def name_locks_path(proj) -> str:
    return os.path.join(proj.dir, NAME_LOCKS_FILENAME)


def name_conflicts_path(proj) -> str:
    return os.path.join(proj.dir, NAME_CONFLICTS_FILENAME)


def _infer_name_kind(src: str, base_name: str = "") -> str:
    s = (src or "").strip()
    if not s:
        return "alias"
    if KANA_ONLY_RE.fullmatch(s) and base_name and s != base_name and not s.startswith(base_name):
        return "nickname"
    if HONORIFIC_RE.search(s):
        return "honorific"
    if base_name and s != base_name and s in base_name and len(s) < len(base_name):
        return "short_name"
    if " " in s or "　" in s or "・" in s:
        return "full_name"
    return "full_name" if (not base_name or s == base_name) else "alias"


def load_name_locks(proj) -> list[dict]:
    """读取当前作品已保存的人名译名锁定列表（跨版本沿用）。"""
    path = name_locks_path(proj)
    if not os.path.isfile(path):
        return []
    raw = load_json(path, {})
    rows = raw.get("locks") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
    out = []
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        src = str(r.get("src") or "").strip()
        dst = str(r.get("dst") or "").strip()
        if not src or not dst:
            continue
        kind = str(r.get("kind") or "full_name").strip()
        if kind not in VALID_KINDS:
            kind = "alias"
        avoid = [str(x).strip() for x in (r.get("avoid_common_words") or []) if isinstance(x, str) and x.strip()]
        out.append({
            "src": src,
            "dst": dst,
            "kind": kind,
            "character": str(r.get("character") or src).strip(),
            "locked": bool(r.get("locked", True)),
            "source": str(r.get("source") or "manual").strip(),
            "ambiguous_word": bool(r.get("ambiguous_word", False)),
            "avoid_common_words": avoid,
            "note": str(r.get("note") or "").strip(),
            "updated_at": int(r.get("updated_at") or 0),
        })
    return out


def save_name_locks(proj, locks: list[dict]) -> list[dict]:
    now = int(time.time())
    dedup: dict[str, dict] = {}
    for r in locks or []:
        if not isinstance(r, dict):
            continue
        src = str(r.get("src") or "").strip()
        dst = str(r.get("dst") or "").strip()
        if not src or not dst:
            continue
        kind = str(r.get("kind") or _infer_name_kind(src)).strip()
        if kind not in VALID_KINDS:
            kind = "alias"
        avoid = [str(x).strip() for x in (r.get("avoid_common_words") or []) if isinstance(x, str) and x.strip()]
        dedup[src] = {
            "src": src,
            "dst": dst,
            "kind": kind,
            "character": str(r.get("character") or src).strip(),
            "locked": bool(r.get("locked", True)),
            "source": str(r.get("source") or "manual").strip(),
            "ambiguous_word": bool(r.get("ambiguous_word", False)),
            "avoid_common_words": avoid,
            "note": str(r.get("note") or "").strip(),
            "updated_at": int(r.get("updated_at") or now),
        }
    ordered = list(dedup.values())
    save_json(name_locks_path(proj), {
        "schema_version": NAME_LOCKS_SCHEMA_VERSION,
        "locks": ordered,
        "updated_at": now,
    })
    return ordered


def _sync_locks_to_glossary_and_terms(proj, locks: list[dict]) -> tuple[int, int]:
    """将已确认的锁定译名同步到 glossary.json 与 terms.json，确保后续增量/新章节与 QA 沿用。"""
    glossary = load_json(proj.glossary_path, []) if os.path.isfile(proj.glossary_path) else []
    terms = load_json(proj.terms_path, {}) if os.path.isfile(proj.terms_path) else {}
    by_name = {
        (ch.get("name") or "").strip(): ch
        for ch in glossary
        if isinstance(ch, dict) and (ch.get("name") or "").strip()
    }
    synced_chars = synced_terms = 0
    for lk in locks:
        if not lk.get("locked", True):
            continue
        src, dst = lk["src"], lk["dst"]
        if terms.get(src) != dst:
            terms[src] = dst
            synced_terms += 1
        char_key = lk.get("character") or src
        ch = by_name.get(src) or (by_name.get(char_key) if lk.get("kind") == "full_name" else None)
        if ch is not None and lk.get("kind") == "full_name":
            if (ch.get("zh") or "").strip() != dst:
                ch["zh"] = dst
                synced_chars += 1
    if synced_chars:
        save_json(proj.glossary_path, glossary)
    if synced_terms:
        save_json(proj.terms_path, terms)
    return synced_chars, synced_terms


def confirm_name_locks(proj, items: list[dict], *, unlock: bool = False) -> dict:
    """批量确认或单独修改人名译名；已锁定项未显式 unlock 时禁止更名。"""
    existing = {r["src"]: r for r in load_name_locks(proj)}
    now = int(time.time())
    confirmed = 0
    locked_rejected = []

    for it in items or []:
        if not isinstance(it, dict):
            continue
        src = str(it.get("src") or "").strip()
        dst = str(it.get("dst") or "").strip()
        if not src or not dst:
            continue
        prev = existing.get(src)
        allow_change = bool(unlock or it.get("unlock"))
        if prev and prev.get("locked") and prev.get("dst") != dst and not allow_change:
            locked_rejected.append({
                "src": src,
                "current_dst": prev["dst"],
                "requested_dst": dst,
                "reason": "该人名已锁定，需显式解锁后才能更名",
            })
            continue
        kind = str(it.get("kind") or (prev["kind"] if prev else _infer_name_kind(src))).strip()
        if kind not in VALID_KINDS:
            kind = "alias"
        avoid = it.get("avoid_common_words")
        if avoid is None and prev:
            avoid = prev.get("avoid_common_words") or []
        existing[src] = {
            "src": src,
            "dst": dst,
            "kind": kind,
            "character": str(it.get("character") or (prev["character"] if prev else src)).strip(),
            "locked": bool(it.get("locked", True)),
            "source": str(it.get("source") or (prev["source"] if prev else "manual")).strip(),
            "ambiguous_word": bool(it.get("ambiguous_word", prev.get("ambiguous_word", False) if prev else False)),
            "avoid_common_words": [str(x).strip() for x in (avoid or []) if isinstance(x, str) and x.strip()],
            "note": str(it.get("note") if "note" in it else (prev.get("note", "") if prev else "")).strip(),
            "updated_at": now,
        }
        confirmed += 1

    saved = save_name_locks(proj, list(existing.values()))
    synced_chars, synced_terms = _sync_locks_to_glossary_and_terms(proj, saved)
    return {
        "confirmed": confirmed,
        "locked_rejected": locked_rejected,
        "synced_chars": synced_chars,
        "synced_terms": synced_terms,
        "locks": saved,
    }


def unlock_name_lock(proj, src: str, *, remove: bool = False) -> dict:
    """显式解锁指定人名（允许后续更名，或直接移除锁定）。"""
    key = (src or "").strip()
    if not key:
        raise ValueError("请指定要解锁的人名原文")
    locks = load_name_locks(proj)
    found = False
    next_locks = []
    for r in locks:
        if r["src"] == key:
            found = True
            if not remove:
                r = {**r, "locked": False, "updated_at": int(time.time())}
                next_locks.append(r)
        else:
            next_locks.append(r)
    if not found:
        raise ValueError(f"未找到人名锁定记录：{key}")
    saved = save_name_locks(proj, next_locks)
    return {"ok": True, "src": key, "removed": remove, "locks": saved}


def _collect_known_names(proj) -> tuple[dict[str, dict], dict[str, list[str]]]:
    """从角色表与对话说话人中只读收集候选原名及对应角色归属。"""
    known: dict[str, dict] = {}
    speaker_lines: dict[str, list[str]] = defaultdict(list)

    glossary = load_json(proj.glossary_path, []) if os.path.isfile(proj.glossary_path) else []
    for ch in glossary or []:
        if not isinstance(ch, dict):
            continue
        name = (ch.get("name") or "").strip()
        if not name or name in SYSTEM_SPEAKERS:
            continue
        known.setdefault(name, {"character": name, "kind": _infer_name_kind(name, name), "from_glossary": True})
        for al in ch.get("aliases") or []:
            als = str(al or "").strip()
            if als and als not in SYSTEM_SPEAKERS:
                known.setdefault(als, {"character": name, "kind": _infer_name_kind(als, name), "from_glossary": True})

    dc = load_json(proj.contexts_path, {"scenes": []}) if os.path.isfile(proj.contexts_path) else {"scenes": []}
    for sc in dc.get("scenes") or []:
        for e in sc.get("entries") or []:
            if not isinstance(e, dict):
                continue
            spk = (e.get("speaker") or "").strip()
            txt = (e.get("text") or "").strip()
            if spk and spk not in SYSTEM_SPEAKERS:
                known.setdefault(spk, {"character": spk, "kind": _infer_name_kind(spk, spk), "from_speaker": True})
                if txt and len(speaker_lines[spk]) < 5:
                    speaker_lines[spk].append(txt)
    return known, speaker_lines


def _infer_variants_from_dialogues(src_name: str, dict_items: list[tuple[str, str]]) -> tuple[list[dict], list[dict]]:
    """当旧 JSON 含对白时，收集包含原名的例句并尝试从对白译文开头/高频中文词提取候选。"""
    examples = []
    dst_counter: Counter = Counter()
    dst_examples: dict[str, list[dict]] = defaultdict(list)
    for k, v in dict_items:
        if k == src_name or src_name not in k:
            continue
        if len(examples) < 3:
            examples.append({"src": k, "dst": v})
        # 仅在句首直接出现原名时尝试提取对应译名候选（如「美咲が...」→「美崎...」）
        if k.startswith(src_name):
            head_len = max(1, min(4, len(src_name)))
            m = CJK_NAME_RE.match(v.strip().lstrip("「『“\"（("))
            if m and len(m.group(0)) >= head_len:
                cand_zh = m.group(0)[:head_len]
                dst_counter[cand_zh] += 1
                if len(dst_examples[cand_zh]) < 2:
                    dst_examples[cand_zh].append({"src": k, "dst": v})
    variants = [
        {"dst": zh, "count": cnt, "source": "dialogue_inferred", "examples": dst_examples[zh]}
        for zh, cnt in dst_counter.most_common(5)
    ]
    return variants, examples


def extract_name_candidates(proj, src_path: str) -> dict:
    """只读读取旧 JSON（复用 A1 parse_dict_file），结合角色表与说话人提出习惯译名候选。"""
    parsed = parse_dict_file(src_path)
    raw_dict = parsed["raw_dict"]
    clean_pairs: list[tuple[str, str]] = []
    exact_map: dict[str, list[str]] = defaultdict(list)

    for k, v in raw_dict.items():
        if not isinstance(k, str) or not isinstance(v, str) or k.startswith(META_KEY_PREFIX):
            continue
        ks, vs = k.strip(), v.strip()
        if not ks or not vs:
            continue
        clean_pairs.append((ks, vs))
        if len(ks) <= 40 and len(vs) <= 30:
            exact_map[ks].append(vs)

    known, _ = _collect_known_names(proj)
    # 额外探测旧 JSON 中属于已知角色敬称/派生变体的独立键（例如 美咲さん）
    base_names = list(known.keys())
    for ks in list(exact_map.keys()):
        if ks in known:
            continue
        m = HONORIFIC_RE.search(ks)
        if m:
            stem = ks[: m.start()].strip()
            if stem in known:
                known[ks] = {"character": known[stem]["character"], "kind": "honorific", "from_dict_variant": True}

    existing_locks = {r["src"]: r for r in load_name_locks(proj)}
    candidates = []

    for src_name, info in known.items():
        direct_vals = exact_map.get(src_name) or []
        dlg_variants, dlg_examples = _infer_variants_from_dialogues(src_name, clean_pairs)

        variant_map: dict[str, dict] = {}
        for dv in direct_vals:
            entry = variant_map.setdefault(dv, {"dst": dv, "count": 0, "source": "old_json_key", "examples": []})
            entry["count"] += 1
            if not entry["examples"]:
                entry["examples"].append({"src": src_name, "dst": dv})
        for dv_row in dlg_variants:
            zh = dv_row["dst"]
            if zh in variant_map:
                variant_map[zh]["count"] += dv_row["count"]
                for ex in dv_row["examples"]:
                    if len(variant_map[zh]["examples"]) < 3:
                        variant_map[zh]["examples"].append(ex)
            elif not direct_vals:
                variant_map[zh] = dv_row
            else:
                # 独立键之外在对白中还出现其它高频候选时，仅在高频(>=2)时列出冲突
                if dv_row["count"] >= 2:
                    variant_map[zh] = dv_row

        variants = sorted(
            variant_map.values(),
            key=lambda x: (x["source"] != "old_json_key", -x["count"], x["dst"]),
        )
        if direct_vals and len(variants) == 1:
            status = "ready"
            suggested_dst = variants[0]["dst"]
            source_kind = "old_json_key"
        elif len(variants) > 1:
            status = "conflict"
            suggested_dst = variants[0]["dst"]
            source_kind = variants[0]["source"]
        elif len(variants) == 1 and variants[0]["count"] >= 2:
            status = "needs_confirm"
            suggested_dst = variants[0]["dst"]
            source_kind = "dialogue_inferred"
        else:
            status = "pending_manual"
            suggested_dst = ""
            source_kind = "manual_needed"

        ex_lock = existing_locks.get(src_name)
        examples = dlg_examples or (variants[0]["examples"] if variants else [])
        candidates.append({
            "src": src_name,
            "character": info["character"],
            "kind": info["kind"],
            "status": status,
            "source": source_kind,
            "suggested_dst": suggested_dst,
            "variants": variants,
            "examples": examples[:3],
            "existing_lock": ex_lock,
        })

    # 排序：冲突 > 待确认 > 就绪 > 待手动补录
    order = {"conflict": 0, "needs_confirm": 1, "ready": 2, "pending_manual": 3}
    candidates.sort(key=lambda c: (order.get(c["status"], 9), c["character"], c["src"]))
    return {
        "path": parsed["path"],
        "file_fingerprint": parsed["file_fingerprint"],
        "encoding_format": parsed["encoding_format"],
        "total_dict_entries": len(clean_pairs),
        "known_names_count": len(base_names),
        "candidates": candidates,
        "summary": {
            "total": len(candidates),
            "ready": sum(1 for c in candidates if c["status"] == "ready"),
            "conflict": sum(1 for c in candidates if c["status"] == "conflict"),
            "needs_confirm": sum(1 for c in candidates if c["status"] == "needs_confirm"),
            "pending_manual": sum(1 for c in candidates if c["status"] == "pending_manual"),
        },
    }
