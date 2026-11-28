"""译后自动质检与防误改 CSV 校对导入/导出。"""
import collections
import csv
import hashlib
import re

from core.common import LATIN_PHRASE_RE, TOKEN_RE, load_json, save_json, unique_source_texts, validate


def key_hash(src):
    return hashlib.sha1(src.encode("utf-8")).hexdigest()[:12]


def run_qa(proj, check_names=True):
    cache = proj.load_cache()
    dc = load_json(proj.contexts_path, {"scenes": []})
    ui = load_json(proj.ui_path, {"items": []})
    srcs = unique_source_texts(dc, ui)
    glossary = load_json(proj.glossary_path, [])

    char_rules = []
    if check_names:
        for ch in glossary:
            en, zh = ch.get("name", ""), (ch.get("zh") or "").strip()
            if en and zh and re.fullmatch(r"[A-Za-z][\w' .-]*", en):
                char_rules.append((en, zh, re.compile(r"\b" + re.escape(en) + r"\b")))

    issues, counts, missing = [], collections.Counter(), 0
    for src in srcs:
        dst = cache.get(src)
        if dst is None:
            missing += 1
            continue
        err = validate(src, dst)
        if err:
            issues.append({"category": "validate_error", "src": src, "dst": dst, "detail": err})
            counts["validate_error"] += 1
            continue
        src_c, dst_c = TOKEN_RE.sub("", src).strip(), TOKEN_RE.sub("", dst).strip()
        m_en = LATIN_PHRASE_RE.search(dst_c)
        if m_en:
            issues.append({"category": "residual_english", "src": src, "dst": dst, "detail": f"残留英文：{m_en.group(0)}"})
            counts["residual_english"] += 1
        if len(src_c) >= 12 and (len(dst_c) > max(60, len(src_c) * 2.5) or (len(src_c) >= 40 and len(dst_c) <= 3)):
            issues.append({"category": "length_anomaly", "src": src, "dst": dst, "detail": f"长度异常：原文 {len(src_c)}，译文 {len(dst_c)}"})
            counts["length_anomaly"] += 1
        for en, zh, rx in char_rules:
            if rx.search(src_c) and zh not in dst_c:
                issues.append({"category": "name_mismatch", "src": src, "dst": dst, "detail": f"原文含 {en}，译文未见 {zh}"})
                counts["name_mismatch"] += 1
                break

    report = {"total_checked": len(srcs) - missing, "missing": missing, "counts": dict(counts), "issues": issues}
    save_json(proj.qa_path, report)
    return report


def export_review_csv(proj, src_json_path, out_csv, category=None):
    data = load_json(src_json_path, {})
    cache = proj.load_cache()
    rows = []
    if isinstance(data, dict) and isinstance(data.get("issues"), list):
        for it in data["issues"]:
            if category and it.get("category") != category:
                continue
            rows.append((key_hash(it["src"]), it.get("category", ""), it["src"], it.get("dst", ""), it.get("detail", "")))
    elif isinstance(data, dict):
        for k, v in data.items():
            is_reason = k not in cache and v != cache.get(k)
            rows.append((key_hash(k), "", k, cache.get(k, "") if is_reason else str(v), str(v) if is_reason else "fallback"))
    with open(out_csv, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["key_hash", "category", "src", "dst", "note"])
        w.writerows(rows)
    return len(rows)


def import_review_csv(proj, csv_path):
    dc = load_json(proj.contexts_path, {"scenes": []})
    ui = load_json(proj.ui_path, {"items": []})
    srcs = unique_source_texts(dc, ui)
    h2s, sset = {key_hash(s): s for s in srcs}, set(srcs)
    cache = proj.load_cache()
    updated = skipped = bad = 0
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            dst = (row.get("dst") or "").strip()
            if not dst:
                skipped += 1
                continue
            real_src = h2s.get((row.get("key_hash") or "").strip()) or (row.get("src") if row.get("src") in sset else None)
            if not real_src or validate(real_src, dst):
                bad += 1
                continue
            if cache.get(real_src) != dst:
                cache[real_src] = dst
                updated += 1
    proj.save_cache(cache)
    return {"updated": updated, "skipped": skipped, "bad": bad}
