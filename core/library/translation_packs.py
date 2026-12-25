"""A3 多套译文包管理：记录作者、来源、适配版本、文件摘要与启用状态；无残留切换并保留个人修改。"""
import hashlib
import json
import os
import time
import uuid
import zipfile

from core.common import load_json, save_json, unique_source_texts, validate
from core.library.dict_preview import META_KEY_PREFIX, parse_dict_file
from core.library.project_cache import get_cache_lock
from core.library.recovery import importing
from core.library.storage_migration import CrossMediaJournal
from core.runtime.mount_sync import sync_mounted_hook

PACKS_DIR_NAME = "translation_packs"
REGISTRY_FILENAME = "registry.json"
REGISTRY_SCHEMA_VERSION = 1


def _packs_dir(proj) -> str:
    return os.path.join(proj.dir, PACKS_DIR_NAME)


def _registry_path(proj) -> str:
    return os.path.join(_packs_dir(proj), REGISTRY_FILENAME)


def _pack_data_path(proj, pack_id: str) -> str:
    safe_id = os.path.basename((pack_id or "").strip())
    if not safe_id or safe_id in (".", ".."):
        raise ValueError(f"无效的译文包 ID：{pack_id}")
    return os.path.join(_packs_dir(proj), f"{safe_id}.json")


def _load_registry(proj) -> dict:
    p = _registry_path(proj)
    if not os.path.isfile(p):
        return {"schema_version": REGISTRY_SCHEMA_VERSION, "active_pack_id": "", "packs": []}
    raw = load_json(p, {})
    if not isinstance(raw, dict):
        return {"schema_version": REGISTRY_SCHEMA_VERSION, "active_pack_id": "", "packs": []}
    packs = [x for x in (raw.get("packs") or []) if isinstance(x, dict) and x.get("id")]
    return {
        "schema_version": int(raw.get("schema_version") or REGISTRY_SCHEMA_VERSION),
        "active_pack_id": str(raw.get("active_pack_id") or "").strip(),
        "packs": packs,
    }


def _save_registry(proj, reg: dict) -> None:
    os.makedirs(_packs_dir(proj), exist_ok=True)
    save_json(_registry_path(proj), {
        "schema_version": REGISTRY_SCHEMA_VERSION,
        "active_pack_id": reg.get("active_pack_id", ""),
        "packs": reg.get("packs", []),
        "updated_at": int(time.time()),
    })


def _extract_entries_from_file(proj, src_path: str) -> dict:
    """从 MTool JSON/zlib 或 .ntpack 文件提取干净词条映射与文件摘要。"""
    sp = (src_path or "").strip()
    if not sp or not os.path.isfile(sp):
        raise ValueError(f"译文包文件不存在：{sp}")
    with open(sp, "rb") as f:
        raw_bytes = f.read()
    digest = hashlib.sha256(raw_bytes).hexdigest()
    engine = (proj.meta.get("engine") or "").strip().lower() or None
    source_lang = (proj.meta.get("source_lang") or "auto").strip() or "auto"

    if zipfile.is_zipfile(sp):
        with zipfile.ZipFile(sp, "r") as zf:
            names = set(zf.namelist())
            if "entries.json" not in names:
                raise ValueError("无效的 .ntpack 译文包（缺少 entries.json）")
            manifest = json.loads(zf.read("manifest.json").decode("utf-8")) if "manifest.json" in names else {}
            raw_entries = json.loads(zf.read("entries.json").decode("utf-8"))
            ctx_in = json.loads(zf.read("context_entries.json").decode("utf-8")) if "context_entries.json" in names else []
        entries: dict[str, str] = {}
        skipped_invalid = 0
        for it in raw_entries or []:
            if not isinstance(it, dict):
                continue
            s, d = it.get("src"), it.get("dst")
            if not isinstance(s, str) or not isinstance(d, str) or not s or not d.strip():
                continue
            if validate(s, d, engine=engine, source_lang=source_lang):
                skipped_invalid += 1
                continue
            entries[s] = d
        return {
            "kind": "ntpack",
            "file_name": os.path.basename(sp),
            "file_digest": digest,
            "entries": entries,
            "context_entries": [c for c in (ctx_in or []) if isinstance(c, dict)],
            "skipped_invalid": skipped_invalid,
            "default_name": str(manifest.get("pack_label") or os.path.splitext(os.path.basename(sp))[0]),
            "default_source": str(manifest.get("source_tag") or "ntpack"),
        }

    parsed = parse_dict_file(sp)
    entries = {}
    skipped_invalid = 0
    for k, v in parsed["raw_dict"].items():
        if not isinstance(k, str) or not isinstance(v, str) or k.startswith(META_KEY_PREFIX):
            continue
        if not v.strip():
            continue
        src_norm = k.replace("\r\n", "\n")
        dst_norm = v.replace("\r\n", "\n")
        if "\n" in src_norm and "\\n" in dst_norm:
            dst_norm = dst_norm.replace("\\n", "\n")
        if validate(src_norm, dst_norm, engine=engine, source_lang=source_lang):
            skipped_invalid += 1
            continue
        entries[src_norm] = dst_norm
    return {
        "kind": "dict_json",
        "file_name": os.path.basename(sp),
        "file_digest": parsed["file_fingerprint"],
        "entries": entries,
        "context_entries": [],
        "skipped_invalid": skipped_invalid,
        "default_name": os.path.splitext(os.path.basename(sp))[0],
        "default_source": "MTool JSON",
    }


def _count_extracted_match(proj, entries_map: dict) -> tuple[int, int]:
    """区分命中本作提取原文的词条数与额外/内置词条数（避免快照总数与已翻句数口径混淆）。"""
    total = len(entries_map or {})
    if total == 0:
        return 0, 0
    dc = load_json(proj.contexts_path, {"scenes": []}) if os.path.isfile(proj.contexts_path) else {"scenes": []}
    ui = load_json(proj.ui_path, {"items": []}) if os.path.isfile(proj.ui_path) else {"items": []}
    srcs = set(unique_source_texts(dc, ui))
    if not srcs:
        return 0, total
    matched = sum(1 for k in entries_map if k in srcs)
    return matched, max(0, total - matched)


def list_translation_packs(proj) -> dict:
    """返回当前游戏保存的全部译文包及其启用状态。"""
    with get_cache_lock(proj.id):
        reg = _load_registry(proj)
        active_id = reg["active_pack_id"]
        dc = load_json(proj.contexts_path, {"scenes": []}) if os.path.isfile(proj.contexts_path) else {"scenes": []}
        ui = load_json(proj.ui_path, {"items": []}) if os.path.isfile(proj.ui_path) else {"items": []}
        extracted_srcs = set(unique_source_texts(dc, ui))
        packs = []
        for p in reg["packs"]:
            row = dict(p)
            row["active"] = (row["id"] == active_id)
            if extracted_srcs and "matched_extracted_count" not in row:
                try:
                    dp = _pack_data_path(proj, row["id"])
                    if os.path.isfile(dp):
                        pdata = load_json(dp, {})
                        ents = pdata.get("entries") if isinstance(pdata, dict) else {}
                        if isinstance(ents, dict):
                            matched = sum(1 for k in ents if k in extracted_srcs)
                            row["matched_extracted_count"] = matched
                            row["extra_entries_count"] = max(0, len(ents) - matched)
                except Exception:
                    pass
            packs.append(row)
        packs.sort(key=lambda x: (not x["active"], -int(x.get("updated_at") or x.get("created_at") or 0)))
        return {"active_pack_id": active_id, "packs": packs}


def register_pack_from_file(
    proj,
    src_path: str,
    *,
    name: str = "",
    author: str = "",
    source: str = "",
    target_version: str = "",
    note: str = "",
    activate: bool = False,
    settings: dict | None = None,
) -> dict:
    """从本地 JSON/zlib 或 .ntpack 文件登记为项目的一套译文包，可选立即启用。"""
    extracted = _extract_entries_from_file(proj, src_path)
    if not extracted["entries"]:
        raise ValueError("文件中没有通过校验的有效译文条目，无法保存为译文包")

    now = int(time.time())
    pack_id = f"pack_{now}_{uuid.uuid4().hex[:6]}"
    pack_name = (name or "").strip() or extracted["default_name"]
    pack_source = (source or "").strip() or extracted["default_source"]
    matched_cnt, extra_cnt = _count_extracted_match(proj, extracted["entries"])
    record = {
        "id": pack_id,
        "name": pack_name,
        "author": (author or "").strip(),
        "source": pack_source,
        "target_version": (target_version or "").strip(),
        "file_digest": extracted["file_digest"],
        "file_name": extracted["file_name"],
        "kind": extracted["kind"],
        "entries_count": len(extracted["entries"]),
        "matched_extracted_count": matched_cnt,
        "extra_entries_count": extra_cnt,
        "skipped_invalid": extracted["skipped_invalid"],
        "note": (note or "").strip(),
        "created_at": now,
        "updated_at": now,
    }

    with get_cache_lock(proj.id):
        os.makedirs(_packs_dir(proj), exist_ok=True)
        save_json(_pack_data_path(proj, pack_id), {
            "id": pack_id,
            "entries": extracted["entries"],
            "context_entries": extracted["context_entries"],
        })
        reg = _load_registry(proj)
        reg["packs"].append(record)
        _save_registry(proj, reg)

    activated_info = None
    if activate:
        activated_info = activate_translation_pack(proj, pack_id, settings=settings)
        record["active"] = True
    else:
        record["active"] = False
    return {"pack": record, "activated": activated_info}


def save_current_as_pack(
    proj,
    *,
    name: str = "",
    author: str = "",
    source: str = "自主翻译",
    target_version: str = "",
    note: str = "",
    activate: bool = True,
) -> dict:
    """将当前项目词库（排除 OCR）保存为一套独立译文包，便于与外部精修包自由切换。"""
    with get_cache_lock(proj.id):
        cache = proj.load_cache(exclude_sources=("ocr",))
        if not cache:
            raise ValueError("当前词库为空，暂无可保存的译文")
        ctx_entries = [
            c for c in proj.list_context_entries(limit=5000)
            if c.get("status") != "locked" and c.get("source") != "manual"
        ]
        canonical_blob = json.dumps(cache, ensure_ascii=False, sort_keys=True).encode("utf-8")
        digest = hashlib.sha256(canonical_blob).hexdigest()
        now = int(time.time())
        pack_id = f"pack_{now}_{uuid.uuid4().hex[:6]}"
        pack_name = (name or "").strip() or f"当前译文快照 {time.strftime('%m-%d %H:%M', time.localtime(now))}"
        matched_cnt, extra_cnt = _count_extracted_match(proj, cache)
        record = {
            "id": pack_id,
            "name": pack_name,
            "author": (author or "").strip(),
            "source": (source or "自主翻译").strip(),
            "target_version": (target_version or "").strip(),
            "file_digest": digest,
            "file_name": "",
            "kind": "workspace_snapshot",
            "entries_count": len(cache),
            "matched_extracted_count": matched_cnt,
            "extra_entries_count": extra_cnt,
            "skipped_invalid": 0,
            "note": (note or "").strip(),
            "created_at": now,
            "updated_at": now,
        }
        os.makedirs(_packs_dir(proj), exist_ok=True)
        save_json(_pack_data_path(proj, pack_id), {
            "id": pack_id,
            "entries": cache,
            "context_entries": ctx_entries,
        })
        reg = _load_registry(proj)
        reg["packs"].append(record)
        if activate:
            reg["active_pack_id"] = pack_id
            proj.save_meta(active_pack_id=pack_id, active_pack_name=pack_name)
        _save_registry(proj, reg)
        record["active"] = bool(activate)
        return {"pack": record}


def activate_translation_pack(
    proj,
    pack_id: str,
    *,
    settings: dict | None = None,
    sync_mount: bool = True,
) -> dict:
    """切换启用指定译文包：清除上一包独有译文，写入目标包译文并完整保留用户个人修改；已挂载时同步刷新游戏词典。"""
    pid = (pack_id or "").strip()
    if not pid:
        raise ValueError("缺少译文包 ID")
    with importing(proj):
        reg = _load_registry(proj)
        target = next((p for p in reg["packs"] if p["id"] == pid), None)
        if not target:
            raise ValueError(f"未找到译文包：{pid}")
        data_path = _pack_data_path(proj, pid)
        if not os.path.isfile(data_path):
            raise ValueError(f"译文包数据文件缺失：{pid}")
        pack_data = load_json(data_path, {})
        entries = pack_data.get("entries") if isinstance(pack_data, dict) else {}
        ctx_entries = pack_data.get("context_entries") if isinstance(pack_data, dict) else []

        prev_active = reg["active_pack_id"]
        journal = CrossMediaJournal(proj.dir, "activate_translation_pack").begin([proj.cache_db_path, proj.meta_path])
        try:
            apply_res = proj.cache_store.apply_pack_entries(
                entries or {},
                source=f"pack:{pid}",
                context_entries=ctx_entries or [],
            )
            reg["active_pack_id"] = pid
            target["updated_at"] = int(time.time())
            _save_registry(proj, reg)
            proj.save_meta(
                active_pack_id=pid,
                active_pack_name=target["name"],
                display_verified=False,
            )
            journal.commit()
        except Exception:
            journal.rollback()
            raise

        mount_sync = (
            sync_mounted_hook(proj, settings=settings, uninstall_if_empty=False)
            if sync_mount
            else {"action": "skipped", "synced": False}
        )
        return {
            "ok": True,
            "pack_id": pid,
            "pack_name": target["name"],
            "previous_pack_id": prev_active,
            "applied_entries": apply_res["applied_entries"],
            "preserved_manual": apply_res["preserved_manual"],
            "cache_size": proj.count_cache(),
            "mount_sync": mount_sync,
        }


def deactivate_translation_pack(
    proj,
    *,
    settings: dict | None = None,
    sync_mount: bool = True,
) -> dict:
    """停用当前译文包：清除包译文，保留用户个人修改与 OCR 词条；已挂载时按剩余词库自动重刷或卸载补丁。"""
    with importing(proj):
        reg = _load_registry(proj)
        prev_active = reg["active_pack_id"]
        journal = CrossMediaJournal(proj.dir, "deactivate_translation_pack").begin([proj.cache_db_path, proj.meta_path])
        try:
            apply_res = proj.cache_store.apply_pack_entries({}, source="imported")
            reg["active_pack_id"] = ""
            _save_registry(proj, reg)
            proj.save_meta(active_pack_id="", active_pack_name="", display_verified=False)
            journal.commit()
        except Exception:
            journal.rollback()
            raise
        mount_sync = (
            sync_mounted_hook(proj, settings=settings, uninstall_if_empty=True)
            if sync_mount
            else {"action": "skipped", "synced": False}
        )
        return {
            "ok": True,
            "previous_pack_id": prev_active,
            "preserved_manual": apply_res["preserved_manual"],
            "cache_size": proj.count_cache(),
            "mount_sync": mount_sync,
        }


def update_translation_pack(
    proj,
    pack_id: str,
    *,
    name: str | None = None,
    author: str | None = None,
    source: str | None = None,
    target_version: str | None = None,
    note: str | None = None,
) -> dict:
    """更新指定译文包的元信息（名称、作者、来源、适配版本、备注）。"""
    pid = (pack_id or "").strip()
    with get_cache_lock(proj.id):
        reg = _load_registry(proj)
        target = next((p for p in reg["packs"] if p["id"] == pid), None)
        if not target:
            raise ValueError(f"未找到译文包：{pid}")
        if name is not None and name.strip():
            target["name"] = name.strip()
        if author is not None:
            target["author"] = author.strip()
        if source is not None:
            target["source"] = source.strip()
        if target_version is not None:
            target["target_version"] = target_version.strip()
        if note is not None:
            target["note"] = note.strip()
        target["updated_at"] = int(time.time())
        _save_registry(proj, reg)
        if reg["active_pack_id"] == pid:
            proj.save_meta(active_pack_name=target["name"])
        return {**target, "active": reg["active_pack_id"] == pid}


def delete_translation_pack(
    proj,
    pack_id: str,
    *,
    settings: dict | None = None,
    sync_mount: bool = True,
) -> dict:
    """删除指定译文包；若该包当前处于启用状态，则先清除其包译文并保留用户个人修改，并同步已挂载文件。"""
    pid = (pack_id or "").strip()
    with importing(proj):
        reg = _load_registry(proj)
        target = next((p for p in reg["packs"] if p["id"] == pid), None)
        if not target:
            raise ValueError(f"未找到译文包：{pid}")
        was_active = (reg["active_pack_id"] == pid)
        if was_active:
            proj.cache_store.apply_pack_entries({}, source="imported")
            reg["active_pack_id"] = ""
            proj.save_meta(active_pack_id="", active_pack_name="", display_verified=False)
        reg["packs"] = [p for p in reg["packs"] if p["id"] != pid]
        _save_registry(proj, reg)
        dp = _pack_data_path(proj, pid)
        if os.path.isfile(dp):
            try:
                os.remove(dp)
            except OSError:
                pass
        mount_sync = (
            sync_mounted_hook(proj, settings=settings, uninstall_if_empty=True)
            if (was_active and sync_mount)
            else {"action": "skipped", "synced": False}
        )
        return {"ok": True, "deleted": pid, "was_active": was_active, "mount_sync": mount_sync}
