"""C3 游戏启动编排：每游戏启动参数、原版启动（临时卸载并在退出后恢复挂载）与退出自动备份。"""
from __future__ import annotations

import logging
import os
import shlex

from adapters import get_adapter
from core.library.project_cache import get_cache_lock
from core.process_manager import GAME_PROCESSES
from core.runtime.mount_sync import (
    install_hook_with_digest,
    sync_mounted_hook,
    uninstall_hook_and_clear_digest,
)
from core.saves import create_backup


def parse_launch_args(raw_args) -> list[str]:
    """解析启动参数（支持命令行字符串或参数列表，兼容 Windows 引号路径）。"""
    if isinstance(raw_args, list):
        return [str(x).strip() for x in raw_args if str(x).strip()]
    txt = str(raw_args or "").strip()
    if not txt:
        return []
    try:
        tokens = shlex.split(txt, posix=False)
    except ValueError:
        tokens = txt.split()
    out = []
    for tok in tokens:
        if len(tok) >= 2 and ((tok[0] == '"' and tok[-1] == '"') or (tok[0] == "'" and tok[-1] == "'")):
            tok = tok[1:-1]
        if tok:
            out.append(tok)
    return out


from core.library.import_hygiene import find_best_game_exe as _find_best_game_exe


def _find_exe_in_dir(game_dir: str) -> str | None:
    return _find_best_game_exe(game_dir) or None


def _refresh_runtime_on_exit(proj, directory):
    from core.library.project_lifecycle import ProjectConflict
    from core.library.runtime_sources import import_missed

    try:
        import_missed(proj, directory, allow_inactive=True)
    except (OSError, ValueError, ProjectConflict):
        logging.getLogger(__name__).warning('退出时读取 Ren’Py 漏翻文件失败: %s', proj.id, exc_info=True)


def launch_game_project(
    proj,
    *,
    settings: dict,
    body: dict | None = None,
    process_manager=None,
    popen_fn=None,
    min_exit_backup_sec: int = 10,
) -> dict:
    """启动指定游戏（支持多版本 install_id、每游戏启动参数、原版启动与退出自动备份）。"""
    b = body or {}
    st = settings or {}
    pm = process_manager or GAME_PROCESSES
    meta = proj.meta

    target_gdir = (meta.get("game_dir") or "").strip()
    target_exe = (meta.get("exe_path") or "").strip()
    target_ad = get_adapter(meta.get("engine", "renpy"))

    install_id = str(b.get("install_id") or "").strip()
    if install_id:
        inst = next((x for x in proj.get_installations() if x.get("id") == install_id), None)
        if not inst:
            raise LookupError(f"未找到指定版本：{install_id}")
        target_gdir = str(inst.get("game_dir") or "").strip()
        target_exe = str(inst.get("exe_path") or "").strip()
        target_ad = get_adapter(inst.get("engine") or meta.get("engine", "renpy"))

    vanilla = bool(b.get("vanilla", False))
    capture_missed = bool(b.get("capture_missed", st.get("capture_missed", True)))
    auto_font = bool(b.get("auto_font", st.get("auto_font", True)))
    mount_kw = {"capture_missed": capture_missed}
    if target_ad.name == "renpy":
        mount_kw["auto_font"] = auto_font

    mounted_now = False
    mount_refreshed = False
    temporarily_unmounted = False

    caps = target_ad.get_capabilities(target_gdir)
    block_reason = caps.get("mount_block_reason", "")
    if block_reason:
        # 在词库指纹快路径之前处理旧版遗留，原版退出时也不能恢复不兼容的脚本。
        vanilla = True
        with get_cache_lock(proj.id):
            target_ad.remove_incompatible_loader(target_gdir)
            if not install_id or os.path.normcase(target_gdir) == os.path.normcase(meta.get("game_dir") or ""):
                proj.save_meta(hook_installed=False, mounted_cache_digest="")
    elif vanilla:
        if not install_id and meta.get("hook_installed") and target_ad.name != "generic":
            result = uninstall_hook_and_clear_digest(target_ad, proj, target_gdir)
            temporarily_unmounted = not result.get("skipped")
    else:
        from core.library.chinese_localization import active_localization, verified_official
        mount_supported = caps.get("runtime_translate", False)
        default_mount = st.get("auto_mount_on_launch", True) and not verified_official(active_localization(meta))
        auto_mount = mount_supported and b.get("auto_mount", default_mount)
        if auto_mount and not install_id and not meta.get("hook_installed") and proj.load_cache():
            result = install_hook_with_digest(target_ad, proj, target_gdir, **mount_kw)
            mounted_now = not result.get("skipped")
        elif mount_supported and not install_id and meta.get("hook_installed"):
            sync_res = sync_mounted_hook(
                proj,
                settings=st,
                uninstall_if_empty=False,
                only_if_stale=True,
                capture_missed=capture_missed,
                auto_font=auto_font if target_ad.name == "renpy" else None,
                adapter=target_ad,
                game_dir=target_gdir,
            )
            mount_refreshed = (sync_res.get("action") == "remounted")

    was_unplayed = (meta.get("play_status") or "unplayed") == "unplayed"
    exe = target_exe if (target_exe and os.path.isfile(target_exe)) else _find_exe_in_dir(target_gdir)
    if not exe:
        if mounted_now:
            try:
                uninstall_hook_and_clear_digest(target_ad, proj, target_gdir)
            except Exception:
                pass
        if temporarily_unmounted:
            try:
                install_hook_with_digest(target_ad, proj, target_gdir, **mount_kw)
            except Exception:
                pass
        raise ValueError("未在游戏目录找到可启动的 .exe")

    raw_args = b.get("launch_args") if "launch_args" in b else meta.get("launch_args", "")
    args_list = parse_launch_args(raw_args)

    auto_backed = ""
    if bool(b.get("auto_backup", st.get("auto_backup_on_launch", False))):
        try:
            auto_backed = create_backup(proj, st.get("save_backup_dir"), note="启动前自动备份", auto=True)["id"]
        except Exception:
            pass

    per_game_exit_backup = b.get("backup_on_exit") if "backup_on_exit" in b else meta.get("backup_on_exit")
    should_backup_on_exit = (
        bool(per_game_exit_backup)
        if per_game_exit_backup is not None
        else bool(st.get("auto_backup_on_launch", False))
    )
    explicit_exit_backup = per_game_exit_backup is True

    def _on_exit(p_obj, elapsed_sec):
        if target_ad.name == 'renpy' and capture_missed:
            _refresh_runtime_on_exit(p_obj, target_gdir)
        if temporarily_unmounted:
            try:
                install_hook_with_digest(target_ad, p_obj, target_gdir, **mount_kw)
            except Exception:
                pass
        if should_backup_on_exit and (explicit_exit_backup or elapsed_sec >= min_exit_backup_sec):
            try:
                create_backup(p_obj, st.get("save_backup_dir"), note="退出游戏后自动备份", auto=True)
            except Exception:
                pass

    launch_kwargs: dict = {"on_exit": _on_exit}
    if args_list:
        launch_kwargs["args"] = args_list
    if popen_fn is not None:
        launch_kwargs["popen_fn"] = popen_fn
    if "startup_probe_sec" in b and b["startup_probe_sec"] is not None:
        launch_kwargs["startup_probe_sec"] = float(b["startup_probe_sec"])
    try:
        launch_info = pm.launch(proj, exe, **launch_kwargs)
    except Exception:
        if mounted_now:
            try:
                uninstall_hook_and_clear_digest(target_ad, proj, target_gdir)
            except Exception:
                pass
        if temporarily_unmounted:
            try:
                install_hook_with_digest(target_ad, proj, target_gdir, **mount_kw)
            except Exception:
                pass
        raise

    if was_unplayed:
        proj.save_meta(play_status="playing")

    return {
        "launched": exe,
        "args": args_list,
        "pid": launch_info["pid"],
        "log_path": launch_info.get("log_path", ""),
        "vanilla": vanilla,
        "mount_block_reason": block_reason,
        "temporarily_unmounted": temporarily_unmounted,
        "auto_mounted": mounted_now,
        "mount_refreshed": mount_refreshed,
        "auto_backup": auto_backed,
        "backup_on_exit": should_backup_on_exit,
    }
