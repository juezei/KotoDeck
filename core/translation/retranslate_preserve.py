"""B0 保留旧人名重译全文编排：旧方案快照备份、独立新版重译与切回旧包还原。"""
import json
import os
import time
import uuid
import zipfile

from core.library.packaging import export_ntpack, import_ntpack
from core.translation.name_locks import load_name_locks
from core.translation.translator import translate_project

RETRANSLATE_SNAPSHOT_DIR = "retranslate_snapshots"


def _create_pre_retranslate_snapshot(proj, label: str = "") -> tuple[str, str]:
    """在重译全文前将当前词库、来源、锁定、上下文、人设与术语保存为完整可切回快照。"""
    snap_dir = os.path.join(proj.dir, RETRANSLATE_SNAPSHOT_DIR)
    os.makedirs(snap_dir, exist_ok=True)
    snap_id = f"retrans_{int(time.time())}_{uuid.uuid4().hex[:8]}"
    snap_path = os.path.join(snap_dir, f"{snap_id}.ntpack")
    export_ntpack(
        proj,
        out_path=snap_path,
        pack_id=snap_id,
        pack_label=label or "保留旧人名重译前原方案",
        source_tag="before_preserve_names_retranslate",
    )
    return snap_id, snap_path


def list_retranslate_snapshots(proj) -> list[dict]:
    """列出该项目重译前保存的旧方案快照（按时间倒序），支持切回旧包还原旧正文。"""
    snap_dir = os.path.join(proj.dir, RETRANSLATE_SNAPSHOT_DIR)
    if not os.path.isdir(snap_dir):
        return []
    out = []
    for fn in sorted(os.listdir(snap_dir), reverse=True):
        if not fn.endswith(".ntpack"):
            continue
        full = os.path.join(snap_dir, fn)
        if not os.path.isfile(full):
            continue
        manifest = {}
        try:
            with zipfile.ZipFile(full, "r") as zf:
                if "manifest.json" in zf.namelist():
                    manifest = json.loads(zf.read("manifest.json").decode("utf-8"))
        except Exception:
            continue
        sid = manifest.get("pack_id") or fn[:-7]
        out.append({
            "snapshot_id": sid,
            "path": full,
            "label": manifest.get("pack_label") or sid,
            "exported_at": int(manifest.get("exported_at") or 0),
            "entries_count": int(manifest.get("entries_count") or 0),
            "summary": manifest.get("summary") or {},
        })
    out.sort(key=lambda x: x["exported_at"], reverse=True)
    return out


def rollback_retranslate_snapshot(proj, *, snapshot_id: str = "", snapshot_path: str = "") -> dict:
    """切回重译前的旧方案快照，完整还原旧正文与词库状态（同时保留已确认的 name_locks.json）。"""
    proj_root = os.path.realpath(proj.dir)
    target = ""
    if snapshot_path:
        cand = os.path.realpath(snapshot_path)
        if os.path.commonpath([proj_root, cand]) != proj_root or not os.path.isfile(cand):
            raise ValueError("无效的快照路径（必须位于当前项目目录内）")
        target = cand
    elif snapshot_id:
        for item in list_retranslate_snapshots(proj):
            if item["snapshot_id"] == snapshot_id:
                target = item["path"]
                break
        if not target:
            raise ValueError(f"未找到指定旧方案快照：{snapshot_id}")
    else:
        snaps = list_retranslate_snapshots(proj)
        if not snaps:
            raise ValueError("当前项目没有可切回的重译前旧方案快照")
        target = snaps[0]["path"]
        snapshot_id = snaps[0]["snapshot_id"]

    res = import_ntpack(proj, target, mode="restore", confirm_restore=True)
    return {
        "ok": True,
        "snapshot_id": snapshot_id or os.path.basename(target)[:-7],
        "snapshot_path": target,
        **res,
    }


def run_preserve_names_retranslate(
    proj,
    cfg: dict,
    *,
    old_dict_path: str = "",
    keep_old_style: bool = False,
    incremental: bool = False,
    scope_scenes: list[str] | None = None,
    scope_sources: list[str] | None = None,
    reset_progress: bool = False,
    progress_cb=None,
    stop_event=None,
) -> dict:
    """执行“保留旧人名，重译全文”：
    1. 重译前自动保存旧方案快照（保留原 JSON 与原方案，随时可切回）；
    2. 默认不把旧正文作为风格范例（keep_old_style=False），不因旧缓存命中而跳过；
    3. 保留人工锁定整句，强制注入并校验已确认人名；
    4. 支持增量范围模式（只处理选定范围，已精翻句子不重写）。
    """
    locks = [r for r in load_name_locks(proj) if r.get("locked", True)]
    snap_label = f"重译前旧方案 · {os.path.basename(old_dict_path)}" if old_dict_path else "保留旧人名重译前原方案"
    snap_id, snap_path = _create_pre_retranslate_snapshot(proj, label=snap_label)

    run_cfg = dict(cfg or {})
    run_cfg["preserve_names_retranslate"] = True
    run_cfg["keep_old_style"] = bool(keep_old_style)
    run_cfg["incremental"] = bool(incremental)
    run_cfg["reset_polish"] = bool(reset_progress or (not incremental))
    if scope_scenes:
        run_cfg["scope_scenes"] = list(scope_scenes)
    if scope_sources:
        run_cfg["scope_sources"] = list(scope_sources)

    result = translate_project(proj, run_cfg, progress_cb=progress_cb, stop_event=stop_event)
    result["preserve_names_retranslate"] = True
    result["keep_old_style"] = bool(keep_old_style)
    result["locked_names_count"] = len(locks)
    result["previous_snapshot_id"] = snap_id
    result["previous_snapshot_path"] = snap_path
    if old_dict_path:
        result["old_dict_path"] = os.path.abspath(old_dict_path)
    return result
