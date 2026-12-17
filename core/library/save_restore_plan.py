"""存档恢复的目标路径比对与完整替换预览校验。"""
import hashlib
import json
import os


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


def replace_token(zip_path, dst, existing):
    try:
        state = [os.path.realpath(dst), os.path.realpath(zip_path), _digest(zip_path),
                 [(rel, _digest(existing[rel])) for rel in sorted(existing)]]
    except OSError as exc:
        raise ValueError("无法核对快照或目标存档，请关闭游戏后重新预览") from exc
    return hashlib.sha256(json.dumps(state).encode()).hexdigest()


def check_replace_token(token, zip_path, dst, existing):
    if not token or token != replace_token(zip_path, dst, existing):
        raise ValueError("完整替换预览缺失或已失效，存档可能已变化，请重新预览并确认")
