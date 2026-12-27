"""从已验证的作品条目分别选取封面和中文名。"""
import re
from urllib.parse import urlsplit

from core.library.chinese_detector import is_real_chinese_title
from core.library.game_inspector import is_likely_japanese_title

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
    priority = select_cover_priority(meta)
    return sorted(
        (row for row in rows if row.get("cover_url") and row.get("source") in priority),
        key=lambda row: priority[row["source"]],
    )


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


def _choose_title(rows: list[dict]) -> tuple[dict, list[str]]:
    names = [row for row in rows if row.get("title_zh_kind") in {"official", "community"}
             and row.get("source") in _TITLE_ORDER and is_real_chinese_title(row.get("title_zh"))]
    names.sort(key=lambda row: _TITLE_ORDER[row["source"]])
    official = next((row for row in names if row["title_zh_kind"] == "official"), None)
    if official:
        title = {
            "title_zh": official["title_zh"],
            "title_zh_source": official["source"],
            "title_zh_kind": "official",
            "title_zh_evidence": [_title_evidence(official)],
        }
    else:
        title = {"title_zh": ""}
    return title, [row["title_zh"] for row in names]


def merge_verified_metadata(meta: dict, rows: list[dict]) -> dict:
    best = dict(rows[0])
    aliases = []
    for row in rows:
        for field in ("developer", "original_title", "rj_code"):
            if not best.get(field) and row.get(field):
                best[field] = row[field]
        aliases.extend(row.get("aliases") or [])

    for field in ("title_zh_kind", "title_zh_source", "title_zh_locale", "title_zh_evidence"):
        best.pop(field, None)
    title, alternative_names = _choose_title(rows)
    best.update(title)
    best["aliases"] = list(dict.fromkeys(aliases + alternative_names))

    covers = verified_cover_rows(meta, rows)
    cover = covers[0] if covers else {}
    best["cover_url"] = cover.get("cover_url", "")
    best["cover_source"] = cover.get("source", "")
    return best
