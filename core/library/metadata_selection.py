"""从已验证的作品条目分别选取封面和中文名。"""
import re
from urllib.parse import urlsplit

from core.library.chinese_detector import is_real_chinese_title
from core.library.game_inspector import is_likely_japanese_title
from core.library.name_parser import normalize_title_key
from core.library.store_provenance import candidate_sources, manual_sources
from core.library.title_candidates import row_titles

_COVER_ORDER = {
    "ja": ("dlsite", "steam", "bangumi", "vndb", "ymgal", "booth", "itchio"),
    "en": ("steam", "itchio", "vndb", "dlsite", "bangumi", "ymgal", "booth"),
    "other": ("steam", "dlsite", "bangumi", "vndb", "itchio", "ymgal", "booth"),
}
_TITLE_ORDER = {name: index for index, name in enumerate(("steam", "dlsite", "bangumi", "ymgal", "vndb"))}


def select_cover_priority(meta: dict) -> dict[str, int]:
    title = f"{meta.get('original_title') or ''} {meta.get('name') or ''}".strip()
    if is_likely_japanese_title(title, rj_code=str(meta.get("rj_code") or "")):
        group = "ja"
    elif re.search(r"[A-Za-z]", title) and not re.search(r"[぀-ヿ一-鿿]", title):
        group = "en"
    else:
        group = "other"
    return {source: index for index, source in enumerate(_COVER_ORDER[group])}


def verified_cover_rows(meta: dict, rows: list[dict]) -> list[dict]:
    from .cover_candidates import AUTO_COVER_ROLES, card_score, expand_cover_rows
    priority = select_cover_priority(meta)
    release = meta.get('release_id')
    def eligible(row):
        if not row.get('cover_url') or row.get('source') not in priority:
            return False
        if row.get('cover_source') and row['cover_source'] != row['source']:
            return False
        if row.get('cover_external_id') and row.get('external_id') and row['cover_external_id'] != row['external_id']:
            return False
        role = row.get('cover_role', '主图')
        if role not in AUTO_COVER_ROLES:
            return False
        asset_release = row.get('cover_release_id') or row.get('release_id')
        if release and asset_release != release:
            source = row.get('source')
            if asset_release or source not in ('steam', 'dlsite'):
                return False
            return bool(row.get('external_id') and (meta.get('external_ids') or {}).get(source) == row['external_id'])
        return True
    ordered = sorted(
        filter(eligible, expand_cover_rows(rows)),
        key=lambda row: (not bool(release and (row.get('cover_release_id') or row.get('release_id')) == release),
                         row['source'] not in ('steam', 'dlsite'), priority[row['source']], -card_score(meta, row)),
    )
    unique = {}
    for row in ordered:
        unique.setdefault(row['cover_url'], row)
    return list(unique.values())


def is_anchored_store_image(meta: dict, url: str) -> bool:
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
    except ValueError:
        return False
    if parsed.scheme != "https" or parsed.username is not None:
        return False
    path = parsed.path.lower()
    rj = str(meta.get("rj_code") or "").lower()
    if (host == "dlsite.jp" or host.endswith(".dlsite.jp")) and re.fullmatch(r"[rvb]j\d{6,8}", rj):
        return bool(re.search(rf"/{rj}_img_main\.(?:jpe?g|png|webp)$", path))
    appid = str(meta.get("steam_app_id") or "")
    if appid.isdigit() and (host == "steamstatic.com" or host.endswith(".steamstatic.com")):
        return bool(re.search(rf"/apps/{appid}/(?:[a-f0-9]+/)?(?:header|capsule_616x353)(?:_\w+)?\.jpe?g$", path))
    return False


def _title_evidence(row: dict) -> dict:
    return {
        "source": row.get("source") or "",
        "external_id": row.get("external_id") or "",
        "locale": row.get("title_zh_locale") or "",
    }


def _choose_title(meta: dict, rows: list[dict]) -> tuple[dict, list[str]]:
    names = [row for row in rows if row.get("title_zh_kind") in {"official", "community"}
             and row.get("source") in _TITLE_ORDER and is_real_chinese_title(row.get("title_zh"))]
    names.sort(key=lambda row: _TITLE_ORDER[row["source"]])
    # Old store records can label an untranslated fallback as a localized field.
    originals = {normalize_title_key(value) for value in (
        meta.get('internal_title'), meta.get('original_title') or meta.get('name'),
    ) if value and is_likely_japanese_title(value)}
    official = next((row for row in names if row['title_zh_kind'] == 'official'
                     and row['source'] in ('steam', 'dlsite')
                     and normalize_title_key(row['title_zh']) not in originals
                     and normalize_title_key(row['title_zh']) != normalize_title_key(row.get('original_title') or '')), None)
    if official:
        title = {
            "title_zh": official["title_zh"],
            "title_zh_source": official["source"],
            "title_zh_kind": "official",
            "title_zh_locale": official.get("title_zh_locale") or "",
            "title_zh_evidence": [_title_evidence(official)],
        }
    else:
        title = {"title_zh": ""}
    return title, [row["title_zh"] for row in names]


def project_steam_id(meta: dict) -> str:
    external = meta.get("external_ids")
    previous = external.get("steam") if isinstance(external, dict) else ""
    app_id = str(meta.get("steam_app_id") or previous or "").strip()
    return app_id if app_id.isdigit() else ""


def sync_edited_store_ids(meta: dict, updates: dict, *, hint=None) -> None:
    """用户编辑顶层编号时，同步已保存的商店映射，避免清空后又从映射读回。"""
    manual_sources(meta, updates, hint)
    previous = meta.get("external_ids")
    if not isinstance(previous, dict):
        return
    ids = dict(previous)
    for key, source in (("rj_code", "dlsite"), ("steam_app_id", "steam")):
        if key not in updates or source not in ids:
            continue
        if updates[key]:
            ids[source] = updates[key]
        else:
            ids.pop(source)
    if ids != previous:
        updates["external_ids"] = ids


def collect_external_ids(rows: list[dict]) -> dict[str, str]:
    """合并候选的来源编号、独立商店字段与旧版映射，同一来源只允许一个编号。"""
    ids = {}
    for row in rows:
        external = row.get("external_ids")
        pairs = list(external.items()) if isinstance(external, dict) else []
        pairs.extend([("steam", row.get("steam_app_id")), ("dlsite", row.get("rj_code")),
                      (row.get("source"), row.get("external_id"))])
        for source, value in pairs:
            source = str(source or "").strip().lower()
            if not source or source in {"local", "bing_img", "manual"} or type(value) not in (str, int):
                continue
            value = str(value).strip()
            if not value or (source == "steam" and not value.isdigit()):
                continue
            if source == "dlsite":
                value = value.upper()
                if not re.fullmatch(r"[RVB]J\d{6,8}", value):
                    continue
            if ids.setdefault(source, value) != value:
                raise ValueError(f"同一来源的作品编号冲突：{source}")
    return ids


def merge_verified_metadata(meta: dict, rows: list[dict]) -> dict:
    metadata_rows = [row for row in rows if not row.get('cover_only')]
    best = dict(metadata_rows[0] if metadata_rows else rows[0])
    best["external_ids"] = collect_external_ids(rows)
    sources = {}
    for row in metadata_rows:
        for field, origin in candidate_sources(row, collect_external_ids([row])).items():
            if field not in sources or origin["kind"] == "store":
                sources[field] = origin
    best["id_sources"] = sources
    if "steam" in best["external_ids"]:
        best["steam_app_id"] = best["external_ids"]["steam"]
    aliases = []
    for row in metadata_rows:
        for field in ("developer", "original_title", "rj_code"):
            if not best.get(field) and row.get(field):
                best[field] = row[field]
        aliases.extend(row.get("aliases") or [])

    for field in ("title_zh_kind", "title_zh_source", "title_zh_locale", "title_zh_evidence"):
        best.pop(field, None)
    title, alternative_names = _choose_title(meta, metadata_rows)
    best.update(title)
    best["title_candidates"] = [v for row in rows for v in row_titles(row)]
    best["aliases"] = list(dict.fromkeys(aliases + alternative_names + [row["text"] for row in best["title_candidates"]]))

    from .cover_candidates import asset_fields
    covers = verified_cover_rows(meta, rows)
    best['cover_only'] = not metadata_rows
    best['cover_portrait'] = meta.get('cover_portrait') is True
    best['cover_assets'] = [asset_fields(row) for row in covers]
    best.pop('cover_title_visible', None)
    best.update(best['cover_assets'][0] if covers else asset_fields({}))
    return best
