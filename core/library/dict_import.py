"""现成词典（MTool JSON / zlib）安全导入、快照保存与原子回滚（A1）。"""
import json
import os
import time
import uuid
import zipfile

from core.common import load_json, save_json
from core.library.dict_preview import (
    META_KEY_PREFIX,
    MODE_ALIASES,
    compute_project_state_fingerprint,
    normalize_safe_mode,
    parse_dict_file,
    preview_dict_import,
)
from core.library.packaging import export_ntpack, import_ntpack
from core.library.recovery import importing
from core.library.storage_migration import CrossMediaJournal

DICT_SNAPSHOT_DIR = "dict_snapshots"

__all__ = [
    "DICT_SNAPSHOT_DIR",
    "META_KEY_PREFIX",
    "MODE_ALIASES",
    "StalePreviewError",
    "apply_dict_import",
    "compute_project_state_fingerprint",
    "list_dict_snapshots",
    "normalize_safe_mode",
    "parse_dict_file",
    "preview_dict_import",
    "rollback_dict_import",
]


class StalePreviewError(ValueError):
    """预览后文件或项目状态发生变化，拒绝写入并附带最新比对结果。"""

    def __init__(self, change_reasons: list[str], preview: dict):
        self.change_reasons = list(change_reasons)
        self.preview = preview
        super().__init__("；".join(self.change_reasons) if self.change_reasons else "预览已过期，请重新比对")


def _plan_name_sync(proj, data: dict) -> tuple[list, dict, int, int]:
    """计算待同步的角色中文名（glossary.json）与术语表（terms.json），不落盘。"""
    exact, lower_map = {}, {}
    for k, v in data.items():
        if not isinstance(k, str) or not isinstance(v, str) or k.startswith(META_KEY_PREFIX):
            continue
        ks, vs = k.strip(), v.strip()
        if not ks or not vs or len(ks) > 40 or len(vs) > 30:
            continue
        exact[ks] = vs
        lower_map.setdefault(ks.lower(), vs)

    glossary = load_json(proj.glossary_path, []) if os.path.isfile(proj.glossary_path) else []
    terms = load_json(proj.terms_path, {}) if os.path.isfile(proj.terms_path) else {}
    synced_chars = synced_terms = 0

    for ch in glossary:
        if not isinstance(ch, dict):
            continue
        name = (ch.get("name") or "").strip()
        if not name:
            continue
        zh = exact.get(name) or lower_map.get(name.lower()) or ""
        if zh and zh != name:
            if not (ch.get("zh") or "").strip():
                ch["zh"] = zh
                synced_chars += 1
            if name not in terms:
                terms[name] = zh
                synced_terms += 1

    return glossary, terms, synced_chars, synced_terms


def _check_preview_freshness(
    preview: dict,
    *,
    preview_token: str = "",
    expected_file_fingerprint: str = "",
    expected_project_fingerprint: str = "",
) -> None:
    reasons: list[str] = []
    if preview_token:
        parts = preview_token.split(":")
        if len(parts) != 3:
            reasons.append("预览令牌格式无效，请重新比对")
        else:
            exp_f, exp_p, exp_m = parts
            if not preview["file_fingerprint"].startswith(exp_f):
                reasons.append("词典文件内容在预览后已变化，请重新比对")
            if not preview["project_fingerprint"].startswith(exp_p):
                reasons.append("项目词库或提取原文在预览后已变化，请重新比对")
            if exp_m != preview["mode"]:
                reasons.append("导入模式与预览时不一致，请重新比对")
    if expected_file_fingerprint and preview["file_fingerprint"] != expected_file_fingerprint:
        if "词典文件内容在预览后已变化，请重新比对" not in reasons:
            reasons.append("词典文件内容在预览后已变化，请重新比对")
    if expected_project_fingerprint and preview["project_fingerprint"] != expected_project_fingerprint:
        if "项目词库或提取原文在预览后已变化，请重新比对" not in reasons:
            reasons.append("项目词库或提取原文在预览后已变化，请重新比对")
    if reasons:
        raise StalePreviewError(reasons, preview)


def apply_dict_import(
    proj,
    src_path: str,
    mode: str = "fill_blank",
    *,
    preview_token: str = "",
    expected_file_fingerprint: str = "",
    expected_project_fingerprint: str = "",
    sync_names: bool = True,
    create_snapshot: bool = True,
    pack_only: bool = False,
) -> dict:
    """安全导入现成词典：校验预览新鲜度、应用前保存完整快照、保护锁定项与上下文人工修改。"""
    norm_mode = normalize_safe_mode(mode)
    with importing(proj):
        preview = preview_dict_import(proj, src_path, mode=norm_mode, limit=0)
        _check_preview_freshness(
            preview,
            preview_token=preview_token,
            expected_file_fingerprint=expected_file_fingerprint,
            expected_project_fingerprint=expected_project_fingerprint,
        )
        to_write = {it["src"]: it["dst"] for it in preview["items"] if it["will_apply"]}
        glossary = terms = None
        synced_chars = synced_terms = 0
        if sync_names:
            parsed = parse_dict_file(src_path)
            glossary, terms, synced_chars, synced_terms = _plan_name_sync(proj, parsed["raw_dict"])

        has_changes = bool(to_write or synced_chars or synced_terms)
        snapshot_id = ""
        snapshot_path = ""
        if create_snapshot and has_changes:
            snap_dir = os.path.join(proj.dir, DICT_SNAPSHOT_DIR)
            os.makedirs(snap_dir, exist_ok=True)
            snapshot_id = f"snap_{int(time.time())}_{uuid.uuid4().hex[:8]}"
            snapshot_path = os.path.join(snap_dir, f"{snapshot_id}.ntpack")
            export_ntpack(
                proj,
                out_path=snapshot_path,
                pack_id=snapshot_id,
                pack_label=f"词典导入前快照 · {os.path.basename(preview['path'])}",
                source_tag="dict_import_snapshot",
            )

        if has_changes:
            targets = [proj.cache_db_path, proj.glossary_path, proj.terms_path]
            if pack_only and to_write:
                targets.append(proj.meta_path)
            journal = CrossMediaJournal(proj.dir, "import_dict").begin(targets)
            try:
                if to_write:
                    if pack_only:
                        proj.save_meta(translation_mode="pack_only", display_verified=False)
                    proj.update_cache(
                        to_write,
                        source="imported",
                        status="auto",
                        respect_locked=True,
                        return_dict=False,
                    )
                if synced_chars:
                    save_json(proj.glossary_path, glossary)
                if synced_terms:
                    save_json(proj.terms_path, terms)
                journal.commit()
            except Exception:
                journal.rollback()
                raise

        cache_size = proj.count_cache() if os.path.isfile(proj.cache_db_path) or has_changes else 0
        counts = preview["counts"]
        return {
            "mode": norm_mode,
            "imported": len(to_write),
            "inserted": counts["will_insert"],
            "replaced": counts["will_replace"],
            "skipped": counts["token_error"],
            "synced_chars": synced_chars,
            "synced_terms": synced_terms,
            "cache_size": cache_size,
            "snapshot_id": snapshot_id,
            "snapshot_path": snapshot_path,
            "file_fingerprint": preview["file_fingerprint"],
            "project_fingerprint": preview["project_fingerprint"],
            "counts": counts,
            "rates": preview["rates"],
        }


def list_dict_snapshots(proj) -> list[dict]:
    """列出该项目通过安全词典导入生成的回滚快照（按时间倒序）。"""
    snap_dir = os.path.join(proj.dir, DICT_SNAPSHOT_DIR)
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


def rollback_dict_import(proj, *, snapshot_id: str = "", snapshot_path: str = "") -> dict:
    """将项目词库、来源、锁定状态、上下文覆盖、人设与术语原子回滚到指定导入前快照。"""
    proj_root = os.path.realpath(proj.dir)
    target = ""
    if snapshot_path:
        cand = os.path.realpath(snapshot_path)
        if os.path.commonpath([proj_root, cand]) != proj_root or not os.path.isfile(cand):
            raise ValueError("无效的快照路径（必须位于当前项目目录内）")
        target = cand
    elif snapshot_id:
        for item in list_dict_snapshots(proj):
            if item["snapshot_id"] == snapshot_id:
                target = item["path"]
                break
        if not target:
            raise ValueError(f"未找到指定快照：{snapshot_id}")
    else:
        snaps = list_dict_snapshots(proj)
        if not snaps:
            raise ValueError("当前项目没有可回滚的词典导入快照")
        target = snaps[0]["path"]
        snapshot_id = snaps[0]["snapshot_id"]

    res = import_ntpack(proj, target, mode="restore", confirm_restore=True)
    return {
        "ok": True,
        "snapshot_id": snapshot_id or os.path.basename(target)[:-7],
        "snapshot_path": target,
        **res,
    }
