"""挂载词典指纹计算与自动同步：切包/停用实时刷新游戏挂载文件，启动前自动检测词库变化并静默重刷。"""
from __future__ import annotations

import hashlib
import logging
import os

from pathlib import Path

from adapters import get_adapter, resolve_renpy_game_dir, resolve_rm_dirs, resolve_tyrano_root, resolve_xunity_layout
from core.library.installations import _make_install_id
from core.library.project_cache import get_cache_lock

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
    from core.library.translation_sources import ignores_mtool
    if ignores_mtool(getattr(proj, 'meta', {})):
        h.update(b'no-mtool')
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


def _mount_digest(proj, ad, game_dir, options):
    digest = compute_project_mount_digest(proj)
    if ad.name not in ('rpgmaker', 'tyrano'):
        return digest
    # These fields are embedded in the loader even when the dictionary is unchanged.
    fields = (digest, ad.name, _make_install_id(game_dir), proj.meta.get('runtime_token') or '',
              os.environ.get('NEXTTRANS_SERVER_URL', 'http://127.0.0.1:8765'),
              str(bool(options.get('capture_missed', True))))
    return hashlib.sha256('\0'.join(fields).encode('utf-8')).hexdigest()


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


def _verify_hook_files(engine, game_dir, installed):
    """核验实际词典、加载器和入口注册，兼容旧版未记录文件路径的挂载。"""
    entry = marker = None
    if engine == "renpy":
        root = Path(resolve_renpy_game_dir(game_dir)[1])
        files = [root / "nexttrans_dict.zlib", root / "00_nexttrans_loader.rpy"]
        if not installed:
            files.append(root / "00_nexttrans_loader.rpyc")
    elif engine == "rpgmaker":
        _, data, js = resolve_rm_dirs(game_dir)
        files = [Path(data, "nexttrans_dict.json"), Path(js, "plugins", "NextTransLoader.js")]
        entry, marker = Path(js, "plugins.js"), b'"NextTransLoader"'
    elif engine == "tyrano":
        root = Path(resolve_tyrano_root(game_dir))
        files = [root / "data/nexttrans_dict.json", root / "tyrano/nexttrans_loader.js"]
        entry, marker = root / "index.html", b"nexttrans_loader.js"
    elif engine == "unity":
        out, ini, _ = resolve_xunity_layout(game_dir)
        files = [Path(game_dir, out)]
        if not installed:
            files.append(Path(game_dir, ini + ".ntpatch.json"))
    else:
        raise ValueError("无法核验该引擎的挂载文件")
    for path in files:
        if installed and (not path.is_file() or not path.stat().st_size):
            raise ValueError(f"挂载文件缺失或为空：{path.name}")
        if not installed and path.exists():
            raise ValueError(f"卸载后仍有挂载文件：{path.name}")
    if entry and (not entry.is_file() or (marker in entry.read_bytes()) != installed):
        raise ValueError(f"游戏入口挂载状态与预期不符：{entry.name}")


def _run_hook(ad, proj, game_dir, *, install, **kwargs):
    if _supports_runtime_mount(ad) and not os.path.isdir(game_dir):
        raise ValueError("游戏目录不存在，请检查安装路径")
    before = bool(proj.meta.get("hook_installed"))
    action = "挂载" if install else "卸载"
    try:
        result = ad.install_hook(proj, game_dir, **kwargs) if install else ad.uninstall_hook(proj, game_dir)
        if not isinstance(result, dict):
            raise ValueError(f"适配器未返回有效的{action}结果")
        if result.get("error") or result.get("failed") or result.get("ok") is False or result.get("success") is False:
            raise ValueError(result.get("error") or result.get("reason") or f"适配器{action}失败")
        if result.get("skipped"):
            if bool(proj.meta.get("hook_installed")) != before:
                proj.save_meta(hook_installed=before)
            return result
        if bool(proj.meta.get("hook_installed")) != install:
            raise ValueError(f"适配器未确认{action}状态")
        if not install and not isinstance(result.get("removed"), list):
            raise ValueError("适配器未返回卸载文件清单")
        _verify_hook_files(ad.name, game_dir, install)
    except Exception:
        if bool(proj.meta.get("hook_installed")) != before:
            proj.save_meta(hook_installed=before)
        raise
    return result


def install_hook_with_digest(ad, proj, game_dir: str, **mount_kw) -> dict:
    with get_cache_lock(proj.id):
        res = _run_hook(ad, proj, game_dir, install=True, **mount_kw)
        if not res.get("skipped"):
            proj.save_meta(mounted_cache_digest=_mount_digest(proj, ad, game_dir, mount_kw))
        return res


def uninstall_hook_and_clear_digest(ad, proj, game_dir: str) -> dict:
    with get_cache_lock(proj.id):
        res = _run_hook(ad, proj, game_dir, install=False)
        if not res.get("skipped"):
            proj.save_meta(mounted_cache_digest="")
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
    """词库操作已提交，独立报告目标安装版本与实际挂载结果。"""
    with get_cache_lock(proj.id):
        result = {"action": "skipped", "synced": False}
        try:
            meta = proj.meta
            gdir = (game_dir or meta.get("game_dir") or "").strip()
            result.update(game_dir=gdir, installation_id=meta.get("active_installation_id", ""))
            if not meta.get("hook_installed"):
                return {**result, "action": "not_mounted"}
            ad = adapter or get_adapter(meta.get("engine", "renpy"))
            if not _supports_runtime_mount(ad):
                return {**result, "reason": "unsupported_engine"}
            if not gdir or not os.path.isdir(gdir):
                return {**result, "reason": "game_dir_missing"}

            has_entries = bool(proj.load_cache(exclude_sources=("ocr",)))
            if uninstall_if_empty and not has_entries:
                result["operation"] = "unmount"
                res = uninstall_hook_and_clear_digest(ad, proj, gdir)
                if res.get("skipped"):
                    return {**result, "reason": res.get("reason") or "adapter_skipped"}
                return {**result, "action": "unmounted", "synced": True, "removed": res["removed"]}

            result["operation"] = "remount"
            kw = build_mount_kwargs(ad, proj, settings=settings, capture_missed=capture_missed, auto_font=auto_font)
            if only_if_stale:
                if meta.get("mounted_cache_digest") == _mount_digest(proj, ad, gdir, kw):
                    return {**result, "action": "up_to_date"}
                if ad.name in ('rpgmaker', 'tyrano'):
                    # Project-level hook_installed can belong to another installation.
                    if ad.name == 'rpgmaker':
                        loader = Path(resolve_rm_dirs(gdir)[2], 'plugins', 'NextTransLoader.js')
                    else:
                        loader = Path(resolve_tyrano_root(gdir), 'tyrano', 'nexttrans_loader.js')
                    if not loader.is_file():
                        return {**result, "action": "not_mounted"}
                elif not has_entries:
                    return {**result, "reason": "empty_cache"}
            res = install_hook_with_digest(ad, proj, gdir, **kw)
            if res.get("skipped"):
                return {**result, "reason": res.get("reason") or "adapter_skipped"}
            return {**result, "action": "remounted", "synced": True, "entries": int(res.get("entries") or 0)}
        except Exception as exc:
            _LOG.warning("sync_mounted_hook failed for project=%s: %s", proj.id, exc)
            return {**result, "action": "failed", "error": str(exc)}
