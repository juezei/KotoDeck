"""WebDAV 存档快照。同步只补齐缺失项，单端删除不传播。"""
import hashlib
import io
import json
import os
from pathlib import Path, PureWindowsPath
import tempfile
import zipfile
import zlib

from .cloud_storage import _safe_game_folder
from .save_restore import SaveRestoreError, inspect_save_archive

META_ENTRY = "nexttrans_save_meta.json"
ZIP_ERRORS = (KeyError, ValueError, RuntimeError, EOFError, zipfile.BadZipFile, zlib.error)


class InvalidSnapshot(ValueError):
    """仅表示单个快照损坏，传输、归属和冲突错误仍须停止同步。"""


def read_meta(path):
    try:
        with zipfile.ZipFile(path) as archive:
            meta = json.loads(archive.read(META_ENTRY))
            return meta if isinstance(meta, dict) else None
    except ZIP_ERRORS:
        return None


def valid_filename(name):
    return (isinstance(name, str) and name.lower().endswith(".zip") and len(name) > 4
            and not any(ch in name for ch in '\\/:*?"<>|\0') and not PureWindowsPath(name).is_reserved())


def list_snapshots(backend, project_id=""):
    folder = _safe_game_folder(project_id) if project_id else ""
    files = []
    for entry in backend.list_entries():
        game = entry["name"]
        if entry["is_dir"]:
            if (folder and game != folder) or game != _safe_game_folder(game):
                continue
            sub = f"{game}/saves"
            for item in backend.list_files(sub):
                if valid_filename(item["name"]):
                    files.append({**item, "path": f"{sub}/{item['name']}"})
        elif valid_filename(game) and not folder:
            files.append({**entry, "path": game})
    return files


def delete_remote(backend, filename, project_id="", *, etag=None):
    files = list_snapshots(backend, project_id)
    matches = [f for f in files if filename in (f["path"], f["filename"])]
    if len(matches) != 1:
        raise ValueError("云端快照不存在或有同名文件，请刷新列表并指定完整快照路径")
    sub, _, name = matches[0]["path"].rpartition("/")
    if etag is None or etag == "":
        backend.delete(name, sub)
    else:
        # 保留用户确认时的版本，列表复查与 DELETE 之间仍可能发生变化。
        if not isinstance(etag, str) or etag.strip() == "*" or etag != matches[0].get("etag"):
            raise ValueError(f"云端快照「{name}」已变更或版本无法确认，已停止删除。请刷新列表后重试")
        backend.delete(name, sub, etag=etag)
    return {"deleted": filename}


def delete_matching_snapshot(backend, path):
    """仅在用户选择同步删除且远端内容一致时删除。远端已删可重试。"""
    meta = read_meta(path)
    try:
        check_snapshot(path, meta, "", "")
    except InvalidSnapshot as exc:
        raise ValueError(f"本地快照「{path.name}」损坏，已停止删除。请检查备份库。") from exc
    backend.ensure_dir()
    folder = _safe_game_folder(meta["project_id"])
    matches = [item for item in list_snapshots(backend)
               if item["filename"].casefold() == path.name.casefold()]
    if not matches:
        return
    if len(matches) != 1:
        conflict(path.name)
    sub, _, name = matches[0]["path"].rpartition("/")
    if sub and sub != f"{folder}/saves":
        conflict(path.name)
    remote = backend.download_bytes(name, sub)
    local = path.read_bytes()
    if not same_snapshot(local, remote):
        conflict(name)
    backend.delete(name, sub, etag=matches[0].get("etag"))


def cloud_bytes(data):
    """历史快照包含绝对路径。仅清理待上传副本，保持转换结果可重复。"""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        meta = json.loads(archive.read(META_ENTRY))
        if not isinstance(meta, dict) or not meta.get("source_dir"):
            return data
        meta["source_dir"] = ""
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as copy:
            for info in archive.infolist():
                raw = archive.read(info)
                if info.filename == META_ENTRY:
                    raw = json.dumps(meta, ensure_ascii=False, indent=2).encode()
                copy.writestr(info, raw)
        return buf.getvalue()


def same_snapshot(local, remote):
    """旧版直传的原件可能位于任一端，只接受原件与其脱敏副本。"""
    if local == remote:
        return True
    try:
        return cloud_bytes(local) == remote or cloud_bytes(remote) == local
    except ZIP_ERRORS:
        return False


def check_snapshot(path, meta, sub, project_id):
    if not meta or not all(isinstance(meta.get(k), str) and meta[k].strip() for k in ("id", "project_id")):
        raise InvalidSnapshot("存档快照缺少有效元数据，请检查备份")
    if project_id and meta["project_id"] != project_id:
        raise ValueError("存档快照与所选项目不匹配，已停止同步")
    if sub and sub != f"{_safe_game_folder(meta['project_id'])}/saves":
        raise ValueError("云端存档与所属目录不匹配，已停止同步")
    try:
        info = inspect_save_archive(path)
    except SaveRestoreError as exc:
        if isinstance(exc.__cause__, OSError):
            raise
        raise InvalidSnapshot(str(exc)) from exc
    except ZIP_ERRORS as exc:
        raise InvalidSnapshot("存档压缩包损坏或无法解压") from exc
    if (info["unsafe_skipped"] or info["total_files"] != meta.get("file_count", info["total_files"])
            or info["total_bytes"] != meta.get("raw_size", info["total_bytes"])):
        raise InvalidSnapshot("快照文件清单与元数据不匹配，请检查备份")


def conflict(name):
    raise ValueError(f"同名快照冲突：{name}，已保留本地和云端原件。请另存副本后移除冲突项再重试。")


def receive_snapshot(backend, vault, item, project_id, ids, existing=None):
    sub, _, name = item["path"].rpartition("/")
    data = backend.download_bytes(name, sub)
    if item["size"] and len(data) != item["size"]:
        raise ValueError(f"云端快照大小不一致：{name}，请重试")
    target = existing or vault / name
    if existing is not None or target.exists() or target.is_symlink():
        if target.is_symlink() or not target.is_file():
            conflict(name)
        local = target.read_bytes()
        if not same_snapshot(local, data):
            conflict(name)
        check_snapshot(target, read_meta(target), sub, project_id)
        return False

    with tempfile.TemporaryDirectory(dir=vault, prefix=".dav-") as stage:
        path = Path(stage) / name
        path.write_bytes(data)
        if hashlib.sha256(path.read_bytes()).digest() != hashlib.sha256(data).digest():
            raise ValueError(f"下载 SHA-256 校验失败：{name}，请重试")
        meta = read_meta(path)
        check_snapshot(path, meta, sub, project_id)
        if meta["id"] in ids:
            conflict(name)
        try:
            # 原子发布，其他同步已写入同名文件时保留其内容。
            if os.name == "nt":
                path.rename(target)
            else:
                os.link(path, target)
        except FileExistsError:
            conflict(name)
        ids.add(meta["id"])
    return True


def synchronize(vault, backend, direction, project_id):
    if direction not in ("both", "upload", "download"):
        raise ValueError("请选择双向同步、上传或下载")
    backend.ensure_dir()
    local = {}
    local_paths = {}
    ids = set()
    warnings = []
    for path in vault.iterdir():
        if not valid_filename(path.name):
            continue
        key = path.name.casefold()
        if key in local_paths:
            conflict(path.name)
        local_paths[key] = path
        if path.is_symlink() or not path.is_file():
            continue
        meta = read_meta(path)
        if meta and isinstance(meta.get("id"), str):
            ids.add(meta["id"])
        owner = meta and meta.get("project_id")
        if project_id and isinstance(owner, str) and owner.strip() and owner != project_id:
            continue
        try:
            check_snapshot(path, meta, "", project_id)
        except InvalidSnapshot:
            warnings.append(f"已跳过损坏的本地快照「{path.name}」，请检查备份库并重新备份。")
            continue
        local[path.name] = meta

    remote = list_snapshots(backend, project_id)
    by_name = {}
    for item in remote:
        name = item["name"]
        if name.casefold() in by_name:
            conflict(name)
        by_name[name.casefold()] = item

    uploaded, downloaded = [], []
    # 先核对同名快照。上传模式同样需要检测差异。
    for item in remote:
        name = item["name"]
        existing = local_paths.get(name.casefold())
        if existing is not None:
            if existing.name not in local:
                conflict(name)
            receive_snapshot(backend, vault, item, project_id, ids, existing)
    if direction != "download":
        for name, meta in local.items():
            if name.casefold() in by_name:
                continue
            path = vault / name
            sub = f"{_safe_game_folder(meta['project_id'])}/saves"
            backend.publish_snapshot(cloud_bytes(path.read_bytes()), name, sub)
            uploaded.append(f"{sub}/{name}")
    if direction != "upload":
        for item in remote:
            if item["name"].casefold() in local_paths:
                continue
            try:
                if receive_snapshot(backend, vault, item, project_id, ids):
                    downloaded.append(item["name"])
            except InvalidSnapshot:
                warnings.append(f"已跳过损坏的云端快照「{item['name']}」，请检查云端文件并从完好备份恢复。")
    result = {
        "uploaded": uploaded,
        "downloaded": downloaded,
        "local_total": len(local) + len(downloaded),
        "remote_total": len(remote) + len(uploaded),
    }
    if warnings:
        result["warnings"] = warnings
    return result
