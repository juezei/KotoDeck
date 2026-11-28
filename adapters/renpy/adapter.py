"""Ren'Py 引擎适配器：检测、结构化提取、独立挂载/卸载、运行期漏句回收与 MTool 对齐导出。"""
import json
import os
import re
import zlib

from adapters.base import EngineAdapter
from adapters.renpy.builtin_ui import RENPY_BUILTIN_ZH
from adapters.renpy.extractor import extract_renpy_game
from core.common import TOKEN_RE, load_json, save_json, unique_source_texts, validate

LOADER_NAME = "00_nexttrans_loader.rpy"
DICT_NAME = "nexttrans_dict.zlib"
ALPHA_RE = re.compile(r"[A-Za-z]")


def resolve_renpy_game_dir(path):
    """兼容传入游戏根目录（含 game/）或直接传入 game/ 目录。"""
    p = os.path.abspath(path)
    sub = os.path.join(p, "game")
    if os.path.isdir(sub):
        return p, sub
    if os.path.basename(p).lower() == "game":
        return os.path.dirname(p), p
    return p, p


class RenPyAdapter(EngineAdapter):
    name = "renpy"
    display_name = "Ren'Py"

    def detect(self, game_dir: str) -> bool:
        root, gdir = resolve_renpy_game_dir(game_dir)
        if os.path.isdir(os.path.join(root, "renpy")):
            return True
        if os.path.isdir(gdir):
            for fn in os.listdir(gdir):
                if fn.endswith((".rpy", ".rpyc", ".rpa")):
                    return True
        return False

    def extract(self, proj, game_dir: str) -> dict:
        _, gdir = resolve_renpy_game_dir(game_dir)
        res = extract_renpy_game(gdir, load_json(proj.glossary_path, []))
        save_json(proj.glossary_path, res["glossary"])
        save_json(proj.contexts_path, res["contexts"])
        save_json(proj.ui_path, res["ui"])
        save_json(proj.audit_path, res["audit"])

        # 注入 Ren'Py 引擎内置系统弹窗译文（仅补空缺，不覆盖人工修改）
        cache = proj.load_cache()
        added_builtin = 0
        for k, v in RENPY_BUILTIN_ZH.items():
            if k not in cache:
                cache[k] = v
                added_builtin += 1
        if added_builtin:
            proj.save_cache(cache)

        return {
            "characters": len(res["glossary"]),
            "scenes": res["contexts"]["total_scenes"],
            "stats": res["contexts"]["stats"],
            "audit_missed": res["audit"]["missed_count"],
            "builtin_added": added_builtin,
        }

    def install_hook(self, proj, game_dir: str, capture_missed: bool = True, auto_font: bool = True) -> dict:
        _, gdir = resolve_renpy_game_dir(game_dir)
        cache = proj.load_cache()
        merged = dict(RENPY_BUILTIN_ZH)
        for src, dst in cache.items():
            if not validate(src, dst):
                merged[src] = dst
                if "\n" in src:
                    merged[src.replace("\n", "\\n")] = dst.replace("\n", "\\n")
        for ch in load_json(proj.glossary_path, []):
            name, zh = ch.get("name", ""), (ch.get("zh") or "").strip()
            if name and zh and "[" not in name and name not in merged:
                merged[name] = zh

        dict_path = os.path.join(gdir, DICT_NAME)
        packed = zlib.compress(json.dumps(merged, ensure_ascii=False).encode("utf-8"))
        with open(dict_path + ".tmp", "wb") as f:
            f.write(packed)
        os.replace(dict_path + ".tmp", dict_path)

        tpl_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "loader_template.rpy")
        code = (open(tpl_path, "r", encoding="utf-8").read()
                .replace("__CAPTURE_MISSED__", "True" if capture_missed else "False")
                .replace("__AUTO_FONT__", "True" if auto_font else "False"))
        loader_path = os.path.join(gdir, LOADER_NAME)
        with open(loader_path, "w", encoding="utf-8") as f:
            f.write(code)

        proj.save_meta(hook_installed=True, auto_font=auto_font)
        return {"loader": loader_path, "dict": dict_path, "entries": len(merged), "bytes": len(packed), "auto_font": auto_font}
    def uninstall_hook(self, proj, game_dir: str) -> dict:
        _, gdir = resolve_renpy_game_dir(game_dir)
        removed = []
        for fn in (LOADER_NAME, LOADER_NAME + "c", DICT_NAME):
            p = os.path.join(gdir, fn)
            if os.path.exists(p):
                os.remove(p)
                removed.append(fn)
        proj.save_meta(hook_installed=False)
        return {"removed": removed}

    def export_mtool(self, proj, out_path: str = None, template_path: str = None, include_empty: bool = False) -> dict:
        out_path = out_path or proj.mtool_path
        dc = load_json(proj.contexts_path, {"scenes": []})
        ui = load_json(proj.ui_path, {"items": []})
        cache = proj.load_cache()
        srcs = unique_source_texts(dc, ui)
        tpl = load_json(template_path) if template_path else None
        tpl_keys = set(tpl.keys()) if isinstance(tpl, dict) else None

        mtool, tok_pairs = {}, []
        if isinstance(tpl, dict):
            for k, v in tpl.items():
                if k.startswith("MTool_Meta_DO_NOT_REMOVE"):
                    mtool[k] = v
        translated = missing = 0
        for src in srcs:
            dst = cache.get(src)
            if dst is None or validate(src, dst):
                missing += 1
                if include_empty:
                    mtool[src] = src
                continue
            mtool[src] = dst
            translated += 1
            if tpl_keys and ("[" in src or "{" in src):
                tok_pairs.append((src, dst))
        for ch in load_json(proj.glossary_path, []):
            name, zh = ch.get("name", ""), (ch.get("zh") or "").strip()
            if name and zh and "[" not in name and name not in mtool:
                mtool[name] = zh
        frags = 0
        if tpl_keys:
            for src, dst in tok_pairs:
                st = TOKEN_RE.findall(src)
                if st and st == TOKEN_RE.findall(dst):
                    for s_seg, d_seg in zip(TOKEN_RE.split(src), TOKEN_RE.split(dst)):
                        sk, dv = (s_seg, d_seg) if s_seg in tpl_keys else (s_seg.strip(), d_seg.strip())
                        if sk in tpl_keys and ALPHA_RE.search(sk) and dv.strip() and sk not in mtool:
                            mtool[sk] = dv
                            frags += 1
        save_json(out_path, mtool, indent=4)
        return {"out": out_path, "total": len(mtool), "translated": translated, "missing": missing, "frags": frags}
