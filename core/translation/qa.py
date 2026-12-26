"""译后自动质检与防误改 CSV 校对导入/导出。"""
import collections
import csv
import hashlib
import os
import time
import re

from core.common import KANA_RE, LATIN_PHRASE_RE, get_token_regex, load_json, save_json, unique_source_texts, validate
from core.translator import is_refusal_text

REPEAT_DEGEN_RE = re.compile(r"([\u4e00-\u9fff]{1,4})\1{3,}")
RESIDUAL_KANA_RE = re.compile(r"[\u3040-\u30ff]{3,}")
ZH_QUESTION_HINT_RE = re.compile(r"[？?]|(?:吗|呢|么|吧|哪|谁|什么|怎么|为何|为什么|几|是否|难道|岂)")

def key_hash(src):
    return hashlib.sha1(src.encode("utf-8")).hexdigest()[:12]


def qa_input_version(proj):
    stamps = []
    for path in (proj.contexts_path, proj.ui_path, proj.glossary_path, proj.terms_path):
        try:
            stat = os.stat(path)
            stamps.append((stat.st_mtime_ns, stat.st_size))
        except FileNotFoundError:
            stamps.append(None)
    meta = proj.meta
    snapshot = (meta.get("engine"), meta.get("active_installation_id"), stamps,
                proj.cache_store.content_digest(), sorted(proj.get_locked_keys()))
    return hashlib.sha256(repr(snapshot).encode()).hexdigest()


def run_qa(proj, check_names=True):
    input_version = qa_input_version(proj)
    engine = (proj.meta.get("engine") or "").strip().lower() or None
    tok_rx = get_token_regex(engine)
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

    terms = load_json(proj.terms_path, {})
    term_rules = []
    if isinstance(terms, dict):
        for k, v in terms.items():
            ks, vs = str(k or "").strip(), str(v or "").strip()
            if len(ks) >= 2 and vs and ks != vs:
                rx = re.compile(r"\b" + re.escape(ks) + r"\b") if re.fullmatch(r"[A-Za-z0-9][\w' .-]*", ks) else None
                term_rules.append((ks, vs, rx))

    issues, counts, missing = [], collections.Counter(), 0
    for src in srcs:
        dst = cache.get(src)
        if dst is None:
            missing += 1
            continue
        err = validate(src, dst, engine=engine)
        if err:
            issues.append({"category": "validate_error", "src": src, "dst": dst, "detail": err})
            counts["validate_error"] += 1
            continue
        src_c, dst_c = tok_rx.sub("", src).strip(), tok_rx.sub("", dst).strip()
        m_en = LATIN_PHRASE_RE.search(dst_c)
        if m_en:
            issues.append({"category": "residual_english", "src": src, "dst": dst, "detail": f"残留英文：{m_en.group(0)}"})
            counts["residual_english"] += 1
        if len(src_c) >= 12 and (len(dst_c) > max(60, len(src_c) * 2.5) or (len(src_c) >= 40 and len(dst_c) <= 3)):
            issues.append({"category": "length_anomaly", "src": src, "dst": dst, "detail": f"长度异常：原文 {len(src_c)}，译文 {len(dst_c)}"})
            counts["length_anomaly"] += 1
        if "\n" in src and src.count("\n") != dst.count("\n"):
            issues.append({"category": "newline_mismatch", "src": src, "dst": dst, "detail": f"换行数不一致：原文 {src.count(chr(10))}，译文 {dst.count(chr(10))}"})
            counts["newline_mismatch"] += 1
        m_rep = REPEAT_DEGEN_RE.search(dst_c)
        if m_rep:
            issues.append({"category": "repetition_degeneration", "src": src, "dst": dst, "detail": f"疑似模型退化重复：{m_rep.group(0)}"})
            counts["repetition_degeneration"] += 1
        if KANA_RE.search(src_c):
            m_kana = RESIDUAL_KANA_RE.search(dst_c)
            if m_kana:
                issues.append({"category": "residual_kana", "src": src, "dst": dst, "detail": f"残留日文假名：{m_kana.group(0)}"})
                counts["residual_kana"] += 1
        if is_refusal_text(dst_c):
            issues.append({"category": "refusal_detected", "src": src, "dst": dst, "detail": "疑似模型风控拒答残留"})
            counts["refusal_detected"] += 1
        if len(src_c) >= 12 and src_c.rstrip(" \"'”’").endswith(("?", "？")) and not ZH_QUESTION_HINT_RE.search(dst_c):
            issues.append({"category": "punctuation_mismatch", "src": src, "dst": dst, "detail": "原文为问句，译文缺少问号或疑问词（疑似错位）"})
            counts["punctuation_mismatch"] += 1
        for en, zh, rx in char_rules:
            if rx.search(src_c) and zh not in dst_c:
                issues.append({"category": "name_mismatch", "src": src, "dst": dst, "detail": f"原文含 {en}，译文未见 {zh}"})
                counts["name_mismatch"] += 1
                break
        for tk, tv, trx in term_rules:
            matched_term = bool(trx.search(src_c)) if trx else (tk in src_c)
            if matched_term and tv not in dst_c:
                issues.append({"category": "term_mismatch", "src": src, "dst": dst, "detail": f"术语 {tk} 应译为 {tv}"})
                counts["term_mismatch"] += 1
                break

    # 场景内相邻两句原文不同但译文完全相同（批量翻译串行错位的经典信号）
    dup_seen = set()
    for sc in dc.get("scenes", []):
        prev_src = prev_dst = None
        for e in sc.get("entries", []):
            s = e.get("text", "")
            d = (cache.get(s) or "").strip()
            if prev_src is not None and s != prev_src and d and len(d) >= 6 and d == prev_dst and s not in dup_seen:
                dup_seen.add(s)
                issues.append({"category": "adjacent_duplicate", "src": s, "dst": d, "detail": "与上一句译文完全相同（疑似串行错位）"})
                counts["adjacent_duplicate"] += 1
            prev_src, prev_dst = s, d

    locked_keys = proj.get_locked_keys() if hasattr(proj, "get_locked_keys") else set()
    summary = compute_quality_summary(
        total_unique=len(srcs),
        total_checked=len(srcs) - missing,
        missing=missing,
        counts=dict(counts),
        locked_count=sum(1 for s in srcs if s in locked_keys),
    )
    report = {
        "checked_at": int(time.time()),
        "input_version": input_version,
        "total_checked": len(srcs) - missing,
        "missing": missing,
        "counts": dict(counts),
        "summary": summary,
        "issues": issues,
    }
    save_json(proj.qa_path, report)
    return report


def compute_quality_summary(
    *,
    total_unique: int,
    total_checked: int,
    missing: int,
    counts: dict,
    locked_count: int = 0,
) -> dict:
    """根据质检计数与覆盖率计算 0~100 综合翻译质量分、评级与细分健康度指标。"""
    c = counts or {}
    checked = max(0, int(total_checked))
    total = max(0, int(total_unique))
    cov_pct = round(checked / total * 100.0, 2) if total > 0 else 0.0
    locked_pct = round(min(checked, max(0, int(locked_count))) / checked * 100.0, 2) if checked > 0 else 0.0

    val_err = int(c.get("validate_error", 0)) + int(c.get("newline_mismatch", 0))
    foreign_err = int(c.get("residual_english", 0)) + int(c.get("residual_kana", 0))
    consistency_err = int(c.get("name_mismatch", 0)) + int(c.get("term_mismatch", 0))
    anomaly_err = (
        int(c.get("length_anomaly", 0))
        + int(c.get("repetition_degeneration", 0))
        + int(c.get("refusal_detected", 0))
        + int(c.get("punctuation_mismatch", 0))
        + int(c.get("adjacent_duplicate", 0))
    )
    total_issues = val_err + foreign_err + consistency_err + anomaly_err

    if checked == 0:
        score = 0
        grade = "-"
        val_rate = foreign_rate = cons_rate = anomaly_rate = 0.0
    else:
        val_rate = round(val_err / checked * 100.0, 2)
        foreign_rate = round(foreign_err / checked * 100.0, 2)
        cons_rate = round(consistency_err / checked * 100.0, 2)
        anomaly_rate = round(anomaly_err / checked * 100.0, 2)
        # 扣分权重：占位符损坏最严重，其次拒答/重复/错位、残余外文、术语人名不一致
        penalty = (
            min(40.0, val_rate * 2.5)
            + min(25.0, anomaly_rate * 1.8)
            + min(20.0, foreign_rate * 1.5)
            + min(15.0, cons_rate * 1.2)
        )
        score = max(0, min(100, int(round(100.0 - penalty))))
        if score >= 95:
            grade = "S"
        elif score >= 88:
            grade = "A"
        elif score >= 75:
            grade = "B"
        elif score >= 60:
            grade = "C"
        else:
            grade = "D"

    return {
        "score": score,
        "grade": grade,
        "total_unique": total,
        "total_checked": checked,
        "missing": max(0, int(missing)),
        "total_issues": total_issues,
        "coverage_pct": cov_pct,
        "manual_locked_count": max(0, int(locked_count)),
        "manual_locked_pct": locked_pct,
        "validate_error_pct": val_rate,
        "residual_foreign_pct": foreign_rate,
        "consistency_issue_pct": cons_rate,
        "anomaly_pct": anomaly_rate,
    }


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
    engine = (proj.meta.get("engine") or "").strip().lower() or None
    dc = load_json(proj.contexts_path, {"scenes": []})
    ui = load_json(proj.ui_path, {"items": []})
    srcs = unique_source_texts(dc, ui)
    h2s, sset = {key_hash(s): s for s in srcs}, set(srcs)
    cache = proj.load_cache()
    updated = skipped = bad = 0
    changed = {}
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        for row in csv.DictReader(f):
            dst = (row.get("dst") or "").strip()
            if not dst:
                skipped += 1
                continue
            real_src = h2s.get((row.get("key_hash") or "").strip()) or (row.get("src") if row.get("src") in sset else None)
            if not real_src or validate(real_src, dst, engine=engine):
                bad += 1
                continue
            if cache.get(real_src) != dst:
                changed[real_src] = dst
                cache[real_src] = dst
                updated += 1
    if changed:
        proj.update_cache(changed, source="manual", status="locked")
    return {"updated": updated, "skipped": skipped, "bad": bad}
