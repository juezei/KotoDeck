"""C3 游戏库增强：智能集合（内置+自定义）、批量整理、安全目录迁移与存档时间线。"""
from __future__ import annotations

from datetime import datetime
from functools import wraps
import math
import os
import shutil
import threading
import time
import uuid

from core.common import load_json, save_json
import core.library.project as project_mod
from core.library.saves import list_backups

COLLECTIONS_FILENAME = "_smart_collections.json"
VALID_PLAY_STATUSES = ("unplayed", "playing", "completed", "dropped")
VALID_TRANSLATION_MODES = ("auto", "pack_only")
_COLLECTION_WRITE_LOCK = threading.Lock()

BUILTIN_COLLECTIONS = (
    {"id": "builtin:all", "name": "全部游戏", "builtin": True, "rules": {}},
    {"id": "builtin:favorite", "name": "我的收藏", "builtin": True, "rules": {"favorite": True}},
    {"id": "builtin:recent", "name": "最近游玩", "builtin": True, "rules": {"recent_days": 14}},
    {"id": "builtin:playing", "name": "游玩中", "builtin": True, "rules": {"play_status": "playing"}},
    {"id": "builtin:unplayed", "name": "未开始", "builtin": True, "rules": {"play_status": "unplayed"}},
    {"id": "builtin:mounted", "name": "已挂载汉化", "builtin": True, "rules": {"hook_installed": True}},
    {"id": "builtin:missing_meta", "name": "待补齐封面/译名", "builtin": True, "rules": {"missing_meta": True}},
    {"id": "builtin:multi_version", "name": "多版本共存", "builtin": True, "rules": {"min_versions": 2}},
)


from core.storage_paths import get_collections_path as _resolve_collections_path


def _collections_path(projects_dir: str | None = None) -> str:
    root = projects_dir or project_mod.PROJECTS_DIR
    return _resolve_collections_path(root)


def _load_custom_collections(projects_dir: str | None = None) -> list[dict]:
    p = _collections_path(projects_dir)
    if not os.path.isfile(p):
        return []
    raw = load_json(p, {})
    items = raw.get("collections") if isinstance(raw, dict) else []
    return [dict(x) for x in (items or []) if isinstance(x, dict) and x.get("id") and x.get("name")]


def _save_custom_collections(items: list[dict], projects_dir: str | None = None) -> None:
    p = _collections_path(projects_dir)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    save_json(p, {"schema_version": 1, "updated_at": int(time.time()), "collections": items})


def match_project_rules(stats: dict, rules: dict, *, now_ts: int | None = None) -> bool:
    """判断单个游戏 stats 是否命中智能集合规则。"""
    if not isinstance(rules, dict) or not rules:
        return True
    now = int(now_ts if now_ts is not None else time.time())

    # 手动加入的项目 ID 列表（支持与动态规则二选一或组合）
    manual_ids = rules.get("project_ids")
    if isinstance(manual_ids, list) and (manual_ids or rules.get("manual_selection_empty") is True):
        allowed = {str(x).strip() for x in manual_ids if str(x).strip()}
        if str(stats.get("id") or "").strip() not in allowed:
            return False

    if rules.get("favorite") is True and not stats.get("favorite"):
        return False
    if rules.get("favorite") is False and stats.get("favorite"):
        return False

    if rules.get("hook_installed") is True and not stats.get("hook_installed"):
        return False
    if rules.get("hook_installed") is False and stats.get("hook_installed"):
        return False

    st_rule = str(rules.get("play_status") or "").strip().lower()
    if st_rule and str(stats.get("play_status") or "").lower() != st_rule:
        return False

    eng_rule = str(rules.get("engine") or "").strip().lower()
    if eng_rule:
        eng = str(stats.get("engine") or "").lower()
        if eng_rule == "rpgmaker":
            if not eng.startswith("rpgmaker"):
                return False
        elif eng != eng_rule:
            return False

    tags_rule = rules.get("tags")
    if isinstance(tags_rule, list) and tags_rule:
        ptags = {str(t).strip().lower() for t in (stats.get("tags") or []) if str(t).strip()}
        req = [str(t).strip().lower() for t in tags_rule if str(t).strip()]
        if req and not all(t in ptags for t in req):
            return False

    recent_days = int(rules.get("recent_days") or 0)
    if recent_days > 0:
        last_ts = max(int(stats.get("last_launched_at") or 0), int(stats.get("last_played_at") or 0))
        if last_ts <= 0 or (now - last_ts) > recent_days * 86400:
            return False

    if rules.get("missing_meta") is True:
        has_zh = bool(str(stats.get("title_zh") or "").strip())
        has_cov = bool(stats.get("has_cover"))
        if has_zh and has_cov:
            return False

    min_ver = int(rules.get("min_versions") or 0)
    if min_ver > 0 and int(stats.get("version_count") or 1) < min_ver:
        return False

    min_hours = float(rules.get("min_play_hours") or 0.0)
    if min_hours > 0 and float(stats.get("play_seconds") or 0) < min_hours * 3600.0:
        return False

    kw = str(rules.get("keyword") or "").strip().lower()
    if kw:
        hay = " ".join([
            str(stats.get("name") or ""),
            str(stats.get("title_zh") or ""),
            str(stats.get("search_title_zh") or ""),
            str(stats.get("original_title") or ""),
            str(stats.get("developer") or ""),
            " ".join(str(x) for x in (stats.get("tags") or [])),
            str(stats.get("note") or ""),
        ]).lower()
        if kw not in hay:
            return False

    return True


def list_smart_collections(project_stats_list: list[dict], *, projects_dir: str | None = None, now_ts: int | None = None) -> list[dict]:
    """返回内置 + 自定义智能集合，并附带命中的 project_ids 与计数。"""
    all_defs = [dict(x) for x in BUILTIN_COLLECTIONS] + [
        {**c, "builtin": False} for c in _load_custom_collections(projects_dir)
    ]
    out = []
    for c in all_defs:
        rules = c.get("rules") if isinstance(c.get("rules"), dict) else {}
        matched = [p["id"] for p in project_stats_list if match_project_rules(p, rules, now_ts=now_ts)]
        out.append({
            "id": c["id"],
            "name": c["name"],
            "builtin": bool(c.get("builtin", False)),
            "rules": rules,
            "count": len(matched),
            "project_ids": matched,
        })
    return out


def _has_filter(rules: dict) -> bool:
    """仅计入 match_project_rules 实际执行的条件，保留显式的 False 筛选。"""
    for key, value in rules.items():
        if key in ("favorite", "hook_installed") and isinstance(value, bool):
            return True
        if key == "missing_meta" and value is True:
            return True
        if key in ("engine", "play_status", "keyword") and isinstance(value, str) and value.strip():
            return True
        if key in ("tags", "project_ids") and isinstance(value, list):
            if any(isinstance(item, str) and item.strip() for item in value):
                return True
    return False


def _serialize_collection_write(fn):
    @wraps(fn)
    def locked(*args, **kwargs):
        with _COLLECTION_WRITE_LOCK:
            return fn(*args, **kwargs)
    return locked


@_serialize_collection_write
def save_custom_collection(name: str, rules: dict, *, collection_id: str = "", projects_dir: str | None = None) -> dict:
    clean_name = str(name or "").strip()
    if not clean_name:
        raise ValueError("集合名称不能为空")
    if not isinstance(rules, dict):
        raise ValueError("集合规则格式无效")
    has_limit = False
    for key, parse in (("recent_days", int), ("min_versions", int), ("min_play_hours", float)):
        try:
            limit = parse(rules.get(key) or 0)
            if not math.isfinite(limit) or limit < 0 or isinstance(rules.get(key), bool):
                raise ValueError
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"集合条件 {key} 需要有效的非负数") from exc
        has_limit = has_limit or limit > 0
    if not has_limit and not _has_filter(rules):
        raise ValueError("请至少选择一个有效的筛选条件或手动加入游戏，空条件会匹配全部游戏")

    items = _load_custom_collections(projects_dir)
    cid = str(collection_id or "").strip()
    now = int(time.time())
    if cid:
        if cid.startswith("builtin:"):
            raise ValueError("不能修改内置智能集合")
        target = next((x for x in items if x["id"] == cid), None)
        if not target:
            raise ValueError(f"未找到智能集合：{cid}")
        target["name"] = clean_name
        target["rules"] = dict(rules)
        target["updated_at"] = now
        saved = dict(target)
    else:
        saved = {
            "id": f"col_{now}_{uuid.uuid4().hex[:6]}",
            "name": clean_name,
            "builtin": False,
            "rules": dict(rules),
            "created_at": now,
            "updated_at": now,
        }
        items.append(saved)
    _save_custom_collections(items, projects_dir)
    return saved


@_serialize_collection_write
def delete_custom_collection(collection_id: str, *, projects_dir: str | None = None) -> dict:
    cid = str(collection_id or "").strip()
    if not cid or cid.startswith("builtin:"):
        raise ValueError("不能删除内置智能集合")
    items = _load_custom_collections(projects_dir)
    nxt = [x for x in items if x["id"] != cid]
    if len(nxt) == len(items):
        raise ValueError(f"未找到智能集合：{cid}")
    _save_custom_collections(nxt, projects_dir)
    return {"ok": True, "deleted": cid}


@_serialize_collection_write
def remove_project_from_collections(project_id, *, projects_dir, check_path, write_json):
    path = check_path(_collections_path(projects_dir))
    raw = load_json(path, {})
    items = raw.get("collections") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        return
    changed = False
    for collection in items:
        rules = collection.get("rules") if isinstance(collection, dict) else None
        ids = rules.get("project_ids") if isinstance(rules, dict) else None
        if not isinstance(ids, list):
            continue
        remaining = [pid for pid in ids if os.path.normcase(str(pid).strip()) != os.path.normcase(project_id)]
        if len(remaining) != len(ids):
            rules["project_ids"] = remaining
            if not remaining:
                rules["manual_selection_empty"] = True
            changed = True
    if changed:
        write_json(path, {**raw, "updated_at": int(time.time())})


def batch_organize_projects(
    projects_by_id: dict,
    project_ids: list[str],
    *,
    add_tags: list[str] | None = None,
    remove_tags: list[str] | None = None,
    favorite: bool | None = None,
    play_status: str | None = None,
    translation_mode: str | None = None,
) -> dict:
    """批量整理游戏：添加/移除标签、收藏状态、游玩状态与翻译模式。"""
    if play_status is not None and play_status != "" and play_status not in VALID_PLAY_STATUSES:
        raise ValueError(f"不支持的游玩状态：{play_status}")
    if translation_mode is not None and translation_mode != "" and translation_mode not in VALID_TRANSLATION_MODES:
        raise ValueError(f"不支持的翻译模式：{translation_mode}")

    add_list = [str(t).strip() for t in (add_tags or []) if str(t).strip()]
    rem_set = {str(t).strip().lower() for t in (remove_tags or []) if str(t).strip()}

    updated = 0
    updated_projects = []
    for pid in dict.fromkeys(str(x).strip() for x in (project_ids or []) if str(x).strip()):
        proj = projects_by_id.get(pid)
        if not proj:
            continue
        m = proj.meta
        upd: dict = {}
        if add_list or rem_set:
            cur_tags = [str(t).strip() for t in (m.get("tags") or []) if str(t).strip()]
            cur_tags = [t for t in cur_tags if t.lower() not in rem_set]
            low_existing = {t.lower() for t in cur_tags}
            for t in add_list:
                if t.lower() not in low_existing:
                    cur_tags.append(t)
                    low_existing.add(t.lower())
            upd["tags"] = cur_tags
        if favorite is not None:
            upd["favorite"] = bool(favorite)
        if play_status:
            upd["play_status"] = play_status
        if translation_mode:
            upd["translation_mode"] = translation_mode
        if upd:
            proj.save_meta(**upd)
            updated += 1
            updated_projects.append(proj.stats())
    return {"ok": True, "updated": updated, "projects": updated_projects}


def migrate_project_directory(
    proj,
    new_game_dir: str,
    *,
    mode: str = "relocate",
    install_id: str = "",
) -> dict:
    """游戏目录迁移：relocate 仅重绑已移动的目录；move 将磁盘目录移动到新路径并同步全部记录。"""
    from .project_lifecycle import INSTALLATION_OWNERSHIP_LOCK, canonical_path, reject_reserved_installations

    with proj.write_scope(), INSTALLATION_OWNERSHIP_LOCK:
        reject_reserved_installations(proj.projects_dir, {canonical_path(new_game_dir.strip().strip('"'))})
        return _migrate_project_directory(proj, new_game_dir, mode, install_id)


def _migrate_project_directory(proj, new_game_dir, mode, install_id):
    norm_mode = str(mode or "relocate").strip().lower()
    if norm_mode not in ("relocate", "move"):
        raise ValueError(f"不支持的迁移模式：{mode}（仅支持 relocate / move）")
    if proj._is_running():
        raise ValueError("该游戏正在运行中，请先退出游戏再迁移目录")

    target_dir = os.path.abspath(str(new_game_dir or "").strip().strip('"'))
    if not target_dir:
        raise ValueError("目标目录路径不能为空")

    insts = proj.get_installations()
    active_id = install_id or proj.meta.get("active_installation_id") or (insts[0]["id"] if insts else "")
    target_inst = next((x for x in insts if x.get("id") == active_id), None)
    old_dir = os.path.abspath((target_inst.get("game_dir") if target_inst else proj.meta.get("game_dir")) or "")

    if norm_mode == "move":
        if not old_dir or not os.path.isdir(old_dir):
            raise ValueError(f"原游戏目录不存在，无法执行物理移动：{old_dir}")
        if os.path.normcase(old_dir) == os.path.normcase(target_dir):
            raise ValueError("目标目录与原目录相同")
        if os.path.exists(target_dir):
            if os.path.isfile(target_dir) or (os.path.isdir(target_dir) and os.listdir(target_dir)):
                raise ValueError(f"目标路径已存在且非空，已取消移动以防覆写：{target_dir}")
            os.rmdir(target_dir)
        os.makedirs(os.path.dirname(target_dir), exist_ok=True)
        shutil.move(old_dir, target_dir)
    else:
        if not os.path.isdir(target_dir):
            raise ValueError(f"目标目录不存在：{target_dir}")

    # 同步更新 installations 与顶层 game_dir / exe_path
    old_exe = (target_inst.get("exe_path") if target_inst else proj.meta.get("exe_path")) or ""
    new_exe = ""
    if old_exe and old_dir:
        try:
            rel_exe = os.path.relpath(old_exe, old_dir)
            cand_exe = os.path.join(target_dir, rel_exe)
            if os.path.isfile(cand_exe):
                new_exe = os.path.abspath(cand_exe)
        except ValueError:
            pass

    if target_inst:
        from .chinese_localization import FIELD, classify
        previous = dict(target_inst)
        target_inst["game_dir"] = target_dir
        target_inst["exe_path"] = new_exe
        target_inst[FIELD] = classify(target_inst, previous=previous)
    upd = {"installations": insts}
    if not install_id or active_id == proj.meta.get("active_installation_id") or not proj.meta.get("active_installation_id"):
        upd["game_dir"] = target_dir
        upd["exe_path"] = new_exe
    proj.save_meta(**upd)
    return {
        "ok": True,
        "mode": norm_mode,
        "old_dir": old_dir,
        "new_dir": target_dir,
        "exe_path": new_exe,
    }


def _classify_backup_kind(note: str, auto: bool) -> str:
    n = str(note or "")
    if "安全备份" in n:
        return "safety"
    if "升级前" in n:
        return "upgrade"
    if "退出" in n:
        return "auto_exit"
    if "启动前" in n:
        return "auto_launch"
    return "auto" if auto else "manual"


def build_save_timeline(vault_dir: str, project_id: str = "") -> dict:
    """构建按日期分组的存档时间线，附带类型标签与相邻快照大小变化。"""
    backups = list_backups(vault_dir, project_id=project_id)

    def _sort_key(item: dict) -> tuple[int, int, str]:
        ts = int(item.get("created_at") or 0)
        fn = str(item.get("filename") or "")
        mtime_ns = 0
        if fn and vault_dir:
            fp = os.path.join(vault_dir, fn)
            try:
                mtime_ns = os.stat(fp).st_mtime_ns
            except OSError:
                mtime_ns = 0
        return (ts, mtime_ns, str(item.get("id") or ""))

    # 按精确时间正序计算相邻大小差，再严格逆序分组展示（解决同秒多快照排序并列）
    asc = sorted(backups, key=_sort_key)
    prev_size_by_proj: dict[str, int] = {}
    enriched = []
    for b in asc:
        pid = str(b.get("project_id") or "")
        sz = int(b.get("raw_size") or b.get("zip_size") or 0)
        prev_sz = prev_size_by_proj.get(pid)
        delta = (sz - prev_sz) if prev_sz is not None else 0
        prev_size_by_proj[pid] = sz
        ts = int(b.get("created_at") or 0)
        dt = datetime.fromtimestamp(ts) if ts > 0 else datetime.now()
        enriched.append({
            **b,
            "kind": _classify_backup_kind(b.get("note", ""), bool(b.get("auto"))),
            "date": dt.strftime("%Y-%m-%d"),
            "time_str": dt.strftime("%H:%M:%S"),
            "delta_bytes": delta,
        })

    enriched.reverse()
    groups_map: dict[str, list[dict]] = {}
    for item in enriched:
        groups_map.setdefault(item["date"], []).append(item)

    groups = [{"date": d, "count": len(rows), "items": rows} for d, rows in groups_map.items()]
    return {"total": len(enriched), "groups": groups}
