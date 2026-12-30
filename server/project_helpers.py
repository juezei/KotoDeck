"""项目辅助工具模块：词条检索、文件对话框、游戏主程序/封面探测、词库导入与费用估算（从 server/app.py 解耦）。"""
from concurrent.futures import ThreadPoolExecutor
import json
import logging
import os
import zlib

from core.common import load_json, save_json, unique_source_texts, validate

_LOG = logging.getLogger("kotodeck")
_ENRICH_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="kt-enrich")


from server.workbench_queries import (  # noqa: E402,F401
    get_scene_entries,
    list_project_scenes,
    search_entries,
)

def _build_windows_dialog_script(kind: str) -> str:
    """生成在独立 STA PowerShell 进程中执行的原生 Windows 文件/目录对话框脚本。"""
    prefix = (
        "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)\n"
        "Add-Type -AssemblyName System.Windows.Forms\n"
        "$owner = New-Object System.Windows.Forms.Form -Property @{ TopMost = $true; ShowInTaskbar = $false }\n"
    )
    if kind == "folder":
        body = (
            "$dlg = New-Object System.Windows.Forms.FolderBrowserDialog\n"
            "$dlg.Description = '选择游戏目录'\n"
            "$dlg.ShowNewFolderButton = $false\n"
            "if ($dlg.ShowDialog($owner) -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $dlg.SelectedPath }\n"
        )
    else:
        if kind == "exe":
            title = "选择游戏主程序文件（例如 Game.exe）"
            flt = "游戏主程序 (*.exe)|*.exe|所有文件 (*.*)|*.*"
        elif kind == "image":
            title = "选择游戏封面图片"
            flt = "图片文件 (*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.gif)|*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.gif|所有文件 (*.*)|*.*"
        else:
            title = "选择词库或 MTool 模板文件"
            flt = "JSON / 词库 (*.json;*.zlib;*.mp3)|*.json;*.zlib;*.mp3|所有文件 (*.*)|*.*"
        body = (
            "$dlg = New-Object System.Windows.Forms.OpenFileDialog\n"
            f"$dlg.Title = '{title}'\n"
            f"$dlg.Filter = '{flt}'\n"
            "if ($dlg.ShowDialog($owner) -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $dlg.FileName }\n"
        )
    return prefix + body + "$owner.Dispose()\n"


def _pick_dialog_tkinter_inline(kind: str = "folder") -> str:
    import tkinter as tk
    from tkinter import filedialog
    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        if kind == "folder":
            return filedialog.askdirectory(title="选择游戏目录") or ""
        if kind == "exe":
            return filedialog.askopenfilename(
                title="选择游戏主程序文件（例如 Game.exe）",
                filetypes=[("游戏主程序", "*.exe"), ("所有文件", "*.*")],
            ) or ""
        if kind == "image":
            return filedialog.askopenfilename(
                title="选择游戏封面图片",
                filetypes=[("图片文件", "*.png;*.jpg;*.jpeg;*.webp;*.bmp;*.gif"), ("所有文件", "*.*")],
            ) or ""
        return filedialog.askopenfilename(
            title="选择词库或 MTool 模板文件",
            filetypes=[("JSON / 词库", "*.json;*.zlib;*.mp3"), ("所有文件", "*.*")],
        ) or ""
    finally:
        root.destroy()


def pick_dialog(kind="folder"):
    """弹出系统文件/目录选择框；避免在 HTTP 工作线程中直接初始化 tkinter 主循环。"""
    import subprocess
    import sys
    import threading

    if threading.current_thread() is threading.main_thread():
        return _pick_dialog_tkinter_inline(kind)

    if os.name == "nt":
        script = _build_windows_dialog_script(kind)
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-STA", "-WindowStyle", "Hidden", "-Command", script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creationflags,
            timeout=180,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()
            _LOG.warning("System file dialog failed (rc=%s): %s", proc.returncode, err)
            raise RuntimeError("无法打开系统文件选择对话框，请尝试手动粘贴路径或确认桌面环境可用")
        return (proc.stdout or "").strip()

    if not getattr(sys, "frozen", False):
        code = (
            "import sys; "
            "from server.project_helpers import _pick_dialog_tkinter_inline; "
            "sys.stdout.write(_pick_dialog_tkinter_inline(sys.argv[1]))"
        )
        proc = subprocess.run(
            [sys.executable, "-c", code, str(kind)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
        )
        if proc.returncode != 0:
            err = (proc.stderr or proc.stdout or "").strip()
            raise RuntimeError(err or "无法打开系统文件选择对话框")
        return (proc.stdout or "").strip()

    raise RuntimeError("当前运行环境不支持在后台线程中打开 tkinter 对话框")


def find_game_exe(game_dir):
    from core.library.import_hygiene import find_best_game_exe
    return find_best_game_exe(game_dir) or None



def resolve_game_open_target(raw_path: str, forced_engine: str = "", *, allow_generic: bool = True):
    """统一解析入库路径（支持主程序文件/目录、套娃解包、\\game 归位与引擎检测），返回 (gdir, exe_path, adapter, err_msg)。"""
    from adapters import BY_NAME, detect_adapter, get_adapter
    from core.library.import_hygiene import unwrap_single_game_dir
    from core.library.path_normalizer import normalize_game_root_dir

    raw = str(raw_path or "").strip().strip('"')
    if not raw:
        return "", "", None, "请选择游戏目录或主程序文件"
    exe_path = os.path.abspath(raw) if os.path.isfile(raw) else ""
    gdir = os.path.dirname(exe_path) if exe_path else raw
    if not os.path.isdir(gdir):
        return gdir, exe_path, None, f"目录不存在：{gdir}"
    forced = str(forced_engine or "").strip()
    ad = get_adapter(forced) if forced in BY_NAME else detect_adapter(gdir)
    if not ad and not exe_path and not find_game_exe(gdir):
        unwrapped = unwrap_single_game_dir(gdir)
        if unwrapped != os.path.abspath(gdir):
            gdir = unwrapped
            ad = get_adapter(forced) if forced in BY_NAME else detect_adapter(gdir)
    if ad is not None:
        norm_root = normalize_game_root_dir(gdir, ad.name)
        if norm_root != os.path.abspath(gdir):
            gdir = norm_root
    if not ad:
        if exe_path or (allow_generic and find_game_exe(gdir)):
            ad = get_adapter("generic")
        else:
            return gdir, exe_path, None, "未识别出支持的游戏引擎，且目录中未找到 .exe 主程序"
    return gdir, exe_path, ad, ""


def find_open_target_trash(trash, raw, game_dir, engine="", *, reject_exact=True):
    """Check both the supplied installation and the normalized game root."""
    from core.library.project_lifecycle import trashed_conflict

    raw = str(raw or "").strip().strip('"')
    if os.path.isfile(raw):
        raw = os.path.dirname(os.path.abspath(raw))
    hints = trash.match(raw, exact_only=True) or trash.match(game_dir, engine)
    if reject_exact and hints.get("trash_match") == "exact":
        raise trashed_conflict(hints["trash_projects"][0]["id"], **hints)
    return hints

def sync_names_from_dict(proj, data):
    """从旧 JSON 词库中自动识别并回填角色固定中文名（glossary.json）与术语表（terms.json）。"""
    exact, lower_map = {}, {}
    for k, v in data.items():
        if not isinstance(k, str) or not isinstance(v, str) or k.startswith("MTool_Meta_DO_NOT_REMOVE"):
            continue
        ks, vs = k.strip(), v.strip()
        if not ks or not vs or len(ks) > 40 or len(vs) > 30:
            continue
        exact[ks] = vs
        lower_map.setdefault(ks.lower(), vs)

    glossary = load_json(proj.glossary_path, [])
    terms = load_json(proj.terms_path, {})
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

    if synced_chars:
        save_json(proj.glossary_path, glossary)
    if synced_terms:
        save_json(proj.terms_path, terms)
    return synced_chars, synced_terms


def import_any_dict(proj, src_path, mode="merge"):
    with open(src_path, "rb") as f:
        raw = f.read()
    data = None
    for dec in (lambda b: b, lambda b: zlib.decompress(zlib.decompress(b)), zlib.decompress):
        try:
            obj = json.loads(dec(raw).decode("utf-8-sig"))
            if isinstance(obj, dict):
                data = obj
                break
        except Exception:
            continue
    if data is None:
        raise ValueError("无法识别的词库格式（支持普通 JSON 与 zlib 压缩词库）")

    synced_chars, synced_terms = sync_names_from_dict(proj, data)
    cache = proj.load_cache()
    imported = skipped = 0
    if mode != "names_only":
        dc, ui = load_json(proj.contexts_path, {"scenes": []}), load_json(proj.ui_path, {"items": []})
        srcs = set(unique_source_texts(dc, ui))
        overwrite = (mode == "polish_base")
        for k, v in data.items():
            if not isinstance(v, str) or k.startswith("MTool_Meta_DO_NOT_REMOVE"):
                continue
            target_k = k if (not srcs or k in srcs) else (k.replace("\\n", "\n") if k.replace("\\n", "\n") in srcs else None)
            if not target_k:
                continue
            dst = v.replace("\\n", "\n") if ("\n" in target_k and "\\n" in v) else v
            if validate(target_k, dst):
                skipped += 1
                continue
            if overwrite or target_k not in cache:
                cache[target_k] = dst
                imported += 1
        proj.save_cache(cache)

    if mode == "polish_base":
        pp = os.path.join(proj.dir, "polished_keys.json")
        if os.path.exists(pp):
            os.remove(pp)

    return {
        "mode": mode,
        "imported": imported,
        "skipped": skipped,
        "synced_chars": synced_chars,
        "synced_terms": synced_terms,
        "cache_size": len(cache),
    }


def auto_find_cover_image(gdir, engine):
    """从游戏目录自动寻找标题图/封面图（优先高清标题图，其次图标/根目录图片）。"""
    from core.library.cover_extractor import find_plain_cover_image
    return find_plain_cover_image(gdir, engine)


def ensure_auto_cover(proj, gdir, *, auto_scrape=False, cover_portrait=False):
    """若项目尚无封面，静默从游戏目录提取；入库开启 auto_scrape 时后台自动补齐在线封面与默认中文译名。"""
    try:
        from core.library.cover_extractor import extract_and_save_auto_cover
        from core.library.game_inspector import is_real_chinese_title
        extract_and_save_auto_cover(proj, gdir)
        need_online = (
            not proj.cover_path()
            or bool(proj.meta.get("cover_is_icon", False))
            or not is_real_chinese_title(proj.meta.get("title_zh") or "")
        )
        if auto_scrape and need_online:
            def _bg_enrich():
                try:
                    if os.environ.get("KOTODECK_DISABLE_AUTO_SCRAPE") == "1":
                        return
                    from core.library.batch_scrape import auto_apply_best_online_match
                    auto_apply_best_online_match(proj, cover_portrait=cover_portrait)
                except Exception as exc:
                    _LOG.warning("后台补齐封面/译名失败 (%s): %s", proj.id, exc)

            _ENRICH_POOL.submit(_bg_enrich)
    except Exception as exc:
        _LOG.warning("自动封面提取失败 (%s): %s", getattr(proj, "id", ""), exc)


def estimate_translation(proj, st):
    from core.translation.budget import estimate_project_translation
    return estimate_project_translation(proj, st)
