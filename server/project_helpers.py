"""项目辅助工具模块：词条检索、文件对话框、游戏主程序/封面探测、词库导入与费用估算（从 server/app.py 解耦）。"""
from concurrent.futures import ThreadPoolExecutor
import json
import logging
import os
import shutil
import zlib

from core.common import load_json, save_json, unique_source_texts, validate

_LOG = logging.getLogger("kotodeck")
_ENRICH_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="kt-enrich")


def search_entries(proj, q, flt, page, size):
    dc, ui = load_json(proj.contexts_path, {"scenes": []}), load_json(proj.ui_path, {"items": []})
    srcs = unique_source_texts(dc, ui)
    cache = proj.load_cache()
    locked_set = proj.get_locked_keys() if hasattr(proj, "get_locked_keys") else set()
    gf = load_json(proj.google_path, {})
    fl = load_json(proj.failed_path, {})
    qa_map = {x["src"]: x["detail"] for x in load_json(proj.qa_path, {}).get("issues", [])}
    matched = []
    for s in srcs:
        d = cache.get(s, "")
        is_locked = s in locked_set
        if flt == "untranslated" and d:
            continue
        if flt == "translated" and not d:
            continue
        if flt == "locked" and not is_locked:
            continue
        if flt == "google" and s not in gf:
            continue
        if flt == "failed" and s not in fl:
            continue
        if flt == "qa" and s not in qa_map:
            continue
        if q and q not in s.lower() and q not in d.lower():
            continue
        tag = "failed" if s in fl else ("qa" if s in qa_map else ("google" if s in gf else ("ok" if d else "todo")))
        note = str(fl.get(s) or qa_map.get(s) or "")
        matched.append({"src": s, "dst": d, "tag": tag, "note": note, "locked": is_locked})
    start = (page - 1) * size
    return {"total": len(matched), "page": page, "size": size, "items": matched[start:start + size]}


def list_project_scenes(proj, q: str = "", page: int = 1, size: int = 100) -> dict:
    """汇总项目剧情场景目录（含每场景句数、已翻数、QA 异常数），供上下文校对器左侧导航。"""
    dc = load_json(proj.contexts_path, {"scenes": []})
    scenes = dc.get("scenes") if isinstance(dc, dict) else []
    cache = proj.load_cache()
    qa_srcs = {x.get("src") for x in load_json(proj.qa_path, {}).get("issues", []) if isinstance(x, dict)}
    ql = (q or "").strip().lower()
    items = []
    for idx, sc in enumerate(scenes or []):
        if not isinstance(sc, dict):
            continue
        entries = sc.get("entries") or []
        sid = str(sc.get("id") or sc.get("label") or f"scene_{idx}")
        fname = str(sc.get("file") or "")
        label = str(sc.get("label") or sc.get("name") or sid)
        if ql and ql not in sid.lower() and ql not in fname.lower() and ql not in label.lower():
            continue
        total = len(entries)
        translated = 0
        qa_cnt = 0
        for e in entries:
            txt = e.get("text", "") if isinstance(e, dict) else ""
            if txt in cache and cache[txt]:
                translated += 1
            if txt in qa_srcs:
                qa_cnt += 1
        items.append({
            "index": idx,
            "id": sid,
            "file": fname,
            "label": label,
            "total": total,
            "translated": translated,
            "qa_count": qa_cnt,
        })
    start = max(0, (page - 1) * size)
    return {"total": len(items), "page": page, "size": size, "scenes": items[start:start + size]}


def get_scene_entries(proj, scene_index: int, q: str = "", only_issues: bool = False) -> dict:
    """按剧情顺序返回指定场景的上下文校对行（含前句、后句、说话人、全局/上下文覆盖层译文与 QA 标注）。"""
    from core.cache_store import compute_context_hash

    dc = load_json(proj.contexts_path, {"scenes": []})
    scenes = dc.get("scenes") if isinstance(dc, dict) else []
    if not isinstance(scenes, list) or scene_index < 0 or scene_index >= len(scenes):
        raise ValueError(f"场景索引越界：{scene_index}")

    sc = scenes[scene_index]
    entries = sc.get("entries") or []
    sid = str(sc.get("id") or sc.get("label") or f"scene_{scene_index}")
    fname = str(sc.get("file") or "")
    label = str(sc.get("label") or sc.get("name") or sid)
    engine = str(proj.meta.get("engine") or "")

    cache = proj.load_cache()
    locked_set = proj.get_locked_keys() if hasattr(proj, "get_locked_keys") else set()
    qa_map = {x["src"]: x["detail"] for x in load_json(proj.qa_path, {}).get("issues", []) if isinstance(x, dict) and x.get("src")}
    ctx_by_hash = {
        row["context_hash"]: row
        for row in proj.list_context_entries(limit=5000)
        if isinstance(row, dict) and row.get("context_hash")
    }

    ql = (q or "").strip().lower()
    rows = []
    n = len(entries)
    for i, e in enumerate(entries):
        if not isinstance(e, dict):
            continue
        src = str(e.get("text") or "")
        if not src:
            continue
        speaker = str(e.get("speaker") or "")
        etype = str(e.get("type") or "dialogue")
        prev_src = str(entries[i - 1].get("text") or "") if i > 0 and isinstance(entries[i - 1], dict) else ""
        next_src = str(entries[i + 1].get("text") or "") if i + 1 < n and isinstance(entries[i + 1], dict) else ""
        chash = compute_context_hash(
            src,
            speaker=speaker,
            scene_id=sid,
            prev_src=prev_src,
            next_src=next_src,
            engine=engine,
        )
        ctx_row = ctx_by_hash.get(chash)
        global_dst = cache.get(src, "")
        context_dst = ctx_row["dst"] if ctx_row else ""
        effective_dst = context_dst or global_dst
        qa_detail = qa_map.get(src, "")
        is_locked = bool(
            (ctx_row and (ctx_row.get("status") == "locked" or ctx_row.get("source") == "manual"))
            or (src in locked_set)
        )
        if only_issues and not qa_detail:
            continue
        if ql and ql not in src.lower() and ql not in effective_dst.lower() and ql not in speaker.lower():
            continue
        rows.append({
            "index": i,
            "id": str(e.get("id") or f"{scene_index}:{i}"),
            "speaker": speaker,
            "type": etype,
            "src": src,
            "prev_src": prev_src,
            "next_src": next_src,
            "dst": effective_dst,
            "global_dst": global_dst,
            "context_dst": context_dst,
            "context_hash": chash,
            "has_context_override": bool(ctx_row),
            "locked": is_locked,
            "qa_detail": qa_detail,
        })

    return {
        "scene": {
            "index": scene_index,
            "id": sid,
            "file": fname,
            "label": label,
            "total": len(entries),
        },
        "items": rows,
    }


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
            raise RuntimeError(err or "无法打开系统文件选择对话框")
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
    """统一解析入库路径（支持主程序文件/目录、套娃解包与引擎检测），返回 (gdir, exe_path, adapter, err_msg)。"""
    from adapters import BY_NAME, detect_adapter, get_adapter
    from core.library.import_hygiene import unwrap_single_game_dir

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
    if not ad:
        if exe_path or (allow_generic and find_game_exe(gdir)):
            ad = get_adapter("generic")
        else:
            return gdir, exe_path, None, "未识别出支持的游戏引擎，且目录中未找到 .exe 主程序"
    return gdir, exe_path, ad, ""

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


def ensure_auto_cover(proj, gdir, *, auto_scrape=False):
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
                    auto_apply_best_online_match(proj)
                except Exception as exc:
                    _LOG.warning("后台补齐封面/译名失败 (%s): %s", proj.id, exc)

            _ENRICH_POOL.submit(_bg_enrich)
    except Exception as exc:
        _LOG.warning("自动封面提取失败 (%s): %s", getattr(proj, "id", ""), exc)


def estimate_translation(proj, st):
    from core.translation.budget import estimate_project_translation
    return estimate_project_translation(proj, st)
