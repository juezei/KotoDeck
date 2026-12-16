"""日志轮转、自动脱敏诊断包导出、空间统计、备份清理影响预览与恢复演练（F15）。"""
from __future__ import annotations

import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import platform
import re
import shutil
import sqlite3
import tempfile
import time
from typing import Any
import zipfile

import core.common as _common
from core.common import load_json
from core.library.project import Project
from core.library.saves import create_backup, get_vault_dir, list_backups, restore_backup

DEFAULT_LOG_MAX_BYTES = 2 * 1024 * 1024  # 2 MiB per log file
DEFAULT_LOG_BACKUP_COUNT = 5

_SECRET_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
    re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9._-]{10,}"),
    re.compile(r'(?i)("?(?:api_key|apiKey|webdav_pass|token|runtime_token|password|secret)"?\s*[:=]\s*"?)[^"\s,;]{4,}'),
]

_WIN_USER_RE = re.compile(r"(?i)([A-Za-z]:\\Users\\)([^\\/:*?\"<>|\r\n]+)")
_POSIX_USER_RE = re.compile(r"(/(?:Users|home)/)([^/\s]+)")


def get_logs_dir(projects_dir: str | None = None) -> str:
    base = projects_dir or _common.PROJECTS_DIR
    d = os.path.join(base, "_logs")
    os.makedirs(d, exist_ok=True)
    return os.path.abspath(d)


def configure_rotating_logging(
    projects_dir: str | None = None,
    *,
    max_bytes: int = DEFAULT_LOG_MAX_BYTES,
    backup_count: int = DEFAULT_LOG_BACKUP_COUNT,
) -> str:
    """为 kotodeck 根日志器配置幂等按大小轮转的文件处理器（UTF-8）。"""
    logs_dir = get_logs_dir(projects_dir)
    log_path = os.path.abspath(os.path.join(logs_dir, "kotodeck.log"))
    logger = logging.getLogger("kotodeck")
    logger.setLevel(logging.INFO)

    for h in list(logger.handlers):
        if isinstance(h, RotatingFileHandler) and os.path.abspath(getattr(h, "baseFilename", "")) == log_path:
            return log_path
        if isinstance(h, RotatingFileHandler):
            logger.removeHandler(h)
            try:
                h.close()
            except Exception:
                pass

    handler = RotatingFileHandler(
        log_path,
        maxBytes=max(1024, int(max_bytes)),
        backupCount=max(1, int(backup_count)),
        encoding="utf-8",
    )
    handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s"))
    logger.addHandler(handler)
    return log_path


def redact_sensitive_text(text: str, extra_secrets: list[str] | None = None) -> str:
    """脱敏密钥、Bearer Token、密码字段及本机用户目录用户名。"""
    if not isinstance(text, str) or not text:
        return ""
    out = text
    for sec in extra_secrets or []:
        s = str(sec or "").strip()
        if len(s) >= 4:
            out = out.replace(s, "[REDACTED_SECRET]")

    out = _SECRET_PATTERNS[0].sub("[REDACTED_KEY]", out)
    out = _SECRET_PATTERNS[1].sub("[REDACTED_KEY]", out)
    out = _SECRET_PATTERNS[2].sub(r"\1[REDACTED_TOKEN]", out)
    out = _SECRET_PATTERNS[3].sub(r"\1[REDACTED]", out)
    out = _WIN_USER_RE.sub(r"\1<USER>", out)
    out = _POSIX_USER_RE.sub(r"\1<USER>", out)
    return out


def _collect_known_secrets(settings: dict[str, Any]) -> list[str]:
    secrets_list: list[str] = []
    for k in ("api_key", "webdav_pass"):
        v = str(settings.get(k) or "").strip()
        if v and "****" not in v:
            secrets_list.append(v)
    for prof in settings.get("llm_profiles") or []:
        if isinstance(prof, dict):
            v = str(prof.get("api_key") or "").strip()
            if v and "****" not in v:
                secrets_list.append(v)
    return secrets_list


def _dir_size_and_count(path: str) -> tuple[int, int]:
    if not path or not os.path.exists(path):
        return 0, 0
    if os.path.isfile(path):
        try:
            return os.path.getsize(path), 1
        except OSError:
            return 0, 0
    total_bytes = 0
    file_count = 0
    for root, _, files in os.walk(path):
        for fn in files:
            fp = os.path.join(root, fn)
            try:
                total_bytes += os.path.getsize(fp)
                file_count += 1
            except OSError:
                pass
    return total_bytes, file_count


def compute_storage_stats(
    projects_dir: str | None = None,
    vault_dir: str | None = None,
) -> dict[str, Any]:
    """统计项目库、词库 SQLite、存档备份库、名称库与日志文件占用空间。"""
    pdir = os.path.abspath(projects_dir or _common.PROJECTS_DIR)
    vdir = get_vault_dir(vault_dir or "")
    ldir = get_logs_dir(pdir)
    cat_dir = os.path.join(pdir, "_catalog")

    projects_breakdown: list[dict[str, Any]] = []
    projects_total_bytes = 0
    projects_total_files = 0

    if os.path.isdir(pdir):
        for name in sorted(os.listdir(pdir)):
            if name.startswith("_"):
                continue
            full = os.path.join(pdir, name)
            if not os.path.isdir(full):
                continue
            b, cnt = _dir_size_and_count(full)
            db_b, _ = _dir_size_and_count(os.path.join(full, "cache.db"))
            projects_total_bytes += b
            projects_total_files += cnt
            projects_breakdown.append({
                "project_id": name,
                "bytes": b,
                "cache_db_bytes": db_b,
                "files": cnt,
            })

    projects_breakdown.sort(key=lambda x: x["bytes"], reverse=True)
    vault_bytes, vault_files = _dir_size_and_count(vdir)
    logs_bytes, logs_files = _dir_size_and_count(ldir)
    catalog_bytes, catalog_files = _dir_size_and_count(cat_dir)

    total_bytes = projects_total_bytes + vault_bytes + logs_bytes + catalog_bytes
    return {
        "total_bytes": total_bytes,
        "total_mb": round(total_bytes / (1024 * 1024), 2),
        "sections": {
            "projects": {"bytes": projects_total_bytes, "files": projects_total_files},
            "saves_vault": {"bytes": vault_bytes, "files": vault_files},
            "logs": {"bytes": logs_bytes, "files": logs_files},
            "catalog": {"bytes": catalog_bytes, "files": catalog_files},
        },
        "projects": projects_breakdown,
    }


def _mask_secret_value(val: Any) -> str:
    s = str(val or "").strip()
    if not s:
        return ""
    if len(s) <= 8:
        return "****"
    return f"{s[:3]}****{s[-4:]}"


def _sanitize_settings_dict(raw_st: dict[str, Any], known_secrets: list[str]) -> dict[str, Any]:
    safe = dict(raw_st or {})
    for k in ("api_key", "webdav_pass"):
        if k in safe:
            safe[k] = _mask_secret_value(safe.get(k, ""))
    profs = []
    for p in safe.get("llm_profiles") or []:
        if isinstance(p, dict):
            cp = dict(p)
            if "api_key" in cp:
                cp["api_key"] = _mask_secret_value(cp.get("api_key", ""))
            profs.append(cp)
    safe["llm_profiles"] = profs
    return safe


def export_sanitized_diagnostic_bundle(
    out_zip_path: str | None = None,
    *,
    projects_dir: str | None = None,
    vault_dir: str | None = None,
    settings_data: dict[str, Any] | None = None,
    max_log_bytes_per_file: int = 256 * 1024,
) -> dict[str, Any]:
    """导出脱敏诊断报告 ZIP：默认排除 API Key、个人用户名路径与游戏原文/译文正文。"""
    pdir = os.path.abspath(projects_dir or _common.PROJECTS_DIR)
    ldir = get_logs_dir(pdir)
    if settings_data is not None:
        raw_st = dict(settings_data)
    else:
        _common.load_dotenv()
        raw_st = load_json(os.path.join(pdir, "_settings.json"), {})
    known_secrets = _collect_known_secrets(raw_st)
    safe_st = _sanitize_settings_dict(raw_st, known_secrets)
    for path_key in ("save_backup_dir", "last_project_id"):
        if isinstance(safe_st.get(path_key), str):
            safe_st[path_key] = redact_sensitive_text(safe_st[path_key], known_secrets)

    # 仅汇总每个项目的结构化计数与元数据（绝不包含 dialogue_contexts / cache.db 游戏正文）
    project_summaries: list[dict[str, Any]] = []
    if os.path.isdir(pdir):
        for pid in sorted(os.listdir(pdir)):
            if pid.startswith("_"):
                continue
            full = os.path.join(pdir, pid)
            meta_p = os.path.join(full, "meta.json")
            if not os.path.isfile(meta_p):
                continue
            try:
                proj = Project(pid)
                m = proj.meta
                project_summaries.append({
                    "id": pid,
                    "engine": m.get("engine", "unknown"),
                    "schema_version": m.get("schema_version", 0),
                    "hook_installed": bool(m.get("hook_installed", False)),
                    "version_count": len(proj.get_installations()),
                    "cache_entries": proj.count_cache(),
                    "context_entries": proj.cache_store.context_count(),
                    "play_seconds": int(m.get("play_seconds") or 0),
                })
            except Exception as exc:
                project_summaries.append({
                    "id": pid,
                    "error": redact_sensitive_text(str(exc), known_secrets),
                })

    storage = compute_storage_stats(pdir, vault_dir=vault_dir)
    # 脱敏 storage 统计（不含本机路径）
    diag_report = {
        "generated_at": int(time.time()),
        "app_version": _common.APP_VERSION,
        "environment": {
            "platform": platform.platform(),
            "python_version": platform.python_version(),
            "sqlite_version": sqlite3.sqlite_version,
        },
        "settings": safe_st,
        "storage": storage,
        "projects": project_summaries,
        "exclusions": [
            "api_keys_and_passwords",
            "local_user_directory_names",
            "game_dialogue_and_translation_texts",
        ],
    }

    target_zip = out_zip_path or os.path.join(ldir, f"kotodeck_diag_{int(time.time())}.zip")
    os.makedirs(os.path.dirname(os.path.abspath(target_zip)), exist_ok=True)

    included_logs: list[str] = []
    with zipfile.ZipFile(target_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "diagnostic_report.json",
            redact_sensitive_text(json.dumps(diag_report, ensure_ascii=False, indent=2), known_secrets).encode("utf-8"),
        )
        if os.path.isdir(ldir):
            for fn in sorted(os.listdir(ldir)):
                if not fn.startswith("kotodeck.log"):
                    continue
                fp = os.path.join(ldir, fn)
                if not os.path.isfile(fp):
                    continue
                with open(fp, "rb") as f:
                    raw_bytes = f.read()[-max_log_bytes_per_file:]
                sanitized_log = redact_sensitive_text(raw_bytes.decode("utf-8", errors="replace"), known_secrets)
                zf.writestr(f"logs/{fn}", sanitized_log.encode("utf-8"))
                included_logs.append(fn)

    return {
        "zip_path": os.path.abspath(target_zip),
        "zip_size": os.path.getsize(target_zip),
        "projects_count": len(project_summaries),
        "included_logs": included_logs,
    }


def preview_backup_retention_cleanup(
    vault_dir: str | None = None,
    *,
    keep_per_project: int = 5,
    max_age_days: int = 0,
    now_ts: int | None = None,
) -> dict[str, Any]:
    """预览按保留策略清理存档快照的影响范围（只读演练，不删除任何文件）。"""
    keep_n = max(1, int(keep_per_project))
    age_days = max(0, int(max_age_days))
    now = int(now_ts if now_ts is not None else time.time())
    cutoff_ts = now - age_days * 86400 if age_days > 0 else 0

    vdir = get_vault_dir(vault_dir or "")
    all_snaps = list_backups(vdir)

    by_proj: dict[str, list[dict[str, Any]]] = {}
    for snap in all_snaps:
        pid = str(snap.get("project_id") or "_unknown")
        by_proj.setdefault(pid, []).append(snap)

    to_delete: list[dict[str, Any]] = []
    to_keep: list[dict[str, Any]] = []

    for pid, snaps in sorted(by_proj.items()):
        # list_backups 已按 created_at 降序排列
        for idx, snap in enumerate(snaps):
            created = int(snap.get("created_at") or 0)
            reasons: list[str] = []
            if idx >= keep_n:
                reasons.append(f"exceeds_keep_per_project({keep_n})")
            if cutoff_ts > 0 and created > 0 and created < cutoff_ts:
                reasons.append(f"older_than_{age_days}_days")

            entry = {
                "id": snap.get("id", ""),
                "project_id": pid,
                "game_name": snap.get("game_name", ""),
                "created_at": created,
                "zip_size": int(snap.get("zip_size") or 0),
                "note": snap.get("note", ""),
                "reasons": reasons,
            }
            if reasons:
                to_delete.append(entry)
            else:
                to_keep.append(entry)

    reclaim_bytes = sum(x["zip_size"] for x in to_delete)
    return {
        "dry_run": True,
        "keep_per_project": keep_n,
        "max_age_days": age_days,
        "total_snapshots": len(all_snaps),
        "keep_count": len(to_keep),
        "delete_count": len(to_delete),
        "reclaim_bytes": reclaim_bytes,
        "reclaim_mb": round(reclaim_bytes / (1024 * 1024), 2),
        "to_delete": to_delete,
        "to_keep": to_keep,
    }


def run_recovery_drill(
    projects_dir: str | None = None,
    vault_dir: str | None = None,
) -> dict[str, Any]:
    """在完全隔离的临时沙盒中执行“项目词库快照 + 存档备份 -> 模拟损坏 -> 恢复验证”演练。"""
    with tempfile.TemporaryDirectory(prefix="kotodeck_f15_drill_") as tmp:
        tmp_path = Path(tmp)
        sandbox_projects = tmp_path / "projects"
        sandbox_vault = tmp_path / "vault"
        sandbox_saves = tmp_path / "game_saves"
        sandbox_saves.mkdir(parents=True, exist_ok=True)

        save_slot = sandbox_saves / "save01.sav"
        original_save_bytes = b"KOTODECK_SAVE_SLOT_V1_INTACT"
        save_slot.write_bytes(original_save_bytes)

        orig_common = _common.PROJECTS_DIR
        _common.PROJECTS_DIR = str(sandbox_projects)
        import core.library.project as _project_mod
        orig_proj = _project_mod.PROJECTS_DIR
        _project_mod.PROJECTS_DIR = str(sandbox_projects)
        try:
            proj = Project("drill_recovery_game")
            proj.save_meta(name="Recovery Drill", engine="renpy", game_dir=str(tmp_path / "game"))
            proj.update_cache(
                {"Hello": "你好", "Player confirmed line": "玩家锁定译文"},
                source="manual",
                status="locked",
            )

            # 1. Create save snapshot & DB backup
            snap = create_backup(proj, str(sandbox_vault), save_dir=str(sandbox_saves), note="drill snapshot")
            db_bak = tmp_path / "cache.db.bak"
            shutil.copy2(proj.cache_db_path, db_bak)

            # 2. Simulate save corruption and cache deletion
            save_slot.write_bytes(b"CORRUPTED_SAVE_DATA")
            os.remove(proj.cache_db_path)

            # 3. Restore both from backup and verify exact content equality
            restore_res = restore_backup(
                str(sandbox_vault),
                snap["id"],
                proj,
                target_dir=str(sandbox_saves),
                safety_backup=False,
            )
            shutil.copy2(db_bak, proj.cache_db_path)
            proj.cache_store._initialized = False

            restored_save_ok = save_slot.read_bytes() == original_save_bytes
            restored_cache_ok = (
                proj.get_cached("Hello") == "你好"
                and proj.get_cached("Player confirmed line") == "玩家锁定译文"
            )
            if not (restored_save_ok and restored_cache_ok):
                raise RuntimeError("Recovery drill verification failed: restored data mismatch")

            return {
                "ok": True,
                "snapshot_id": snap["id"],
                "restored_save_files": restore_res["restored_files"],
                "restored_save_ok": restored_save_ok,
                "restored_cache_ok": restored_cache_ok,
            }
        finally:
            _common.PROJECTS_DIR = orig_common
            _project_mod.PROJECTS_DIR = orig_proj
