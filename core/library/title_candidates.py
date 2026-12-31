"""Project title evidence and user decisions, independent of cover and identity edits."""
import hashlib
import json
from time import time_ns

from .catalog_candidates import title_provenance
from .chinese_detector import is_real_chinese_title, normalize_local_chinese_title
from .project_cache import get_cache_lock
from .name_parser import strip_channel_promo
from .title_usage import dismissal_key, edit_usage, merge_collected

_MACHINE_SOURCES = {"llm", "google", "google_fallback", "machine", "machine_translation"}
_MAX_PENDING = 80
TITLE_FIELDS = ("title_zh", "title_zh_kind", "title_zh_source", "title_zh_evidence", "title_zh_locale",
                "title_zh_confirmed")


def needs_machine_review(meta):
    return bool(meta.get("title_zh") and not title_is_protected(meta) and (
        meta.get("title_zh_kind") == "machine" or meta.get("title_zh_source") in _MACHINE_SOURCES
    ))


def title_is_protected(meta):
    return bool(meta.get("title_zh_confirmed") or meta.get("title_zh_kind") == "manual"
                or meta.get("title_zh_source") == "manual")


def installation_scope(meta):
    return str(meta.get("active_installation_id") or meta.get("game_dir") or "")


def localized_title(text, *, source, language, edition, external_id, kind, original_text=""):
    return dict(text=text, original_text=original_text or text, source=source, language=language,
                edition=edition, external_id=external_id, kind=kind)


def row_titles(row):
    """Structured alternatives are authoritative. Old providers may still return a single title."""
    variants = row.get("title_candidates") or []
    if variants:
        return variants
    text = str(row.get("title_zh") or "").strip()
    if not is_real_chinese_title(text):
        return []
    provenance = title_provenance(row)
    evidence = provenance["title_zh_evidence"][0]
    return [localized_title(text, source=provenance["title_zh_source"], kind=provenance["title_zh_kind"],
                            language=row.get("title_zh_locale") or evidence.get("locale") or "",
                            edition=row.get("original_title") or row.get("canonical_title") or "",
                            external_id=evidence.get("external_id") or row.get("external_id") or "")]


def _candidate(variant, row, meta):
    record = {key: str(variant.get(key) or "").strip() for key in (
        "text", "original_text", "source", "language", "edition", "external_id", "kind",
    )}
    record["release_id"] = str(row.get("release_id") or "")
    record["installation"] = installation_scope(meta)
    record["searched_release_id"] = str(meta.get("release_id") or "")
    record["provider"] = str(row.get("source") or "")
    record["provider_id"] = str(row.get("external_id") or "")
    # The best metadata row can be a store carrying another site's title variants.
    # Keep the identity used by the original community result across both passes.
    if (record["kind"] == "community" and record["provider"] != "local" and record["external_id"]
            and (row.get("external_ids") or {}).get(record["source"]) == record["external_id"]):
        record["provider"] = record["source"]
        record["provider_id"] = record["external_id"]
    key = json.dumps(record, ensure_ascii=False, sort_keys=True).encode()
    record["id"] = hashlib.sha256(key).hexdigest()[:24]
    record["relation"] = "conflict" if row.get("ineligible") else row.get("relation") or "uncertain"
    record["reason"] = "；".join((row.get("reasons") or [])[:2])
    record["confirmed"] = False
    return record


def records_from_rows(meta, rows, *, include_usage=False):
    from .game_inspector import is_polluted_dir_title

    records = []
    for row in rows:
        for variant in row_titles(row):
            text = strip_channel_promo(str(variant.get("text") or ""))
            if not is_real_chinese_title(text) or is_polluted_dir_title(text, meta.get("game_dir") or ""):
                continue
            item = _candidate({**variant, 'text': text}, row, meta)
            if (include_usage and item["relation"] == "same" and item["kind"] == "community"
                    and variant.get("usage_evidence")):
                item["usage_evidence"] = variant["usage_evidence"]
            records.append(item)
    return records


def _machine_record(meta, text, source):
    original = meta.get("original_title") or meta.get("internal_title") or meta.get("name") or ""
    row = {"release_id": meta.get("release_id"), "relation": "same"}
    return _candidate(localized_title(text, kind="machine", source=source, language="zh-CN",
                                      edition=original, external_id=""), row, meta)


def title_records(meta):
    scope = installation_scope(meta)
    release = str(meta.get("release_id") or "")
    rows = {row["id"]: row for row in (meta.get("title_candidates") or []) if row.get("installation") == scope
            and (row.get("confirmed") or row.get("searched_release_id", "") == release)}
    if meta.get("title_zh_kind") == "community" and meta.get("title_zh") and not title_is_protected(meta):
        for item in records_from_rows(meta, [{**meta, "title_candidates": [], "relation": "uncertain"}]):
            if not any(row["kind"] == "community" and row["text"] == item["text"] for row in rows.values()):
                rows[item["id"]] = item
    if needs_machine_review(meta):
        item = _machine_record(meta, meta["title_zh"], meta.get("title_zh_source") or "machine")
        rows.setdefault(item["id"], item)
    if meta.get("search_title_zh_kind") == "auto" and is_real_chinese_title(meta.get("search_title_zh")):
        item = _machine_record(meta, meta["search_title_zh"], meta.get("search_title_zh_source") or "search_title_zh")
        if not any(row["text"] == item["text"] and row["kind"] == "machine" for row in rows.values()):
            rows.setdefault(item["id"], item)
    return list(rows.values())


def display_original(meta, field):
    value = str(meta.get(field) or '')
    if meta.get(field + '_confirmed') or meta.get(field + '_source') == 'manual':
        return value
    if value == meta.get('title_zh') and title_is_protected(meta):
        return value
    return strip_channel_promo(value)


def display_title(meta):
    title = str(meta.get('title_zh') or '')
    if needs_machine_review(meta):
        return ''
    if title_is_protected(meta):
        return title
    if meta.get('title_zh_kind') == 'community':
        return ''
    if meta.get('title_zh_kind') == 'local' or strip_channel_promo(title) != title:
        return normalize_local_chinese_title(title)
    return title


def project_title_summary(meta):
    review = needs_machine_review(meta)
    title = display_title(meta)
    return {
        "title_zh": title,
        "title_zh_kind": meta.get("title_zh_kind", ""),
        "title_zh_source": meta.get("title_zh_source", ""),
        "title_zh_evidence": meta.get("title_zh_evidence") or [],
        "title_zh_locale": meta.get("title_zh_locale") or "",
        "title_zh_confirmed": title_is_protected(meta),
        "title_zh_revision": title_revision(meta),
        "title_machine_review": review,
        "title_candidates": title_records(meta),
    }


def merge_records(meta, records):
    previous = dict((row["id"], row) for row in (meta.get("title_candidates") or []))
    merged = dict(previous)
    for row in records:
        old = merged.get(row["id"])
        current = dict(row)
        incoming = current.pop("usage_evidence", [])
        if old:
            if old.get("confirmed"):
                current = dict(old)
            for field in ("usage_evidence", "usage_dismissed", "usage_revision"):
                if field in old:
                    current[field] = old[field]
        if incoming and not row.get("confirmed"):
            evidence = merge_collected(current, incoming)
            if evidence != current.get("usage_evidence", []):
                current.update(usage_evidence=evidence, usage_revision=str(time_ns()))
        merged[row["id"]] = current
    retained, pending = [], []
    for row in merged.values():
        if row["confirmed"] or row.get("usage_evidence") or row.get("usage_dismissed"):
            retained.append(row)
        else:
            pending.append(row)
    saved = retained + pending[-_MAX_PENDING:]
    return {"title_candidates": saved} if saved != list(previous.values()) else {}


def remember_title_rows(proj, searched_meta, rows):
    from .cover_storage import identity_snapshot

    with get_cache_lock(proj.id):
        meta = proj.meta
        if (identity_snapshot(meta) == identity_snapshot(searched_meta)
                and meta.get("installation_revision", 0) == searched_meta.get("installation_revision", 0)):
            patch = merge_records(meta, records_from_rows(meta, rows, include_usage=True))
            if patch:
                meta = proj.save_meta(**patch)
        return title_records(meta)


def title_revision(meta):
    return str(meta.get("title_zh_revision") or "")


def next_title_revision(meta):
    previous = title_revision(meta)
    return str(max(time_ns(), int(previous) + 1 if previous.isdecimal() else 1))


def manual_title_patch(meta, text):
    historical = title_records(meta) if needs_machine_review(meta) else []
    return {**merge_records(meta, historical), "title_zh": text, "title_zh_kind": "manual",
            "title_zh_source": "manual", "title_zh_evidence": [], "title_zh_locale": "",
            "title_zh_confirmed": True, "title_zh_revision": next_title_revision(meta)}


def adoption_patch(meta, item, *, evidence=None):
    adopted = {**item, "confirmed": True}
    evidence = evidence or [{"source": item["source"], "external_id": item["external_id"], "locale": item["language"]}]
    return {**merge_records(meta, [adopted]), "title_zh": item["text"], "title_zh_source": item["source"],
            "title_zh_kind": item["kind"], "title_zh_locale": item["language"], "title_zh_evidence": evidence,
            "title_zh_confirmed": True, "title_zh_revision": next_title_revision(meta)}


def _checked_candidate(meta, candidate_id, revision, confirm_identity):
    from .catalog import get_default_catalog
    from .catalog_candidates import confirmed_candidate
    from .id_evidence import conflicts

    if revision != title_revision(meta):
        raise ValueError("中文译名已变化，请重新核对后采用")
    item = next((row for row in title_records(meta) if row["id"] == candidate_id), None)
    if not item:
        raise ValueError("译名候选已变化，请重新搜索")
    site, external = item["source"], item["external_id"]
    known = (meta.get("external_ids") or {}).get(site) or meta.get({"steam": "steam_app_id", "dlsite": "rj_code"}.get(site, ""))
    if (conflicts(meta) or item["relation"] == "conflict" or (known and external and str(known) != external)
            or (item["release_id"] and meta.get("release_id") and item["release_id"] != meta["release_id"])):
        raise ValueError("候选与当前发行版有冲突，请先核对作品资料")
    if item["relation"] != "same" and not confirm_identity:
        raise ValueError("请确认候选属于当前发行版")
    if item.get("provider") == "local":
        confirmed_candidate(get_default_catalog(), {"source": "local", "external_id": item["provider_id"],
                                                    "title_zh": item["text"]}, meta)
    return item


def adopt_title(proj, candidate_id, revision, *, confirm_identity=False):
    with get_cache_lock(proj.id):
        meta = proj.meta
        item = _checked_candidate(meta, candidate_id, revision, confirm_identity)
        return proj.save_meta(**adoption_patch(meta, item))


def update_title_usage(proj, body):
    with get_cache_lock(proj.id):
        meta = proj.meta
        item = _checked_candidate(meta, body.get("candidate_id"), body.get("title_revision"),
                                  body.get("confirm_identity") is True)
        if item.get("searched_release_id", "") != str(meta.get("release_id") or ""):
            raise ValueError("发行版已变化，请重新搜索译名")
        evidence = edit_usage(item, body)
        if evidence == (item.get("usage_evidence") or []):
            return
        revision = next_title_revision(meta)
        updated = {**item, "usage_evidence": evidence, "usage_revision": revision}
        if "remove_url" in body:
            key = dismissal_key(body["remove_url"])
            removed = next(row for row in item["usage_evidence"] if row["url"] == body["remove_url"])
            dismissed = set(item.get("usage_dismissed", [])) | {key}
            dismissed.update(removed.get("mirror_keys", []))
            updated["usage_dismissed"] = sorted(dismissed)
        candidates = {row["id"]: row for row in meta.get("title_candidates") or []}
        candidates[item["id"]] = updated
        proj.save_meta(title_candidates=list(candidates.values()), title_zh_revision=revision)


def title_outcome(meta, candidates=(), errors=None, *, conflict=False):
    if needs_machine_review(meta):
        return "needs_confirm", "历史机翻展示名，请在详情核对"
    if meta.get("title_zh_kind") == "community" and meta.get("title_zh") and not title_is_protected(meta):
        return "needs_confirm", "历史社区译名，请在详情核对"
    if meta.get("title_zh") and (title_is_protected(meta) or is_real_chinese_title(meta["title_zh"])):
        return "matched", "保留现有译名"
    if title_is_protected(meta):
        return "blank", "用户主动清空"
    if conflict or title_records(meta) or any(row_titles(row) for row in candidates):
        return "needs_confirm", "身份或发行版待核验" if conflict else "候选译名需在详情确认"
    if errors:
        reason = "；".join(f"{site} {error}" for site, error in errors.items() if error)
        return "blank", f"渠道查询未完成（{reason}）"
    return "blank", "尚无可用中文译名"


def title_report(rows):
    counts = dict(matched=0, needs_confirm=0, blank=0)
    for row in rows:
        counts[row["status"]] += 1
    return {**counts, "items": rows}


def project_title_outcome(proj, candidates=(), errors=None, *, conflict=False, adopted=False):
    meta = proj.meta
    status, reason = title_outcome(meta, candidates, errors, conflict=conflict)
    if adopted and status == "matched":
        reason = "本次补齐中文译名"
    return {"project_id": proj.id, "name": meta.get("original_title") or meta.get("name") or proj.id,
            "status": status, "reason": reason}
