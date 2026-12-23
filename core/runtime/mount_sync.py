"""挂载词典指纹计算与自动同步：切包/停用实时刷新游戏挂载文件，启动前自动检测词库变化并静默重刷。"""
from __future__ import annotations

import hashlib
import logging
import os

from adapters import get_adapter

_LOG = logging.getLogger("kotodeck.runtime.mount_sync")


def _file_stat_token(path: str) -> str:
    if not path:
        return "0:0"
    try:
        st = os.stat(path)
        return f"{st.st_mtime_ns}:{st.st_size}"
    except OSError:
        return "0:0"


def compute_project_mount_digest(proj) -> str:
    """计算影响挂载词典的完整指纹（非 OCR 词库内容 + 人名表/术语表文件状态）。"""
    h = hashlib.sha256()
    if hasattr(proj, "cache_store") and hasattr(proj.cache_store, "content_digest"):
        cache_sig = proj.cache_store.content_digest(exclude_sources=("ocr",))
    else:
        cache = proj.load_cache(exclude_sources=("ocr",))
        ch = hashlib.sha256()
        for k in sorted(cache):
            v = cache[k]
            if isinstance(k, str) and isinstance(v, str):
                ch.update(k.encode("utf-8"))
                ch.update(b"\x1f")
                ch.update(v.encode("utf-8"))
                ch.update(b"\x1e")
        cache_sig = ch.hexdigest()
    h.update(cache_sig.encode("ascii"))
    h.update(b"|g:")
    h.update(_file_stat_token(getattr(proj, "glossary_path", "")).encode("ascii"))
    h.update(b"|t:")
    h.update(_file_stat_token(getattr(proj, "terms_path", "")).encode("ascii"))
    return h.hexdigest()


def _supports_runtime_mount(ad) -> bool:
    if ad is None or getattr(ad, "name", "") == "generic":
        return False
    caps = getattr(ad, "capabilities", None) or {}
    return bool(caps.get("runtime_translate") or caps.get("standalone_patch"))


def build_mount_kwargs(ad, proj, settings: dict | None = None, *, capture_missed=None, auto_font=None) -> dict:
    st = settings or {}
    meta = proj.meta or {}
    cap = bool(st.get("capture_missed", True) if capture_missed is None else capture_missed)
    kw = {"capture_missed": cap}
    if getattr(ad, "name", "") == "renpy":
        if auto_font is not None:
            kw["auto_font"] = bool(auto_font)
        elif "auto_font" in meta:
            kw["auto_font"] = bool(meta.get("auto_font", True))
        else:
            kw["auto_font"] = bool(st.get("auto_font", True))
    return kw


def install_hook_with_digest(ad, proj, game_dir: str, **mount_kw) -> dict:
    """执行适配器挂载，并在成功时记录 mounted_cache_digest 供启动前增量校验。"""
    res = ad.install_hook(proj, game_dir, **mount_kw)
    if isinstance(res, dict) and not res.get("skipped") and proj.meta.get("hook_installed"):
        try:
            proj.save_meta(mounted_cache_digest=compute_project_mount_digest(proj))
        except Exception:
            pass
    return res


def uninstall_hook_and_clear_digest(ad, proj, game_dir: str) -> dict:
    """执行适配器卸载并清空已记录的挂载词库指纹。"""
    res = ad.uninstall_hook(proj, game_dir)
    try:
        proj.save_meta(mounted_cache_digest="")
    except Exception:
        pass
    return res


def sync_mounted_hook(
    proj,
    *,
    settings: dict | None = None,
    uninstall_if_empty: bool = False,
    only_if_stale: bool = False,
    capture_missed=None,
    auto_font=None,
    adapter=None,
    game_dir: str = "",
) -> dict:
    """当项目处于已挂载状态时，将最新词库同步到游戏目录（切包重刷 / 空词库自动卸载 / 启动前过期刷新）。"""
    meta = proj.meta or {}
    if not meta.get("hook_installed"):
        return {"action": "not_mounted", "synced": False}
    if meta.get("translation_mode") == "official_zh":
        return {"action": "skipped", "synced": False}

    gdir = (game_dir or meta.get("game_dir") or "").strip()
    if not gdir or not os.path.isdir(gdir):
        return {"action": "skipped", "synced": False, "reason": "game_dir_missing"}

    ad = adapter or get_adapter(meta.get("engine", "renpy"))
    if not _supports_runtime_mount(ad):
        return {"action": "skipped", "synced": False}

    try:
        has_non_ocr = bool(proj.load_cache(exclude_sources=("ocr",)))
        if uninstall_if_empty and not has_non_ocr:
            res = uninstall_hook_and_clear_digest(ad, proj, gdir)
            return {
                "action": "unmounted",
                "synced": True,
                "removed": res.get("removed", []) if isinstance(res, dict) else [],
            }

        cur_digest = compute_project_mount_digest(proj)
        if only_if_stale:
            prev_digest = str(meta.get("mounted_cache_digest") or "").strip()
            if prev_digest and prev_digest == cur_digest:
                return {"action": "up_to_date", "synced": False}
            if not has_non_ocr:
                return {"action": "skipped", "synced": False}

        mount_kw = build_mount_kwargs(
            ad, proj, settings=settings, capture_missed=capture_missed, auto_font=auto_font
        )
        res = ad.install_hook(proj, gdir, **mount_kw)
        if isinstance(res, dict) and res.get("skipped"):
            return {"action": "skipped", "synced": False, "reason": str(res.get("reason") or "")}
        if proj.meta.get("hook_installed"):
            proj.save_meta(mounted_cache_digest=cur_digest)
        return {
            "action": "remounted",
            "synced": True,
            "entries": int(res.get("entries") or 0) if isinstance(res, dict) else 0,
        }
    except Exception as exc:
        _LOG.warning("sync_mounted_hook failed for project=%s: %s", getattr(proj, "id", "?"), exc)
        return {"action": "failed", "synced": False, "error": str(exc)}
