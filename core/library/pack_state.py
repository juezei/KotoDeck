"""译文包登记表与首次激活前的词库快照，统一受项目导入锁和跨介质日志保护。"""
from contextlib import contextmanager
import os
from pathlib import Path
import time

from core.common import load_json, save_json
from core.library.recovery import digest
from core.library.storage_migration import CrossMediaJournal, check_json_schema_version

PACKS_DIR_NAME = "translation_packs"
REGISTRY_FILENAME = "registry.json"
REGISTRY_SCHEMA_VERSION = 1


def _packs_dir(proj) -> str:
    return os.path.join(proj.dir, PACKS_DIR_NAME)


def _registry_path(proj) -> str:
    return os.path.join(_packs_dir(proj), REGISTRY_FILENAME)


def _pack_data_path(proj, pack_id: str) -> str:
    safe_id = os.path.basename((pack_id or "").strip())
    if safe_id != pack_id or not safe_id.startswith("pack_") or ":" in safe_id:
        raise ValueError(f"无效的译文包 ID：{pack_id}")
    return os.path.join(_packs_dir(proj), f"{safe_id}.json")


def _load_registry(proj) -> dict:
    p = _registry_path(proj)
    raw = load_json(p, {"packs": []})
    if not isinstance(raw, dict) or not isinstance(raw.get("packs"), list):
        raise ValueError("译文包登记表损坏，请先恢复登记表")
    check_json_schema_version(raw, REGISTRY_FILENAME, REGISTRY_SCHEMA_VERSION)
    active = str(raw.get("active_pack_id") or "").strip()
    meta = proj.meta
    if active != (meta.get("active_pack_id") or ""):
        raise ValueError("项目与译文包登记表的启用状态不一致，请先检查备份")
    if (raw.get("baseline") or active) and raw.get("baseline") != meta.get("pack_baseline"):
        raise ValueError("激活前词库快照记录不一致，请先检查备份")
    if any(not isinstance(row, dict) or not row.get("id") for row in raw["packs"]):
        raise ValueError("译文包登记表条目损坏")
    raw["active_pack_id"] = active
    return raw


def _save_registry(proj, reg: dict) -> None:
    save_json(_registry_path(proj), {
        **reg, "schema_version": REGISTRY_SCHEMA_VERSION, "updated_at": int(time.time()),
    })


def baseline_path(proj, reg):
    if "baseline" not in reg:
        return None  # 旧项目没有可靠的激活前快照，停用时保留现有词库。
    info = reg["baseline"]
    name = info.get("file") if isinstance(info, dict) else None
    if not isinstance(name, str) or not name.startswith("cache.db.bak.v0_") or Path(name).name != name:
        raise ValueError("激活前词库快照记录损坏")
    path = Path(proj.dir, name)
    if path.resolve().parent != Path(proj.dir) or not path.is_file() or digest(path) != info.get("sha256"):
        raise ValueError("激活前词库快照缺失或损坏，请恢复备份后重试")
    return path


@contextmanager
def pack_transaction(proj, operation, *, change_active=False, pack_path=None, preserve_cache_backup=False):
    targets = [_registry_path(proj)]
    if change_active:
        # 先完成老项目 JSON 迁移，确保即使空词库也有可验证的 SQLite 快照。
        proj.count_cache()
        targets.extend([proj.cache_db_path, proj.meta_path])
    if pack_path:
        targets.append(pack_path)
    journal = CrossMediaJournal(proj.dir, operation).begin(targets)
    try:
        yield journal
        journal.commit()
    except Exception:
        journal.rollback()
        for backup in journal.backups.values():
            if backup and os.path.isfile(backup):
                os.remove(backup)
        raise
    for target, backup in journal.backups.items():
        if backup and not (preserve_cache_backup and target == proj.cache_db_path) and os.path.isfile(backup):
            os.remove(backup)


def enable_pack(proj, reg, journal, target, data=None):
    previous = reg["active_pack_id"]
    if not previous or baseline_path(proj, reg) is None:
        # 首次启用，或旧版活动包首次切换。复用日志的 WAL 一致性备份，跨切换保留。
        reg["baseline"] = {
            "file": Path(journal.backups[proj.cache_db_path]).name,
            "sha256": journal.hashes[proj.cache_db_path],
        }
    pid = target["id"]
    if data is None:  # 直接保存工作区为活动包，不重写译文来源和时间戳。
        applied = {"applied_entries": target["entries_count"], "preserved_manual": len(proj.get_locked_keys())}
    else:
        entries = data.get("entries") if isinstance(data, dict) else None
        if (not isinstance(entries, dict) or not entries or data.get("id") != pid
                or len(entries) != target["entries_count"]
                or any(not key or not isinstance(val, str) or not val.strip() for key, val in entries.items())
                or not isinstance(data.get("context_entries", []), list)):
            raise ValueError("译文包内容缺失或损坏，请重新登记")
        applied = proj.cache_store.apply_pack_entries(
            entries, source=f"pack:{pid}", context_entries=data.get("context_entries"),
        )
    reg["active_pack_id"] = pid
    target["updated_at"] = int(time.time())
    proj.save_meta(active_pack_id=pid, active_pack_name=target["name"],
                   pack_baseline=reg["baseline"], display_verified=False)
    return {
        "ok": True, "pack_id": pid, "pack_name": target["name"],
        "previous_pack_id": previous, "cache_size": proj.count_cache(), **applied,
    }


def disable_pack(proj, reg):
    previous = reg["active_pack_id"]
    if not previous:
        raise ValueError("当前没有已启用的译文包")
    snapshot = baseline_path(proj, reg)
    if snapshot is None:
        preserved = len(proj.get_locked_keys())
    else:
        preserved = proj.cache_store.restore_pack_baseline(snapshot)
    reg.pop("baseline", None)
    reg["active_pack_id"] = ""
    proj.save_meta(active_pack_id="", active_pack_name="", pack_baseline=None, display_verified=False)
    return {
        "ok": True, "previous_pack_id": previous, "preserved_manual": preserved,
        "cache_size": proj.count_cache(), "baseline_restored": snapshot is not None,
    }
