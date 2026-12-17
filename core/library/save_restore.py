"""C2 存档安全恢复引擎：压缩包与空间预检、临时目录解压验证、占用检测、合并/替换模式与中途失败自动回滚。"""
import os
import shutil
import tempfile
import zipfile

from .save_detection import _dir_stats, detect_save_dirs

VALID_RESTORE_MODES = ("merge", "replace")
MIN_FREE_BUFFER_BYTES = 4 * 1024 * 1024  # 4 MiB 安全余量


class SaveRestoreError(RuntimeError):
    """存档恢复失败异常（附带安全备份 ID 与回滚状态，便于追溯）。"""

    def __init__(self, message: str, *, safety_backup: str = "", rolled_back: bool = False):
        self.safety_backup = safety_backup
        self.rolled_back = rolled_back
        super().__init__(message)


def _normalize_mode(mode: str | None) -> str:
    m = (mode or "merge").strip().lower()
    if m not in VALID_RESTORE_MODES:
        raise ValueError(f"不支持的存档恢复模式：{mode}（仅支持 merge / replace）")
    return m


def _safe_rel_parts(entry_name: str) -> list[str] | None:
    if not entry_name.startswith("files/"):
        return None
    rel = entry_name[len("files/"):].replace("\\", "/")
    if not rel or rel.startswith("/"):
        return None
    parts = [p for p in rel.split("/") if p]
    if not parts or any(p in (".", "..") or ":" in p for p in parts):
        return None
    return parts


def inspect_save_archive(zip_path: str) -> dict:
    """完整校验存档 ZIP 的结构与 CRC，并列出所有安全可恢复的文件条目。"""
    if not zip_path or not os.path.isfile(zip_path):
        raise ValueError(f"存档压缩包不存在：{zip_path}")
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            bad = zf.testzip()
            if bad is not None:
                raise SaveRestoreError(f"存档压缩包已损坏（CRC 校验失败：{bad}）")
            valid_entries = []
            unsafe_skipped = 0
            total_bytes = 0
            for info in zf.infolist():
                if not info.filename.startswith("files/") or info.is_dir():
                    continue
                parts = _safe_rel_parts(info.filename)
                if not parts:
                    unsafe_skipped += 1
                    continue
                rel = "/".join(parts)
                valid_entries.append({
                    "zip_name": info.filename,
                    "rel": rel,
                    "parts": parts,
                    "file_size": int(info.file_size or 0),
                })
                total_bytes += int(info.file_size or 0)
    except zipfile.BadZipFile as e:
        raise SaveRestoreError(f"存档压缩包已损坏或格式无效：{e}") from e
    except SaveRestoreError:
        raise
    except OSError as e:
        raise SaveRestoreError(f"无法读取存档压缩包：{e}") from e

    if not valid_entries:
        raise SaveRestoreError("存档压缩包内没有可恢复的有效存档文件")
    return {
        "entries": valid_entries,
        "total_files": len(valid_entries),
        "total_bytes": total_bytes,
        "unsafe_skipped": unsafe_skipped,
    }


def _list_existing_rel_files(target_dir: str) -> dict[str, str]:
    """扫描目标目录现有文件，返回 {相对正斜杠路径: 绝对路径}。"""
    out: dict[str, str] = {}
    if not os.path.isdir(target_dir):
        return out
    root = os.path.realpath(target_dir)
    for cur, _, files in os.walk(root):
        for fn in files:
            full = os.path.join(cur, fn)
            rel = os.path.relpath(full, root).replace("\\", "/")
            out[rel] = full
    return out


def _nearest_existing_dir(path: str) -> str:
    cur = os.path.abspath(path)
    while cur and not os.path.exists(cur):
        parent = os.path.dirname(cur)
        if parent == cur:
            break
        cur = parent
    return cur or os.getcwd()


def _check_disk_space(
    target_dir: str,
    stage_parent: str,
    required_extract_bytes: int,
    existing_target_bytes: int,
    *,
    disk_usage_fn=None,
) -> None:
    usage_fn = disk_usage_fn or shutil.disk_usage
    stage_need = required_extract_bytes + MIN_FREE_BUFFER_BYTES
    target_need = required_extract_bytes + existing_target_bytes + MIN_FREE_BUFFER_BYTES

    stage_free = int(usage_fn(_nearest_existing_dir(stage_parent)).free)
    if stage_free < stage_need:
        raise SaveRestoreError(
            f"临时目录可用磁盘空间不足：需要 {stage_need} 字节，当前仅剩 {stage_free} 字节"
        )
    target_free = int(usage_fn(_nearest_existing_dir(target_dir)).free)
    if target_free < target_need:
        raise SaveRestoreError(
            f"目标磁盘可用空间不足：需要 {target_need} 字节，当前仅剩 {target_free} 字节"
        )


def _check_target_writable(paths: list[str]) -> None:
    """确认目标已存在文件未被其他进程独占占用且可写。"""
    for p in paths:
        if not os.path.isfile(p):
            continue
        try:
            with open(p, "r+b"):
                pass
        except OSError as e:
            raise SaveRestoreError(
                f"目标存档文件被占用或无写权限（请先关闭游戏再还原）：{os.path.basename(p)}（{e}）"
            ) from e


def _stage_and_verify_archive(zip_path: str, entries: list[dict], stage_dir: str) -> list[tuple[str, str]]:
    """在临时目录完整解压并校验每个文件的大小与可读性。"""
    staged: list[tuple[str, str]] = []
    with zipfile.ZipFile(zip_path, "r") as zf:
        for ent in entries:
            out_p = os.path.join(stage_dir, *ent["parts"])
            os.makedirs(os.path.dirname(out_p), exist_ok=True)
            with zf.open(ent["zip_name"], "r") as src_f, open(out_p, "wb") as dst_f:
                shutil.copyfileobj(src_f, dst_f)
            actual_sz = os.path.getsize(out_p)
            if actual_sz != ent["file_size"]:
                raise SaveRestoreError(
                    f"临时解压校验失败（文件大小不匹配）：{ent['rel']}（期望 {ent['file_size']}，实际 {actual_sz}）"
                )
            staged.append((ent["rel"], out_p))
    return staged


def preview_restore_plan(
    zip_path: str,
    target_proj,
    target_dir: str = "",
    *,
    mode: str = "merge",
) -> dict:
    """只读预览存档恢复影响：校验压缩包完整性，并列明新增、覆盖及完整替换时将删除的文件。"""
    norm_mode = _normalize_mode(mode)
    arc = inspect_save_archive(zip_path)
    dst = (target_dir or "").strip()
    if not dst:
        det = detect_save_dirs(target_proj)
        dst = det["primary"]
    if not dst:
        raise ValueError("未找到目标游戏存档目录，请先手动指定")

    existing = _list_existing_rel_files(dst)
    incoming_rels = [e["rel"] for e in arc["entries"]]
    incoming_set = set(incoming_rels)

    will_add = sorted(r for r in incoming_rels if r not in existing)
    will_overwrite = sorted(r for r in incoming_rels if r in existing)
    will_delete = sorted(r for r in existing if r not in incoming_set) if norm_mode == "replace" else []

    return {
        "mode": norm_mode,
        "target_dir": os.path.abspath(dst),
        "total_files": arc["total_files"],
        "total_bytes": arc["total_bytes"],
        "unsafe_skipped": arc["unsafe_skipped"],
        "existing_files": len(existing),
        "will_add": will_add,
        "will_overwrite": will_overwrite,
        "will_delete": will_delete,
        "requires_confirm": norm_mode == "replace" and len(will_delete) > 0,
    }


def _rollback_applied_ops(applied_ops: list[dict]) -> None:
    """逆序回滚已执行的创建/覆盖/删除操作，使目标目录恢复到恢复前状态。"""
    for op in reversed(applied_ops):
        kind = op["kind"]
        dst_path = op["dst"]
        bak_path = op.get("backup", "")
        try:
            if kind == "created":
                if os.path.isfile(dst_path):
                    os.remove(dst_path)
            elif kind in ("overwritten", "deleted") and bak_path and os.path.isfile(bak_path):
                os.makedirs(os.path.dirname(dst_path), exist_ok=True)
                shutil.copy2(bak_path, dst_path)
        except OSError:
            pass


def execute_safe_restore(
    vault_dir: str,
    zip_path: str,
    target_proj,
    *,
    target_dir: str = "",
    safety_backup: bool = True,
    mode: str = "merge",
    confirm_replace: bool = False,
    create_backup_fn=None,
    disk_usage_fn=None,
    step_hook=None,
) -> dict:
    """安全可回滚的存档恢复：
    1. 校验压缩包 CRC 与结构；
    2. 校验临时目录与目标磁盘可用空间；
    3. 若为 replace 且有待删除文件，要求显式 confirm_replace=True；
    4. 在临时目录完整解压并校验文件大小；
    5. 可选创建恢复前安全备份（记录可追溯 ID）；
    6. 预检目标文件占用与可写性；
    7. 原子替换目标文件并在中途失败时自动完整回滚至原状。
    """
    norm_mode = _normalize_mode(mode)
    arc = inspect_save_archive(zip_path)
    dst = (target_dir or "").strip()
    if not dst:
        det = detect_save_dirs(target_proj)
        dst = det["primary"]
    if not dst:
        raise ValueError("未找到目标游戏存档目录，请先手动指定")

    existing = _list_existing_rel_files(dst)
    incoming_set = {e["rel"] for e in arc["entries"]}
    will_delete = sorted(r for r in existing if r not in incoming_set) if norm_mode == "replace" else []
    if norm_mode == "replace" and will_delete and not confirm_replace:
        raise ValueError(
            f"完整替换模式将删除 {len(will_delete)} 个现有存档文件（如：{', '.join(will_delete[:5])}），请先确认后再执行"
        )

    existing_cnt, existing_bytes = _dir_stats(dst) if os.path.isdir(dst) else (0, 0)
    stage_root = tempfile.mkdtemp(prefix="kotodeck_save_restore_")
    stage_extract = os.path.join(stage_root, "extracted")
    stage_rollback = os.path.join(stage_root, "rollback")
    os.makedirs(stage_extract, exist_ok=True)
    os.makedirs(stage_rollback, exist_ok=True)

    safety_snap_id = ""
    applied_ops: list[dict] = []
    try:
        _check_disk_space(
            dst, stage_root, arc["total_bytes"], existing_bytes, disk_usage_fn=disk_usage_fn
        )
        staged_files = _stage_and_verify_archive(zip_path, arc["entries"], stage_extract)
        if step_hook:
            step_hook("staged", {"files": len(staged_files)})

        os.makedirs(dst, exist_ok=True)
        dst_real = os.path.realpath(dst)

        # 确认目标文件占用与写权限（在写入任何目标文件之前）
        to_touch = [existing[r] for r in incoming_set if r in existing] + [existing[r] for r in will_delete]
        _check_target_writable(to_touch)

        if safety_backup and existing_cnt > 0 and create_backup_fn is not None:
            snap = create_backup_fn(
                target_proj, vault_dir, save_dir=dst,
                note="恢复前自动安全备份", auto=True,
            )
            safety_snap_id = snap["id"]
            if step_hook:
                step_hook("safety_backup", {"safety_backup": safety_snap_id})

        restored = 0
        for rel, staged_path in staged_files:
            parts = rel.split("/")
            out_path = os.path.join(dst_real, *parts)
            out_real = os.path.realpath(out_path)
            if os.path.commonpath([dst_real, out_real]) != dst_real:
                continue
            os.makedirs(os.path.dirname(out_real), exist_ok=True)
            existed_before = os.path.isfile(out_real)
            bak_path = ""
            if existed_before:
                bak_path = os.path.join(stage_rollback, *parts)
                os.makedirs(os.path.dirname(bak_path), exist_ok=True)
                shutil.copy2(out_real, bak_path)

            tmp_out = out_real + ".kotodeck_tmp"
            shutil.copy2(staged_path, tmp_out)
            try:
                os.replace(tmp_out, out_real)
            except Exception:
                if os.path.exists(tmp_out):
                    try:
                        os.remove(tmp_out)
                    except OSError:
                        pass
                raise
            applied_ops.append({
                "kind": "overwritten" if existed_before else "created",
                "dst": out_real,
                "backup": bak_path,
            })
            restored += 1
            if step_hook:
                step_hook("file_written", {"rel": rel, "count": restored})

        deleted = 0
        for rel in will_delete:
            del_path = existing[rel]
            bak_path = os.path.join(stage_rollback, *rel.split("/"))
            os.makedirs(os.path.dirname(bak_path), exist_ok=True)
            shutil.copy2(del_path, bak_path)
            os.remove(del_path)
            applied_ops.append({"kind": "deleted", "dst": del_path, "backup": bak_path})
            deleted += 1
            if step_hook:
                step_hook("file_deleted", {"rel": rel, "count": deleted})

        return {
            "restored_files": restored,
            "deleted_files": deleted,
            "deleted_paths": will_delete,
            "mode": norm_mode,
            "target_dir": os.path.abspath(dst),
            "safety_backup": safety_snap_id,
            "verified_staging": True,
        }
    except Exception as exc:
        rolled_back = False
        if applied_ops:
            _rollback_applied_ops(applied_ops)
            rolled_back = True
        if isinstance(exc, SaveRestoreError):
            if safety_snap_id and not exc.safety_backup:
                exc.safety_backup = safety_snap_id
            exc.rolled_back = rolled_back or exc.rolled_back
            raise
        if isinstance(exc, ValueError) and not applied_ops:
            raise
        note = f"（已自动回滚原存档；安全备份：{safety_snap_id}）" if (rolled_back and safety_snap_id) else (
            "（已自动回滚原存档）" if rolled_back else ""
        )
        raise SaveRestoreError(
            f"存档恢复失败：{exc}{note}",
            safety_backup=safety_snap_id,
            rolled_back=rolled_back,
        ) from exc
    finally:
        shutil.rmtree(stage_root, ignore_errors=True)
