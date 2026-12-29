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


def _path(value):
    return os.path.normcase(os.path.abspath(value)) if value else ""


def active_installation(meta):
    path = _path(meta.get("game_dir"))
    matches = [i for i in meta.get("installations", ()) or ()
               if isinstance(i, dict) and path and _path(i.get("game_dir")) == path]
    active_id = meta.get("active_installation_id")
    return next((i for i in matches if i.get("id") == active_id), matches[0] if matches else {})


def active_localization(meta):
    return active_installation(meta).get(FIELD) or {}


def verified_official(localization):
    return (localization.get("has_chinese") is True and localization.get("source") == "official"
            and localization.get("verified") is True)


def classify(installation, *, previous=None, refresh=False):
    known = (previous or {}).get(FIELD)
    same_release = previous and all(
        previous.get(key, "") == installation.get(key, "") for key in ("engine", "version", "edition", "platform")
    ) and _path(previous.get("game_dir")) == _path(installation.get("game_dir"))
    if known and same_release and (not refresh or known.get("reviewed") or known.get("verified")):
        return known
    return detect_bundled_chinese(installation.get("game_dir", ""), installation.get("engine", ""))


def review_installation(proj, install_id, *, source, has_chinese, evidence, expected_game_dir=""):
    evidence = str(evidence or "").strip()
    if source not in SOURCES or (has_chinese is not None and type(has_chinese) is not bool) or not evidence:
        raise ValueError("请选择中文情况与来源，并填写当前安装版本的核验依据")
    if source != "unknown" and has_chinese is not True:
        raise ValueError("确认来源前须核验该安装含中文")
    if len(evidence) > 2000:
        raise ValueError("核验依据不能超过 2000 字")
    with get_cache_lock(proj.id):
        installations = proj.get_installations()
        target = next((i for i in installations if i.get("id") == install_id), None)
        if not target:
            raise ValueError("未找到指定版本安装记录")
        if expected_game_dir and _path(expected_game_dir) != _path(target["game_dir"]):
            raise ValueError("安装目录已变更，请重新核验")
        if not os.path.isdir(target["game_dir"]):
            raise ValueError("安装目录不可用，无法核验当前版本")
        target[FIELD] = {
            "has_chinese": has_chinese,
            "source": source,
            "verified": source != "unknown",
            "reviewed": True,
            "reason": evidence,
            "evidence": [evidence],
        }
        proj.save_meta(installations=installations)
    return target[FIELD]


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
            row["cached"] = existing.get(row["src"], "")
        return {**result, "installation_id": target.get("id", ""), "offset": offset, "limit": limit}
