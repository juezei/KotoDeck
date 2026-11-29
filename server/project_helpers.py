"""项目辅助工具模块：词条检索、文件对话框、游戏主程序/封面探测、词库导入与费用估算（从 server/app.py 解耦）。"""
import json
import os
import shutil
import zlib

from core.common import load_json, save_json, unique_source_texts, validate


def search_entries(proj, q, flt, page, size):
    dc, ui = load_json(proj.contexts_path, {"scenes": []}), load_json(proj.ui_path, {"items": []})
    srcs = unique_source_texts(dc, ui)
    cache = proj.load_cache()
    gf = load_json(proj.google_path, {})
    fl = load_json(proj.failed_path, {})
    qa_map = {x["src"]: x["detail"] for x in load_json(proj.qa_path, {}).get("issues", [])}
    matched = []
    for s in srcs:
        d = cache.get(s, "")
        if flt == "untranslated" and d: continue
        if flt == "translated" and not d: continue
        if flt == "google" and s not in gf: continue
        if flt == "failed" and s not in fl: continue
        if flt == "qa" and s not in qa_map: continue
        if q and q not in s.lower() and q not in d.lower(): continue
        tag = "failed" if s in fl else ("qa" if s in qa_map else ("google" if s in gf else ("ok" if d else "todo")))
        note = str(fl.get(s) or qa_map.get(s) or "")
        matched.append({"src": s, "dst": d, "tag": tag, "note": note})
    start = (page - 1) * size
    return {"total": len(matched), "page": page, "size": size, "items": matched[start:start + size]}


def pick_dialog(kind="folder"):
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
        return filedialog.askopenfilename(title="选择词库或 MTool 模板文件", filetypes=[("JSON / 词库", "*.json;*.mp3;*.*")]) or ""
    finally:
        root.destroy()


def find_game_exe(game_dir):
    root = os.path.abspath(game_dir)
    if os.path.basename(root).lower() == "game":
        root = os.path.dirname(root)
    if not os.path.isdir(root):
        return None
    skip = ("unins", "crash", "python", "unitycrash", "dxsetup", "vcredist", "nwjc")
    cands = [fn for fn in sorted(os.listdir(root))
             if fn.lower().endswith(".exe") and not any(s in fn.lower() for s in skip)]
    return os.path.join(root, cands[0]) if cands else None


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
    if not gdir or not os.path.isdir(gdir):
        return ""
    img_exts = (".png", ".jpg", ".jpeg", ".webp")
    cands = []

    def add(p, prio):
        if p and os.path.isfile(p) and p.lower().endswith(img_exts):
            try:
                sz = os.path.getsize(p)
                if sz >= 1024:
                    cands.append((prio, -sz, p))
            except OSError:
                pass

    if engine == "renpy":
        for rel in (
            os.path.join("game", "gui", "main_menu.png"),
            os.path.join("game", "gui", "main_menu.jpg"),
            os.path.join("game", "gui", "main_menu.webp"),
            os.path.join("game", "gui", "overlay", "main_menu.png"),
            os.path.join("game", "gui", "window_icon.png"),
        ):
            add(os.path.join(gdir, rel), 1)
        img_dir = os.path.join(gdir, "game", "images")
        if os.path.isdir(img_dir):
            for fn in os.listdir(img_dir):
                low = fn.lower()
                if any(k in low for k in ("title", "cover", "menu", "logo", "banner")):
                    add(os.path.join(img_dir, fn), 2)
    elif engine == "rpgmaker":
        for tdir in (os.path.join(gdir, "www", "img", "titles1"), os.path.join(gdir, "img", "titles1")):
            if os.path.isdir(tdir):
                for fn in sorted(os.listdir(tdir)):
                    add(os.path.join(tdir, fn), 1)
        for rel in (os.path.join("www", "icon", "icon.png"), os.path.join("icon", "icon.png")):
            add(os.path.join(gdir, rel), 3)

    for fn in os.listdir(gdir):
        low = fn.lower()
        if any(k in low for k in ("cover", "title", "banner", "header", "capsule", "poster", "icon")):
            add(os.path.join(gdir, fn), 2 if "icon" not in low else 4)
    if not cands:
        return ""
    cands.sort()
    return cands[0][2]


def ensure_auto_cover(proj, gdir):
    """若项目尚无封面，静默从游戏目录自动抓取并保存，失败不报错。"""
    try:
        if proj.cover_path():
            return
        found = auto_find_cover_image(gdir, proj.meta.get("engine", ""))
        if not found:
            return
        ext = os.path.splitext(found)[1].lower() or ".png"
        fname = f"cover{ext}"
        shutil.copy2(found, os.path.join(proj.dir, fname))
        proj.save_meta(cover=fname)
    except Exception:
        pass


def estimate_translation(proj, st):
    dc, ui = load_json(proj.contexts_path, {"scenes": []}), load_json(proj.ui_path, {"items": []})
    srcs = unique_source_texts(dc, ui)
    cache = proj.load_cache()
    missing = [s for s in srcs if s not in cache]
    chars = sum(len(s) for s in missing)
    base_tok = max(0, int(chars / 3.8))
    in_tok = int(base_tok * 1.85) + (len(missing) * 14)
    out_tok = int(base_tok * 1.1) + (len(missing) * 6)
    bs = max(1, int(st.get("batch_size") or 30))
    batches = (len(missing) + bs - 1) // bs if missing else 0

    eng = st.get("engine", "llm")
    proto = (st.get("protocol") or "openai").lower()
    model = (st.get("model") or "").lower()
    if eng == "google" or proto == "ollama":
        cny_in, cny_out, label = 0.0, 0.0, ("免费 Google" if eng == "google" else "本地 Ollama 免费")
    elif "deepseek" in model:
        cny_in, cny_out, label = 2.0, 8.0, "DeepSeek 参考价"
    elif "4o-mini" in model or "mini" in model:
        cny_in, cny_out, label = 1.1, 4.4, "GPT-4o-mini 参考价"
    elif "gemini" in model and "flash" in model:
        cny_in, cny_out, label = 0.75, 3.0, "Gemini Flash 参考价"
    elif "claude" in model and "sonnet" in model:
        cny_in, cny_out, label = 22.0, 110.0, "Claude Sonnet 参考价"
    elif "gpt-4o" in model:
        cny_in, cny_out, label = 18.0, 72.0, "GPT-4o 参考价"
    else:
        cny_in, cny_out, label = 2.0, 8.0, "通用模型参考价"

    cost_cny = round((in_tok / 1_000_000) * cny_in + (out_tok / 1_000_000) * cny_out, 3)
    return {
        "missing_lines": len(missing),
        "total_chars": chars,
        "est_input_tokens": in_tok,
        "est_output_tokens": out_tok,
        "est_total_tokens": in_tok + out_tok,
        "est_batches": batches,
        "est_cost_cny": cost_cny,
        "price_label": label,
        "model": st.get("model", ""),
        "engine": eng,
        "protocol": proto,
    }
