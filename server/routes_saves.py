"""存档备份与云同步路由模块（从 server/app.py 解耦）。"""
import os
import urllib.parse

from core.library.cloud_snapshots import delete_remote, list_snapshots
from core.library.collections import build_save_timeline
from core.project import Project
from core.saves import (
    SaveRestoreError,
    create_backup,
    delete_backup,
    get_vault_dir,
    list_backups,
    make_cloud_backend,
    preview_restore_backup,
    restore_backup,
    sync_cloud,
)
from server.settings_store import is_masked


def handle_saves_get(handler, path, qs, *, load_settings_fn) -> bool:
    if path == "/api/saves":
        params = urllib.parse.parse_qs(qs)
        pid = (params.get("project_id") or [""])[0].strip()
        st = load_settings_fn()
        vdir = get_vault_dir(st.get("save_backup_dir"))
        handler._send_json(200, {"vault_dir": vdir, "backups": list_backups(vdir, project_id=pid)})
        return True
    if path == "/api/saves/timeline":
        params = urllib.parse.parse_qs(qs)
        pid = (params.get("project_id") or [""])[0].strip()
        st = load_settings_fn()
        vdir = get_vault_dir(st.get("save_backup_dir"))
        handler._send_json(200, {"vault_dir": vdir, **build_save_timeline(vdir, project_id=pid)})
        return True
    return False


def handle_saves_post(handler, path, body, *, load_settings_fn) -> bool:
    if path == "/api/saves/backup":
        pid = (body.get("project_id") or "").strip()
        if not pid:
            handler._send_json(400, {"error": "请先选择要备份的游戏"})
            return True
        st = load_settings_fn()
        meta = create_backup(
            Project(pid),
            st.get("save_backup_dir"),
            save_dir=body.get("save_dir", ""),
            note=body.get("note", ""),
            game_version=body.get("game_version", ""),
        )
        handler._send_json(200, {"backup": meta})
        return True

    if path == "/api/saves/restore-preview":
        snap_id = (body.get("snap_id") or "").strip()
        tpid = (body.get("target_project_id") or "").strip()
        if not snap_id or not tpid:
            handler._send_json(400, {"error": "缺少快照 ID 或目标游戏"})
            return True
        st = load_settings_fn()
        try:
            prev = preview_restore_backup(
                st.get("save_backup_dir"),
                snap_id,
                Project(tpid),
                target_dir=body.get("target_dir", ""),
                mode=(body.get("mode") or "merge").strip(),
            )
            handler._send_json(200, {"preview": prev})
        except (ValueError, SaveRestoreError) as e:
            handler._send_json(400, {"error": str(e)})
        return True

    if path == "/api/saves/restore":
        snap_id = (body.get("snap_id") or "").strip()
        tpid = (body.get("target_project_id") or "").strip()
        if not snap_id or not tpid:
            handler._send_json(400, {"error": "缺少快照 ID 或目标游戏"})
            return True
        st = load_settings_fn()
        try:
            res = restore_backup(
                st.get("save_backup_dir"),
                snap_id,
                Project(tpid),
                target_dir=body.get("target_dir", ""),
                safety_backup=bool(body.get("safety_backup", True)),
                mode=(body.get("mode") or "merge").strip(),
                confirm_replace=body.get("confirm_replace") is True,
                preview_token=body.get("preview_token", ""),
            )
            handler._send_json(200, {"result": res})
        except SaveRestoreError as e:
            handler._send_json(400, {
                "error": str(e),
                "safety_backup": e.safety_backup,
                "rolled_back": e.rolled_back,
            })
        except ValueError as e:
            handler._send_json(400, {"error": str(e)})
        return True

    if path == "/api/saves/delete":
        snap_id = (body.get("snap_id") or "").strip()
        st = load_settings_fn()
        try:
            cloud = st if body.get("sync_delete") is True else None
            result = delete_backup(st.get("save_backup_dir"), snap_id, cloud_settings=cloud)
            handler._send_json(200, {"result": result})
        except (ValueError, RuntimeError, OSError) as exc:
            handler._send_json(400, {"error": str(exc)})
        return True

    if path == "/api/saves/open-vault":
        st = load_settings_fn()
        vdir = get_vault_dir(st.get("save_backup_dir"))
        if os.path.isdir(vdir):
            os.startfile(vdir)
        handler._send_json(200, {"result": {"opened": vdir}})
        return True

    if path == "/api/saves/open-dir":
        from core.saves import detect_save_dirs
        pid = (body.get("project_id") or "").strip()
        target = (body.get("path") or "").strip().strip('"')
        if not target and pid:
            det = detect_save_dirs(Project(pid))
            target = det.get("primary") or ""
        if not target:
            handler._send_json(400, {"error": "未找到可打开的存档目录"})
            return True
        norm = os.path.abspath(target)
        open_target = norm if os.path.isdir(norm) else os.path.dirname(norm)
        if not os.path.isdir(open_target):
            handler._send_json(400, {"error": f"存档目录尚未生成：{norm}"})
            return True
        os.startfile(open_target)
        handler._send_json(200, {"result": {"opened": open_target, "exact": open_target == norm}})
        return True

    if path == "/api/saves/cloud/test":
        st = load_settings_fn()
        cfg = {**st, **{k: v for k, v in body.items() if v is not None and not (k == "webdav_pass" and is_masked(v))}}
        try:
            handler._send_json(200, make_cloud_backend(cfg).test())
        except (ValueError, RuntimeError) as e:
            handler._send_json(400, {"ok": False, "error": str(e)})
        return True

    if path == "/api/saves/cloud/sync":
        st = load_settings_fn()
        cfg = {**st, **{k: v for k, v in body.items() if v is not None and not (k == "webdav_pass" and is_masked(v))}}
        try:
            res = sync_cloud(
                cfg.get("save_backup_dir"),
                cfg,
                direction=body.get("direction") or "both",
                project_id=(body.get("project_id") or "").strip(),
            )
            handler._send_json(200, {"result": res})
        except (ValueError, RuntimeError) as e:
            handler._send_json(400, {"ok": False, "error": str(e)})
        return True

    if path == "/api/saves/cloud/list":
        st = load_settings_fn()
        cfg = {**st, **{k: v for k, v in body.items() if v is not None and not (k == "webdav_pass" and is_masked(v))}}
        try:
            files = list_snapshots(make_cloud_backend(cfg), (body.get("project_id") or "").strip())
            handler._send_json(200, {"files": files})
        except (ValueError, RuntimeError) as e:
            handler._send_json(400, {"ok": False, "error": str(e)})
        return True

    if path == "/api/saves/cloud/delete":
        st = load_settings_fn()
        fn = (body.get("filename") or "").strip()
        if not fn:
            handler._send_json(400, {"error": "缺少云端文件名"})
            return True
        try:
            result = delete_remote(
                make_cloud_backend(st), fn, (body.get("project_id") or "").strip(), etag=body.get("etag")
            )
            handler._send_json(200, {"result": result})
        except (ValueError, RuntimeError) as e:
            handler._send_json(400, {"ok": False, "error": str(e)})
        return True
    return False
