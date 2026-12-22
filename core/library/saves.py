"""游戏存档备份、跨版本迁移与云存档同步（本地备份库 + WebDAV，预留 S3/R2 抽象接口）。"""
import json
import os
import re
import time
import uuid
import zipfile

from core.storage_paths import get_saves_dir
from .save_detection import (
    _dir_stats as _dir_stats,
    _renpy_save_directory_name as _renpy_save_directory_name,
    _unity_app_info as _unity_app_info,
    detect_save_dirs as detect_save_dirs,
)
from .save_restore import (
    SaveRestoreError as SaveRestoreError,
    execute_safe_restore,
    inspect_save_archive as inspect_save_archive,
    preview_restore_plan,
)
from .cloud_storage import (
    CloudStorageBackend as CloudStorageBackend,
    WebDAVBackend as WebDAVBackend,
    _safe_game_folder,
    make_cloud_backend,
)
from .translation_bundle import (
    TRANSLATION_BUNDLE_NAME,
    _apply_translation_bundle,
    _pack_translation_bundle,
)

DEFAULT_VAULT_DIR = get_saves_dir()
META_ENTRY = "nexttrans_save_meta.json"


def get_vault_dir(custom_dir=""):
    p = (custom_dir or "").strip() or get_saves_dir()
    os.makedirs(p, exist_ok=True)
    return os.path.abspath(p)


def create_backup(proj, vault_dir, save_dir="", note="", game_version="", auto=False):
    """将指定存档目录打包为 ZIP 快照存入本地备份库。"""
    vault = get_vault_dir(vault_dir)
    src = (save_dir or "").strip()
    if not src:
        det = detect_save_dirs(proj)
        src = det["primary"]
    if not src or not os.path.isdir(src):
        raise ValueError(f"存档目录不存在：{src or '未检测到存档目录，请先手动指定'}")

    gdir_abs = os.path.abspath(proj.meta.get("game_dir", "") or "__none__").lower()
    is_game_root = os.path.abspath(src).lower() == gdir_abs
    eng = proj.meta.get("engine", "")
    is_tyrano_root = eng == "tyrano" and is_game_root
    is_rgss_root = eng == "rpgmaker_rgss" and is_game_root
    if is_tyrano_root or is_rgss_root:
        sav_files = [
            fn for fn in os.listdir(src)
            if os.path.isfile(os.path.join(src, fn)) and (
                (is_tyrano_root and fn.lower().endswith(".sav"))
                or (is_rgss_root and fn.lower().startswith("save") and fn.lower().endswith((".rvdata2", ".rvdata", ".rxdata")))
            )
        ]
        if not sav_files:
            raise ValueError(f"游戏根目录未找到存档文件：{src}")
        cnt = len(sav_files)
        raw_size = sum(os.path.getsize(os.path.join(src, fn)) for fn in sav_files)
    else:
        sav_files = None
        cnt, raw_size = _dir_stats(src)
        if cnt == 0:
            raise ValueError(f"存档目录为空，暂无可备份文件：{src}")

    now = int(time.time())
    ts_str = time.strftime("%Y%m%d_%H%M%S", time.localtime(now))
    safe_slug = re.sub(r"[^A-Za-z0-9_\u4e00-\u9fff-]+", "_", proj.meta.get("name", proj.id)).strip("_")[:24] or "game"
    snap_id = f"{ts_str}_{safe_slug}_{uuid.uuid4().hex[:6]}"
    zip_name = f"{snap_id}.zip"
    zip_path = os.path.join(vault, zip_name)

    meta = {
        "id": snap_id,
        "filename": zip_name,
        "project_id": proj.id,
        "game_name": proj.meta.get("name", proj.id),
        "engine": proj.meta.get("engine", "unknown"),
        "game_version": (game_version or "").strip(),
        "note": (note or "").strip(),
        "source_dir": os.path.abspath(src),
        "created_at": now,
        "file_count": cnt,
        "raw_size": raw_size,
        "auto": bool(auto),
    }

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(META_ENTRY, json.dumps(meta, ensure_ascii=False, indent=2))
        if sav_files is not None:
            for fn in sav_files:
                zf.write(os.path.join(src, fn), f"files/{fn}")
        else:
            for root, _, files in os.walk(src):
                for fn in files:
                    full = os.path.join(root, fn)
                    rel = os.path.relpath(full, src).replace("\\", "/")
                    zf.write(full, f"files/{rel}")

    meta["zip_size"] = os.path.getsize(zip_path)
    return meta


def _read_snap_meta(zip_path):
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            if META_ENTRY in zf.namelist():
                meta = json.loads(zf.read(META_ENTRY).decode("utf-8"))
                meta["filename"] = os.path.basename(zip_path)
                meta["zip_size"] = os.path.getsize(zip_path)
                return meta
    except Exception:
        pass
    return None


def list_backups(vault_dir, project_id=""):
    vault = get_vault_dir(vault_dir)
    items = []
    for fn in os.listdir(vault):
        if not fn.lower().endswith(".zip"):
            continue
        meta = _read_snap_meta(os.path.join(vault, fn))
        if not meta:
            continue
        if project_id and meta.get("project_id") != project_id:
            continue
        items.append(meta)
    items.sort(key=lambda x: int(x.get("created_at") or 0), reverse=True)
    return items


def _find_snap_zip(vault_dir, snap_id):
    vault = get_vault_dir(vault_dir)
    direct = os.path.join(vault, snap_id if snap_id.endswith(".zip") else f"{snap_id}.zip")
    if os.path.isfile(direct):
        return direct
    for fn in os.listdir(vault):
        if fn.lower().endswith(".zip"):
            fp = os.path.join(vault, fn)
            m = _read_snap_meta(fp)
            if m and m.get("id") == snap_id:
                return fp
    return ""


def preview_restore_backup(vault_dir, snap_id, target_proj, target_dir="", mode="merge"):
    """只读预览快照恢复影响：校验压缩包完整性，并列明新增、覆盖及完整替换时将删除的文件。"""
    zp = _find_snap_zip(vault_dir, snap_id)
    if not zp:
        raise ValueError(f"未找到存档快照：{snap_id}")
    return preview_restore_plan(zp, target_proj, target_dir=target_dir, mode=mode)


def restore_backup(
    vault_dir,
    snap_id,
    target_proj,
    target_dir="",
    safety_backup=True,
    *,
    mode="merge",
    confirm_replace=False,
    preview_token="",
    disk_usage_fn=None,
    step_hook=None,
):
    """安全可回滚恢复快照到目标游戏存档目录（默认合并语义，完整替换需显式确认）。"""
    zp = _find_snap_zip(vault_dir, snap_id)
    if not zp:
        raise ValueError(f"未找到存档快照：{snap_id}")
    return execute_safe_restore(
        vault_dir,
        zp,
        target_proj,
        target_dir=target_dir,
        safety_backup=safety_backup,
        mode=mode,
        confirm_replace=confirm_replace,
        preview_token=preview_token,
        create_backup_fn=create_backup,
        disk_usage_fn=disk_usage_fn,
        step_hook=step_hook,
    )


def delete_backup(vault_dir, snap_id):
    zp = _find_snap_zip(vault_dir, snap_id)
    if not zp:
        raise ValueError(f"未找到存档快照：{snap_id}")
    os.remove(zp)
    return {"deleted": snap_id}


def _game_folder_for_zip(zip_path):
    meta = _read_snap_meta(zip_path)
    if meta and meta.get("project_id"):
        return _safe_game_folder(meta["project_id"], meta.get("game_name", ""))
    return "default_game"


def sync_cloud(vault_dir, settings, direction="both", project_id=""):
    """同步本地存档库与云端（按 <游戏目录>/saves/<快照>.zip 分类存放，兼容旧版根目录快照）。"""
    vault = get_vault_dir(vault_dir)
    backend = make_cloud_backend(settings)
    backend.ensure_dir()

    local_map = {}  # filename -> game_folder
    for fn in os.listdir(vault):
        if not fn.lower().endswith(".zip"):
            continue
        fp = os.path.join(vault, fn)
        gdir = _game_folder_for_zip(fp)
        if project_id and gdir != _safe_game_folder(project_id):
            continue
        local_map[fn] = gdir

    # 扫描云端：<remote_dir>/<game>/saves/*.zip 以及兼容旧版 <remote_dir>/*.zip
    remote_map = {}  # filename -> subpath
    top_entries = backend.list_entries()
    target_folder = _safe_game_folder(project_id) if project_id else ""
    for ent in top_entries:
        if ent["is_dir"]:
            gdir = ent["name"]
            if target_folder and gdir != target_folder:
                continue
            sub = f"{gdir}/saves"
            for f in backend.list_files(sub):
                remote_map[f["filename"]] = sub
        elif not target_folder and ent["name"].lower().endswith(".zip"):
            remote_map.setdefault(ent["name"], "")

    uploaded, downloaded = [], []
    if direction in ("both", "upload"):
        for fn in sorted(set(local_map.keys()) - set(remote_map.keys())):
            sub = f"{local_map[fn]}/saves"
            backend.upload(os.path.join(vault, fn), fn, subpath=sub)
            uploaded.append(f"{sub}/{fn}")
    if direction in ("both", "download"):
        for fn in sorted(set(remote_map.keys()) - set(local_map.keys())):
            sub = remote_map[fn]
            backend.download(fn, os.path.join(vault, fn), subpath=sub)
            downloaded.append(fn)

    return {
        "uploaded": uploaded,
        "downloaded": downloaded,
        "local_total": len(set(local_map.keys()) | set(downloaded)),
        "remote_total": len(set(remote_map.keys()) | set(uploaded)),
    }


def sync_project_translation(proj, settings, direction="both"):
    """同步单个游戏的翻译资产到 WebDAV：<remote_dir>/<game_folder>/translation/translation_bundle.zip。"""
    backend = make_cloud_backend(settings)
    gfolder = _safe_game_folder(proj.id, proj.meta.get("name", ""))
    sub = f"{gfolder}/translation"
    backend.ensure_dir(sub)

    remote_files = {x["filename"] for x in backend.list_files(sub)}
    has_remote = TRANSLATION_BUNDLE_NAME in remote_files
    merged_stats = None
    uploaded = False
    downloaded = False

    if direction in ("both", "download"):
        if has_remote:
            raw = backend.download_bytes(TRANSLATION_BUNDLE_NAME, subpath=sub)
            merged_stats = _apply_translation_bundle(proj, raw, prefer="remote" if direction == "download" else "merge")
            downloaded = True
        elif direction == "download":
            raise ValueError(f"云端目录 {sub}/ 下暂无可下载的翻译备份")

    manifest = None
    if direction in ("both", "upload"):
        raw, manifest = _pack_translation_bundle(proj)
        backend.upload_bytes(raw, TRANSLATION_BUNDLE_NAME, subpath=sub)
        uploaded = True

    return {
        "ok": True,
        "remote_path": f"{backend.remote_dir}/{sub}/{TRANSLATION_BUNDLE_NAME}",
        "direction": direction,
        "uploaded": uploaded,
        "downloaded": downloaded,
        "merged": merged_stats,
        "manifest": manifest,
    }
