"""存档恢复的目标路径比对与完整替换预览校验。"""
import hashlib
import json
import os

from .save_detection import checked_root_engine, detect_save_dirs
from .save_engine_probes import ROOT_SAVE_PATTERNS, is_root_save, root_save_files


def list_existing_files(target_dir, root_engine):
    if not os.path.isdir(target_dir):
        return {}
    if root_engine:
        return root_save_files(target_dir, root_engine)
    existing = {}
    for cur, _, files in os.walk(target_dir):
        for name in files:
            full = os.path.join(cur, name)
            rel = os.path.relpath(full, target_dir).replace("\\", "/")
            existing[rel] = full
    return existing


def restore_target(proj, target_dir, archive, mode):
    dst = (target_dir or "").strip() or detect_save_dirs(proj)["primary"]
    if not dst:
        # 最后一个存档丢失后，旧版快照仍可恢复到当前游戏根目录。
        game_dir = proj.meta.get("game_dir")
        if not game_dir or not os.path.isdir(game_dir) or proj.meta.get("engine") not in ROOT_SAVE_PATTERNS:
            raise ValueError("未找到目标游戏存档目录，请先手动指定")
        dst = game_dir
    dst = os.path.realpath(dst)
    engine = checked_root_engine(proj, dst)
    if engine and mode == "replace":
        raise ValueError("游戏根目录仅允许合并还原，请改选独立存档目录后再完整替换")
    if engine:
        # 整包拒绝，避免过滤不匹配条目后把完整替换变成清空或部分恢复。
        if archive["unsafe_skipped"] or any(not is_root_save(e["rel"], engine) for e in archive["entries"]):
            patterns = "、".join(ROOT_SAVE_PATTERNS[engine])
            raise ValueError(f"快照含游戏根目录存档范围外的文件，仅允许顶层 {patterns}。请改选独立存档目录")
        for entry in archive["entries"]:
            check_root_slot(os.path.join(dst, entry["rel"]))
    return dst, engine, list_existing_files(dst, engine)


def check_root_slot(path):
    if os.path.islink(path) or (os.path.lexists(path) and not os.path.isfile(path)):
        raise ValueError(f"游戏根目录存档路径不是普通文件：{os.path.basename(path)}")


def _index(paths):
    indexed = {}
    for rel in paths:
        key = os.path.normcase(rel)
        if key in indexed:
            raise ValueError(f"存档路径冲突：{indexed[key]} 与 {rel}，已停止还原")
        indexed[key] = rel
    return indexed


def restore_changes(existing, entries, mode):
    current = _index(existing)
    incoming = _index(entry["rel"] for entry in entries)
    added = sorted(incoming[k] for k in incoming.keys() - current.keys())
    overwritten = sorted(current[k] for k in current.keys() & incoming.keys())
    deleted = sorted(current[k] for k in current.keys() - incoming.keys()) if mode == "replace" else []
    return added, overwritten, deleted


def _digest(path):
    with open(path, "rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def replace_token(zip_path, dst, existing, root_engine=None):
    try:
        state = [root_engine, os.path.realpath(dst), os.path.realpath(zip_path), _digest(zip_path),
                 [(rel, _digest(existing[rel])) for rel in sorted(existing)]]
    except OSError as exc:
        raise ValueError("无法核对快照或目标存档，请关闭游戏后重新预览") from exc
    return hashlib.sha256(json.dumps(state).encode()).hexdigest()


def check_replace_token(token, zip_path, dst, existing, root_engine=None):
    if not token or token != replace_token(zip_path, dst, existing, root_engine):
        raise ValueError("完整替换预览缺失或已失效，存档可能已变化，请重新预览并确认")
