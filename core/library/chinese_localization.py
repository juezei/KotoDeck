"""Installation-scoped Chinese evidence and read-only reference translations."""
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from core.common import load_json

from core.library.chinese_detector import detect_bundled_chinese
from core.library.project_cache import get_cache_lock

FIELD = "chinese_localization"
SOURCES = ("official", "community", "machine", "unknown")
_OMITTED = object()


def _path(value):
    return os.path.normcase(os.path.abspath(value)) if value else ""


def active_installation(meta):
    path = _path(meta.get("game_dir"))
    matches = [i for i in meta.get("installations", ()) or ()
               if isinstance(i, dict) and path and _path(i.get("game_dir")) == path]
    active_id = meta.get("active_installation_id")
    return next((i for i in matches if i.get("id") == active_id), matches[0] if matches else {})


def active_localization(meta):
    value = active_installation(meta).get(FIELD)
    return with_comparison(value, None, 0) if value else {}


def verified_official(localization):
    """Compatibility for old automation callers. Tags never disable automation."""
    return False


def _manually_reviewed(localization):
    return isinstance(localization, dict) and (
        localization.get("manual_source") in SOURCES or localization.get("reviewed") is True
    )


def _manual_tag(value):
    if not _manually_reviewed(value):
        return {}
    source = value.get("manual_source", value.get("source"))
    note = value.get("manual_evidence")
    if note is None and isinstance(value.get("evidence"), list) and value["evidence"]:
        note = value["evidence"][0]
    return {"manual_source": source if source in SOURCES else "unknown",
            "reviewed": True, "manual_evidence": note or ""}


def with_comparison(localization, existing, total, *, sealed=False):
    """Derive presence from this installation's aligned rows, without I/O or metadata edits."""
    value = localization if isinstance(localization, dict) else {}
    evidence = value.get("evidence") if isinstance(value.get("evidence"), list) else []
    if _manually_reviewed(value) and "manual_evidence" not in value:
        evidence = []  # Legacy review notes lived in the evidence list.
    present = None
    comparable = total is not None and total > 0 and existing is not None
    if comparable and existing > 0:
        state, present, reason = "present", True, "提取对照发现已有中文"
    elif sealed:
        state, reason = "unknown", "封包内容无法完整对照，中文情况未知"
    elif comparable and existing == 0:
        state, present, reason = "absent", False, "本次可对照的原文中未找到已有中文"
    else:
        state, reason = "pending", "待提取对照"
    return {"has_chinese": present, "comparison_state": state, "source": "unknown", "verified": False,
            "reason": reason, "evidence": list(evidence), **_manual_tag(value)}


def preserve_manual_reviews(current, incoming, *, reviewed_installation_id):
    """Keep the latest user choice when a writer saves an earlier installation snapshot."""
    localizations = {item["id"]: item.get(FIELD) for item in current
                     if isinstance(item, dict) and item.get("id")}
    for item in incoming:
        if not isinstance(item, dict):
            continue
        install_id = item.get("id")
        if install_id == reviewed_installation_id or install_id not in localizations:
            continue
        latest = localizations[install_id]
        if _manually_reviewed(latest) or _manually_reviewed(item.get(FIELD)):
            if latest is None:
                item.pop(FIELD, None)
            else:
                item[FIELD] = latest


def classify(installation, *, previous=None, refresh=False):
    known = (previous or {}).get(FIELD)
    if not isinstance(known, dict):
        known = {}
    same_release = previous and all(
        previous.get(key, "") == installation.get(key, "") for key in ("engine", "version", "edition", "platform")
    ) and _path(previous.get("game_dir")) == _path(installation.get("game_dir"))
    same_installation = previous and previous.get("id") == installation.get("id")
    if same_installation and same_release and not refresh and known.get("comparison_state") == "pending":
        return known
    result = detect_bundled_chinese(installation.get("game_dir", ""), installation.get("engine", ""))
    if same_installation:
        result.update(_manual_tag(known))
    return result


def review_installation(proj, install_id, *, manual_source=_OMITTED, source=None,
                        has_chinese=_OMITTED, evidence=None, expected_game_dir=""):
    legacy = manual_source is _OMITTED
    if legacy:
        manual_source = source
        evidence = str(evidence or "").strip()
        if has_chinese is _OMITTED:
            has_chinese = None
        if not evidence or manual_source not in SOURCES:
            raise ValueError("请选择中文情况与来源，并填写当前安装版本的核验依据")
        if manual_source != "unknown" and has_chinese is not True:
            raise ValueError("确认来源前须核验该安装含中文")

    with proj.write_scope():
        installations = proj.get_installations()
        target = next((i for i in installations if i.get("id") == install_id), None)
        if not target:
            raise ValueError("未找到指定版本安装记录")
        if expected_game_dir and _path(expected_game_dir) != _path(target["game_dir"]):
            raise ValueError("安装目录已变更，请重新核验")
        if legacy and not os.path.isdir(target["game_dir"]):
            raise ValueError("安装目录不可用，无法核验当前版本")
        tag = {} if manual_source is None else _manual_localization(manual_source, has_chinese, evidence)
        localization = {**classify(target), **tag}
        target[FIELD] = localization
        proj.save_meta(installations=installations, chinese_review_installation_id=install_id)
    return localization


def _manual_localization(source, has_chinese, evidence):
    if source not in SOURCES:
        raise ValueError("中文来源无效")
    if has_chinese is not _OMITTED and has_chinese is not None and not isinstance(has_chinese, bool):
        raise ValueError("中文情况或来源无效")
    if evidence is not None and not isinstance(evidence, str):
        raise ValueError("核验依据须为文本")
    evidence = (evidence or "").strip()
    if len(evidence) > 2000:
        raise ValueError("核验依据不能超过 2000 字")
    return {"manual_source": source, "reviewed": True, "manual_evidence": evidence}


def _cached_translations(proj, sources):
    if not sources:
        return {}
    if os.path.isfile(proj.cache_db_path):
        uri = Path(proj.cache_db_path).resolve().as_uri() + "?mode=ro"
        placeholders = ",".join("?" for _ in sources)
        with closing(sqlite3.connect(uri, uri=True)) as conn:
            if conn.execute("SELECT 1 FROM sqlite_master WHERE name='entries'").fetchone():
                return dict(conn.execute(f"SELECT src, dst FROM entries WHERE src IN ({placeholders})", sources))
    legacy = load_json(proj.cache_path, {})
    return {src: legacy[src] for src in sources if src in legacy} if isinstance(legacy, dict) else {}


def preview_translations(proj, install_id="", *, offset=0, limit=50):
    from adapters import BY_NAME

    with get_cache_lock(proj.id):
        current = proj.meta
        target = active_installation(current)
        if install_id:
            target = next((i for i in proj.get_installations() if i.get("id") == install_id), None)
            if not target:
                raise ValueError("未找到指定版本安装记录")
        target = target or current
        path = target.get("game_dir") or ""
        if not os.path.isdir(path):
            raise ValueError("安装目录不可用")
        adapter = BY_NAME.get(target.get("engine") or current.get("engine"), BY_NAME["generic"])
        result = adapter.localization_preview(path, offset=offset, limit=limit)
        existing = _cached_translations(proj, [row["src"] for row in result["rows"]])
        for row in result["rows"]:
            row.pop("machine", None)  # XUnity filenames do not establish the translation's origin.
            row["cached"] = existing.get(row["src"], "")
        return {**result, "installation_id": target.get("id", ""), "offset": offset, "limit": limit}
