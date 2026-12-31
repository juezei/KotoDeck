"""现成词典（MTool JSON / zlib）只读解析与匹配预览（A1 / B0 共享只读底座）。"""
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import zlib

from core.common import CJK_RE, load_json, unique_source_texts, validate

META_KEY_PREFIX = "MTool_Meta_DO_NOT_REMOVE"
MODE_ALIASES = {
    "merge": "fill_blank",
    "fill_blank": "fill_blank",
    "replace_machine": "replace_machine",
    "replace_existing": "replace_machine",
}


def normalize_safe_mode(mode: str | None) -> str:
    raw = (mode or "fill_blank").strip().lower()
    if raw not in MODE_ALIASES:
        raise ValueError(f"不支持的词典导入模式：{mode}")
    return MODE_ALIASES[raw]


def parse_dict_file(src_path: str) -> dict:
    """只读解析普通 JSON（含 UTF-8 BOM）或单/双层 zlib 压缩词典，不触碰任何项目文件。"""
    sp = (src_path or "").strip()
    if not sp or not os.path.isfile(sp):
        raise ValueError(f"词库文件不存在：{sp}")
    with open(sp, "rb") as f:
        raw = f.read()
    file_fp = hashlib.sha256(raw).hexdigest()
    data = None
    enc_fmt = ""
    decoders = (
        ("json", lambda b: b),
        ("zlib2", lambda b: zlib.decompress(zlib.decompress(b))),
        ("zlib", zlib.decompress),
    )
    for fmt_name, dec in decoders:
        try:
            obj = json.loads(dec(raw).decode("utf-8-sig"))
            if isinstance(obj, dict):
                data = obj
                enc_fmt = fmt_name
                break
        except Exception:
            continue
    if data is None:
        raise ValueError("无法识别的词库格式（支持普通 JSON 与 zlib 压缩词库）")
    return {
        "path": os.path.abspath(sp),
        "raw_dict": data,
        "file_fingerprint": file_fp,
        "file_size": len(raw),
        "encoding_format": enc_fmt,
    }


def read_cache_readonly(proj) -> tuple[dict, list]:
    """严格只读读取项目全局词库与上下文覆盖层，不创建或修改 cache.db。"""
    entries: dict[str, dict] = {}
    ctx_rows: list[dict] = []
    if os.path.isfile(proj.cache_db_path):
        uri = Path(proj.cache_db_path).resolve().as_uri() + "?mode=ro"
        with closing(sqlite3.connect(uri, uri=True, timeout=10.0)) as conn:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
            if "entries" in tables:
                for src, dst, source, status in conn.execute(
                    "SELECT src, dst, source, status FROM entries"
                ).fetchall():
                    if isinstance(src, str) and isinstance(dst, str):
                        entries[src] = {
                            "dst": dst,
                            "source": str(source or "imported"),
                            "status": str(status or "auto"),
                        }
            if "context_entries" in tables:
                for chash, src, dst, source, status in conn.execute(
                    "SELECT context_hash, src, dst, source, status FROM context_entries"
                ).fetchall():
                    if isinstance(src, str) and isinstance(dst, str):
                        ctx_rows.append({
                            "context_hash": str(chash or ""),
                            "src": src,
                            "dst": dst,
                            "source": str(source or "llm"),
                            "status": str(status or "auto"),
                        })
        return entries, ctx_rows
    if os.path.isfile(proj.cache_path):
        legacy = load_json(proj.cache_path, {})
        if isinstance(legacy, dict):
            for k, v in legacy.items():
                if isinstance(k, str) and isinstance(v, str):
                    entries[k] = {"dst": v, "source": "imported", "status": "auto"}
    return entries, ctx_rows


def read_extracted_sources_readonly(proj) -> list[str]:
    dc = load_json(proj.contexts_path, {"scenes": []}) if os.path.isfile(proj.contexts_path) else {"scenes": []}
    ui = load_json(proj.ui_path, {"items": []}) if os.path.isfile(proj.ui_path) else {"items": []}
    return unique_source_texts(dc, ui)


def compute_project_state_fingerprint(proj, *, extracted_sources=None, cache_rows=None, ctx_rows=None) -> str:
    """只读计算项目当前比对状态指纹（提取文本、词库、上下文、人设与术语）。"""
    h = hashlib.sha256()
    meta = load_json(proj.meta_path, {}) if os.path.isfile(proj.meta_path) else {}
    h.update(json.dumps({
        "engine": meta.get("engine", ""),
        "source_lang": meta.get("source_lang", ""),
        "active_installation_id": meta.get("active_installation_id", ""),
        "game_dir": meta.get("game_dir", ""),
        "mtool_excluded_installations": meta.get("mtool_excluded_installations", []),
    }, ensure_ascii=False, sort_keys=True).encode("utf-8"))
    if extracted_sources is None:
        extracted_sources = read_extracted_sources_readonly(proj)
    for s in extracted_sources:
        h.update(b"\x01")
        h.update(s.encode("utf-8"))
    if cache_rows is None or ctx_rows is None:
        cache_rows, ctx_rows = read_cache_readonly(proj)
    for k in sorted(cache_rows):
        r = cache_rows[k]
        h.update(b"\x02")
        h.update(f"{k}\x1f{r['dst']}\x1f{r['source']}\x1f{r['status']}".encode("utf-8"))
    for r in sorted(ctx_rows, key=lambda x: x["context_hash"]):
        h.update(b"\x03")
        h.update(f"{r['context_hash']}\x1f{r['src']}\x1f{r['dst']}\x1f{r['source']}\x1f{r['status']}".encode("utf-8"))
    for p in (proj.glossary_path, proj.terms_path):
        h.update(b"\x04")
        if os.path.isfile(p):
            with open(p, "rb") as f:
                h.update(f.read())
    return h.hexdigest()


def _resolve_target_key(raw_k: str, extracted_set: set[str], extracted: bool) -> tuple[str, bool]:
    crlf = raw_k.replace("\r\n", "\n")
    if not extracted:
        return crlf, False
    if raw_k in extracted_set:
        return raw_k, True
    if crlf in extracted_set:
        return crlf, True
    esc = crlf.replace("\\n", "\n")
    if esc in extracted_set:
        return esc, True
    return crlf, False


def _normalize_dst(target_k: str, raw_v: str) -> str:
    v = raw_v.replace("\r\n", "\n")
    if "\n" in target_k and "\\n" in v:
        v = v.replace("\\n", "\n")
    return v


def _make_item(raw_k, src, dst, cat, action, reason, *, ex=None, will_apply=False, has_ctx_manual=False):
    ex = ex or {}
    return {
        "raw_key": str(raw_k),
        "src": src,
        "dst": dst,
        "existing_dst": ex.get("dst", ""),
        "existing_source": ex.get("source", ""),
        "existing_status": ex.get("status", ""),
        "category": cat,
        "will_apply": will_apply,
        "action": action,
        "reason": reason,
        "has_context_manual": has_ctx_manual,
    }


def _classify_raw_entries(data: dict, extracted_set: set[str], extracted: bool, engine, source_lang: str,
                          *, reuse_mtool=False):
    items: list[dict] = []
    dedup_valid: dict[str, dict] = {}
    meta_cnt = empty_cnt = err_cnt = 0
    for raw_k, raw_v in data.items():
        if not isinstance(raw_k, str) or raw_k.startswith(META_KEY_PREFIX):
            meta_cnt += 1
            items.append(_make_item(raw_k, "", "", "metadata", "skip_metadata", "MTool 元数据键，导入时自动跳过"))
            continue
        if raw_v is None or (isinstance(raw_v, str) and not raw_v.strip()):
            empty_cnt += 1
            items.append(_make_item(raw_k, raw_k, "", "empty_translation", "skip_empty", "译文为空或仅含空白字符"))
            continue
        if not isinstance(raw_v, str):
            meta_cnt += 1
            items.append(_make_item(raw_k, raw_k, "", "metadata", "skip_metadata", "非字符串元信息/结构值，导入时自动跳过"))
            continue
        target_k, matched = _resolve_target_key(raw_k, extracted_set, extracted)
        dst = _normalize_dst(target_k, raw_v)
        if reuse_mtool and (not target_k.strip() or target_k.strip() == dst.strip() or not CJK_RE.search(dst)):
            empty_cnt += 1
            items.append(_make_item(raw_k, target_k, dst, "empty_translation", "skip_empty", "原文模板或无中文译文"))
            continue
        err = validate(target_k, dst, engine=engine, source_lang=source_lang)
        if err:
            err_cnt += 1
            items.append(_make_item(raw_k, target_k, dst, "token_error", "skip_invalid", err))
            continue
        prev_cand = dedup_valid.get(target_k)
        if prev_cand is not None:
            if prev_cand["raw_key"] != target_k and raw_k == target_k:
                prev_cand["raw_key"] = raw_k
                prev_cand["dst"] = dst
            continue
        dedup_valid[target_k] = {"raw_key": raw_k, "src": target_k, "dst": dst, "matched": matched}
    return items, dedup_valid, meta_cnt, empty_cnt, err_cnt


def preview_dict_import(
    proj,
    src_path: str,
    mode: str = "fill_blank",
    *,
    category: str = "",
    offset: int = 0,
    limit: int = 200,
    reuse_mtool: bool = False,
) -> dict:
    """只读预览现成词典与当前项目的匹配情况，不写入任何项目数据。"""
    norm_mode = normalize_safe_mode(mode)
    parsed = parse_dict_file(src_path)
    data = parsed["raw_dict"]
    if reuse_mtool and norm_mode != 'fill_blank':
        raise ValueError('合并复用只填补空白译文')

    meta = load_json(proj.meta_path, {}) if os.path.isfile(proj.meta_path) else {}
    engine = (meta.get("engine") or "").strip().lower() or None
    source_lang = (meta.get("source_lang") or "auto").strip() or "auto"

    extracted_sources = read_extracted_sources_readonly(proj)
    extracted_set = set(extracted_sources)
    extracted = len(extracted_sources) > 0
    cache_rows, ctx_rows = read_cache_readonly(proj)
    proj_fp = compute_project_state_fingerprint(
        proj, extracted_sources=extracted_sources, cache_rows=cache_rows, ctx_rows=ctx_rows
    )

    locked_keys = {k for k, r in cache_rows.items() if r.get("status") == "locked" or r.get("source") == "manual"}
    ctx_manual_srcs = {r["src"] for r in ctx_rows if r.get("status") == "locked" or r.get("source") == "manual"}

    items, dedup_valid, meta_cnt, empty_cnt, err_cnt = _classify_raw_entries(
        data, extracted_set, extracted, engine, source_lang, reuse_mtool=reuse_mtool,
    )
    counts = {
        "total_raw": len(data), "valid_entries": 0, "matched_valid": 0,
        "new": 0, "same": 0, "conflict": 0, "locked": 0, "unmatched": 0,
        "token_error": err_cnt, "empty_translation": empty_cnt, "metadata": meta_cnt,
        "will_apply": 0, "will_insert": 0, "will_replace": 0, "context_manual_protected": 0,
    }

    will_insert_keys: set[str] = set()
    for target_k, cand in dedup_valid.items():
        counts["valid_entries"] += 1
        dst, raw_k, matched = cand["dst"], cand["raw_key"], cand["matched"]
        has_ctx_manual = target_k in ctx_manual_srcs
        if has_ctx_manual and (matched or not extracted):
            counts["context_manual_protected"] += 1
        if extracted and not matched:
            counts["unmatched"] += 1
            items.append(_make_item(raw_k, target_k, dst, "unmatched", "skip_unmatched", "当前版本已提取原文中未找到该键"))
            continue
        if extracted and matched:
            counts["matched_valid"] += 1
        existing = cache_rows.get(target_k)
        ex_dst = existing["dst"] if existing else ""
        ctx_note = "（上下文人工修改保持不变）" if has_ctx_manual else ""
        if target_k in locked_keys and not ex_dst.strip():
            counts["locked"] += 1
            items.append(_make_item(raw_k, target_k, dst, "locked", "skip_locked", "当前译文已锁定", ex=existing))
        elif not ex_dst.strip():
            counts["new"] += 1
            counts["will_apply"] += 1
            counts["will_insert"] += 1
            will_insert_keys.add(target_k)
            items.append(_make_item(raw_k, target_k, dst, "new", "insert", f"新增译文（当前为空）{ctx_note}", ex=existing, will_apply=True, has_ctx_manual=has_ctx_manual))
        elif ex_dst == dst:
            counts["same"] += 1
            items.append(_make_item(raw_k, target_k, dst, "same", "skip_same", "与当前词库译文完全一致，无需重复写入", ex=existing, has_ctx_manual=has_ctx_manual))
        elif target_k in locked_keys:
            counts["locked"] += 1
            items.append(_make_item(raw_k, target_k, dst, "locked", "skip_locked", "当前译文已人工校对/锁定，受保护不覆盖", ex=existing, has_ctx_manual=has_ctx_manual))
        else:
            counts["conflict"] += 1
            if norm_mode == "replace_machine":
                counts["will_apply"] += 1
                counts["will_replace"] += 1
                items.append(_make_item(raw_k, target_k, dst, "conflict", "replace", f"将替换当前未锁定的已有译文{ctx_note}", ex=existing, will_apply=True, has_ctx_manual=has_ctx_manual))
            else:
                items.append(_make_item(raw_k, target_k, dst, "conflict", "skip_existing", "当前已有译文，默认只填空模式不覆盖", ex=existing, has_ctx_manual=has_ctx_manual))

    extracted_cnt = len(extracted_sources)
    covered_before = sum(1 for s in extracted_sources if (cache_rows.get(s) or {}).get("dst"))
    covered_after = sum(1 for s in extracted_sources if (cache_rows.get(s) or {}).get("dst") or s in will_insert_keys)
    dict_hit_rate = round(counts["matched_valid"] / counts["valid_entries"] * 100, 2) if (extracted and counts["valid_entries"] > 0) else None
    game_cov_before = round(covered_before / extracted_cnt * 100, 2) if extracted_cnt > 0 else None
    game_cov_after = round(covered_after / extracted_cnt * 100, 2) if extracted_cnt > 0 else None

    cat_filter = (category or "").strip().lower()
    filtered = [it for it in items if not cat_filter or it["category"] == cat_filter]
    off = max(0, int(offset or 0))
    lim = int(limit) if limit is not None else 200
    page_items = filtered[off: off + lim] if lim > 0 else filtered[off:]

    token_mode = 'reuse_mtool' if reuse_mtool else norm_mode
    return {
        "path": parsed["path"],
        "mode": norm_mode,
        "encoding_format": parsed["encoding_format"],
        "file_size": parsed["file_size"],
        "file_fingerprint": parsed["file_fingerprint"],
        "project_fingerprint": proj_fp,
        "preview_token": f"{parsed['file_fingerprint'][:24]}:{proj_fp[:24]}:{token_mode}",
        "counts": counts,
        "rates": {
            "extracted": extracted,
            "extracted_unique_count": extracted_cnt,
            "coverage_unknown": not extracted,
            "coverage_notice": "尚未提取游戏原文，覆盖率未知；建议先提取再比对" if not extracted else "",
            "can_extract_first": not extracted,
            "dict_hit_rate": dict_hit_rate,
            "game_coverage_before_rate": game_cov_before,
            "game_coverage_rate": game_cov_after,
            "covered_before": covered_before,
            "covered_after": covered_after,
        },
        "total_items": len(filtered),
        "offset": off,
        "limit": lim,
        "items": page_items,
    }
