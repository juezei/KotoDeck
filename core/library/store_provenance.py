"""商店编号逐字段出处。出处仅供核对，不能用来提升编号的可信度。"""
import json


STORE_FIELDS = {"dlsite": "rj_code", "steam": "steam_app_id"}


def _matching(sources, field, value):
    row = sources.get(field) if isinstance(sources, dict) else None
    if (isinstance(row, dict) and row.get("value") == value and row.get("kind")
            and STORE_FIELDS.get(row.get("site")) == field):
        return row
    return {}


def id_sources(meta):
    """展示仅使用已保存的证据，避免列出项目时重新读盘或给历史值猜测出处。"""
    installation = meta.get("active_installation_id")
    active = next((i for i in meta.get("installations") or [] if i.get("id") == installation), {})
    hints = meta.get("id_evidence", active.get("id_evidence")) or []
    result = {}
    for site, field in STORE_FIELDS.items():
        value = str(meta.get(field) or (meta.get("external_ids") or {}).get(site) or "").strip().upper()
        if not value:
            continue
        saved = _matching(meta.get("id_sources"), field, value)
        if saved and saved.get("method") != "hint":
            result[field] = saved
            continue
        hint = next((row for row in hints if row.get("site") == site and row.get("value") == value), None)
        if hint and hint.get("kind") != "unknown":
            result[field] = {**hint, "method": "hint"}
        else:
            result[field] = dict(site=site, value=value, kind="unknown", method="unknown")
    return result


def release_conflict(meta, incoming):
    links = meta.get("release_links") or []
    release = meta.get("release_id")
    existing = meta.get("external_ids") or {}
    for site, field in STORE_FIELDS.items():
        value = incoming.get(site) or incoming.get(field)
        if not value:
            continue
        records = [row for row in links if row.get("site") == site]
        same = {row.get("external_id") for row in records if row.get("relation") == "same_release"}
        if same and value not in same:
            return "编号与已选发行记录不符"
        if not same and any(row.get("relation") == "related" and row.get("external_id") == value for row in records):
            return "该编号属于另一发行版，请先核对发行记录"
        if release and value != (existing.get(site) or meta.get(field)):
            if not any(row.get("relation") == "same_release" and row.get("release_id") == release
                       and row.get("external_id") == value for row in records):
                return "缺少同一发行记录的商店编号证据，请重新核对发行版"
    return ""


def validate_store_ids(meta, incoming):
    from .id_evidence import conflicts
    if not incoming.keys() & {"steam", "dlsite", "vndb"}:
        return
    conflict = conflicts(meta) or release_conflict(meta, incoming)
    if conflict:
        raise ValueError(conflict)
    for site, value in incoming.items():
        confirmed = (meta.get("confirmed_store_ids") or {}).get(site)
        if confirmed and confirmed != value:
            raise ValueError(f"与已确认的 {site} 编号冲突")


def sync_identity(meta, updates):
    if not updates.keys() & {"active_installation_id", "installations", "external_ids", "rj_code",
                            "steam_app_id", "release_id", "id_sources"}:
        return
    current = meta | updates
    sources = id_sources(current)
    if sources != (current.get("id_sources") or {}):
        updates["id_sources"] = sources
    if meta.get("release_id") and "release_id" not in updates:
        ids = current.get("external_ids") or {}
        previous = meta.get("external_ids") or {}
        stores = {site: ids.get(site) or current.get(field) for site, field in STORE_FIELDS.items()}
        removed = any((previous.get(site) or meta.get(field)) and not stores[site]
                      for site, field in STORE_FIELDS.items())
        if (current.get("active_installation_id") != meta.get("active_installation_id")
                or ids.get("vndb") != previous.get("vndb") or removed or release_conflict(meta, stores)
                or any(ids.get(site) and current.get(field) and ids[site] != current[field]
                       for site, field in STORE_FIELDS.items())):
            updates.update(release_id="", release_links=[])
    if current.get("release_id") != meta.get("release_id") and meta.get("release_links"):
        updates.setdefault("release_links", [])


def manual_sources(meta, updates, hint=None):
    sources = id_sources(meta)
    for site, field in STORE_FIELDS.items():
        if field not in updates:
            continue
        value = updates[field]
        if value != meta.get(field, ""):
            updates["release_id"] = ""
        if not value:
            sources.pop(field, None)
            continue
        previous = hint or _matching(sources, field, value)
        if previous and previous.get("kind") != "unknown":
            sources[field] = {**previous, "method": "confirmed"}
        else:
            sources[field] = dict(site=site, value=value, kind="manual", method="confirmed")
    updates["id_sources"] = sources


def candidate_sources(candidate, ids):
    """仅本站条目属于直接证据。多源候选按每个编号的原始条目回传。"""
    result = {}
    provider = candidate.get("source") or ""
    for site, field in STORE_FIELDS.items():
        value = ids.get(site)
        if not value:
            continue
        recorded = _matching(candidate.get("id_sources"), field, value)
        if recorded:
            result[field] = recorded
        elif provider == site:
            result[field] = dict(site=site, value=value, kind="store", source=site, external_id=value)
        else:
            result[field] = dict(site=site, value=value, kind="reference" if provider else "unknown",
                                 source=provider, external_id=candidate.get("external_id") or "")
    return result


def apply_candidate_sources(meta, updates, candidate, ids, *, confirmed):
    previous = id_sources(meta)
    sources = previous.copy()
    for field, row in candidate_sources(candidate, ids).items():
        if previous.get(field, {}).get("method") == "confirmed":
            continue
        if previous.get(field, {}).get("method") == "verified" and not confirmed:
            continue
        sources[field] = {**row, "method": "confirmed" if confirmed else "verified"}
    if sources != previous:
        updates["id_sources"] = sources


def catalog_sources(ids, raw, incoming=None):
    try:
        previous = json.loads(raw)
    except (ValueError, TypeError):
        previous = {}
    result = {}
    for site, field in STORE_FIELDS.items():
        value = ids.get(site)
        if not value:
            continue
        row = _matching(incoming, field, value)
        old = _matching(previous, field, value)
        if old and (not row or row.get("kind") == "unknown" or old.get("method") == "confirmed"):
            row = old
        if row:
            result[field] = row
    return result
