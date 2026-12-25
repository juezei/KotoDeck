"""词库批量查找替换（P3 #97）：支持预览计数、锁定项保护、控制符校验与版本历史留痕。"""
from __future__ import annotations

import re

from core.common import validate
from core.library.translation_memory import record_to_translation_memory
from core.library.version_history import record_batch_revisions


def batch_replace_translations(
    proj,
    find_text: str,
    replace_text: str,
    *,
    dry_run: bool = False,
    include_locked: bool = False,
    case_sensitive: bool = True,
) -> dict:
    """在当前项目译文中执行批量查找替换，跳过破坏控制符的替换并记录可追溯修改历史。"""
    needle = str(find_text or "")
    repl = str(replace_text or "")
    if not needle:
        raise ValueError("查找关键词不能为空")

    cache = proj.load_cache(exclude_sources=("ocr",))
    meta_map = proj.get_cache_meta() or {}
    eng = (proj.meta.get("engine") or "").strip().lower() or None
    rx = None if case_sensitive else re.compile(re.escape(needle), re.IGNORECASE)

    matched = 0
    skipped_locked = 0
    skipped_invalid = 0
    updates: dict[str, str] = {}
    revisions: list[dict] = []
    samples: list[dict] = []

    for src, dst in cache.items():
        if not isinstance(dst, str) or not dst:
            continue
        if case_sensitive:
            if needle not in dst:
                continue
            new_dst = dst.replace(needle, repl)
        else:
            if not rx.search(dst):
                continue
            new_dst = rx.sub(lambda _m: repl, dst)

        if new_dst == dst:
            continue
        matched += 1
        m = meta_map.get(src) or {}
        is_locked = m.get("status") == "locked" or m.get("source") == "manual"
        if is_locked and not include_locked:
            skipped_locked += 1
            continue
        if not new_dst.strip() or validate(src, new_dst, engine=eng):
            skipped_invalid += 1
            continue

        updates[src] = new_dst
        revisions.append({
            "src": src,
            "old_dst": dst,
            "new_dst": new_dst,
            "old_source": m.get("source", ""),
            "new_source": "manual",
            "old_status": m.get("status", ""),
            "new_status": "locked",
        })
        if len(samples) < 8:
            samples.append({"src": src, "before": dst, "after": new_dst, "locked": is_locked})

    if not dry_run and updates:
        proj.update_cache(
            updates,
            source="manual",
            status="locked",
            respect_locked=not include_locked,
            return_dict=False,
        )
        record_batch_revisions(
            proj,
            revisions,
            action="batch_replace",
            label=f"批量替换：{needle[:20]} → {repl[:20]}",
            source="manual",
        )
        record_to_translation_memory(proj, updates, source="manual")

    return {
        "ok": True,
        "dry_run": bool(dry_run),
        "matched": matched,
        "replaced": len(updates),
        "skipped_locked": skipped_locked,
        "skipped_invalid": skipped_invalid,
        "samples": samples,
    }
