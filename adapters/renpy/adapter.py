"""Ren'Py 引擎适配器：检测、结构化提取、独立挂载/卸载、运行期漏句回收与 MTool 对齐导出。"""
import json
import os
import re
import zlib
from pathlib import Path

from adapters.base import EngineAdapter
from adapters.renpy.builtin_ui import RENPY_BUILTIN_ZH
from adapters.renpy.compat import inspect_renpy_runtime, resolve_runtime_dirs, validate_renpy_loader_code
from .script_index import extract_scripts
from core.common import TOKEN_RE, load_json, save_json, unique_source_texts, validate
from core.library.import_hygiene import find_best_game_exe

LOADER_NAME = "00_nexttrans_loader.rpy"
DICT_NAME = "nexttrans_dict.zlib"
ALPHA_RE = re.compile(r"[A-Za-z]")
RENPY_TAG_RE = re.compile(r"\{[^{}]*\}")


def resolve_renpy_game_dir(path):
    """兼容传入游戏根目录（含 game/）或直接传入 game/ 目录。"""
    p = os.path.abspath(path)
    sub = os.path.join(p, "game")
    if os.path.isdir(sub):
        return p, sub
    if os.path.basename(p).lower() == "game":
        return os.path.dirname(p), p
    return p, p


def _has_renpy_scripts(directory: str) -> bool:
    if not os.path.isdir(directory):
        return False
    with os.scandir(directory) as entries:
        return any(e.name.lower().endswith((".rpy", ".rpyc", ".rpa")) and e.is_file() for e in entries)


class RenPyAdapter(EngineAdapter):
    name = "renpy"
    display_name = "Ren'Py"
    capabilities = {
        "runtime_translate": True,
        "live_override": True,
        "saves_backup": True,
        "standalone_patch": True,
        "font_config": True,
        "tl_export": True,
    }

    def get_capabilities(self, game_dir: str = "") -> dict:
        caps = super().get_capabilities(game_dir)
        if game_dir:
            reason = inspect_renpy_runtime(game_dir)["mount_block_reason"]
            if reason:
                caps.update(runtime_translate=False, live_override=False, standalone_patch=False,
                            font_config=False, mount_block_reason=reason)
        return caps

    def remove_incompatible_loader(self, game_dir: str) -> None:
        """旧版可能留下源文件或编译缓存，即使项目已标记为未挂载。"""
        directories = {resolve_renpy_game_dir(game_dir)[1], resolve_runtime_dirs(game_dir)[1]}
        for directory in directories:
            loader = Path(directory, LOADER_NAME)
            try:
                if loader.is_file():
                    with loader.open("rb") as source:
                        if not source.read(64).startswith(b"# NextTrans "):
                            raise ValueError(f"{loader} 并非可识别的 KotoDeck 补丁，请检查文件后再原版启动")
                loader.unlink(missing_ok=True)
                Path(directory, LOADER_NAME + "c").unlink(missing_ok=True)
                Path(directory, DICT_NAME).unlink(missing_ok=True)
            except OSError as exc:
                raise ValueError(f"旧版 Ren'Py 补丁清理失败，请关闭游戏并检查目录权限后再原版启动：{exc}") from exc

    def detect(self, game_dir: str) -> bool:
        root, gdir = resolve_renpy_game_dir(game_dir)
        if os.path.isdir(os.path.join(root, "renpy")):
            return True
        if _has_renpy_scripts(gdir):
            return True
        # Older repacks can place both the common library and the story under game/.
        # A launcher at this root distinguishes them from a wrapper around a complete game.
        if root == gdir or not _has_renpy_scripts(os.path.join(gdir, "common")):
            return False
        if not _has_renpy_scripts(os.path.join(gdir, "game")):
            return False
        exe = find_best_game_exe(root, self.name)
        return bool(exe) and os.path.normcase(os.path.dirname(exe)) == os.path.normcase(root)

    def preview(self, game_dir):
        from .script_index import script_index
        from .extractor import extract_renpy_game
        _, root = resolve_renpy_game_dir(game_dir)
        sources, _, issues = script_index(root)
        rows = []
        for name, lines in sorted(sources.items()):
            rows.append(dict(file=name, lines=len(lines), sample=''.join(lines[:12])[:600]))
        return dict(files=rows[:200], total=len(rows), failures=issues[:50],
                    characters=len(extract_renpy_game(root, sources=sources)['glossary']))

    def _extract(self, proj, game_dir, progress_cb, stop_event):
        _, gdir = resolve_renpy_game_dir(game_dir)
        existing_glossary = load_json(proj.glossary_path, [])
        res, rpyc_res = extract_scripts(gdir, existing_glossary)
        rpyc_files = res["audit"]["rpyc_files"]
        if rpyc_files > 0:
            # 合并角色表
            by_var = {c.get("var", ""): c for c in res["glossary"] if isinstance(c, dict)}
            for ch in rpyc_res.get("glossary", []):
                v = ch.get("var", "")
                if v and v not in by_var:
                    by_var[v] = ch
                    res["glossary"].append(ch)
            # 合并剧情场景
            scene_map = {s["scene_id"]: s for s in res["contexts"]["scenes"]}
            for s in rpyc_res["contexts"]["scenes"]:
                sid = s["scene_id"]
                if sid in scene_map:
                    scene_map[sid]["entries"].extend(s["entries"])
                    scene_map[sid]["count"] = len(scene_map[sid]["entries"])
                else:
                    res["contexts"]["scenes"].append(s)
                    scene_map[sid] = s
            res["contexts"]["total_scenes"] = len(res["contexts"]["scenes"])
            for k, v in rpyc_res["contexts"].get("stats", {}).items():
                res["contexts"]["stats"][k] = res["contexts"]["stats"].get(k, 0) + v
            # 合并 UI
            if rpyc_res["ui"]["items"]:
                res["ui"]["items"].extend(rpyc_res["ui"]["items"])
                res["ui"]["count"] = len(res["ui"]["items"])
            res["audit"]["rpyc_files"] = rpyc_files
        cast = {c['var']: c for c in res['glossary']}
        for char in res['glossary']:
            for alias in char['aliases']:
                cast[alias] = char
        for scene in res['contexts']['scenes']:
            for entry in scene['entries']:
                raw = entry.get('speaker_raw') or entry.get('speaker_var')
                if raw and raw in cast and not entry.get('speaker_raw'):
                    char = cast[raw]
                    entry.update(speaker_raw=raw, speaker_var=char['var'], speaker=char['name'])
        from core.library.text_structure import annotate
        summary = annotate(res["contexts"], res["ui"], res["audit"], game_dir)
        save_json(proj.glossary_path, res["glossary"])
        save_json(proj.contexts_path, res["contexts"])
        save_json(proj.ui_path, res["ui"])
        save_json(proj.audit_path, res["audit"])

        # 注入 Ren'Py 引擎内置系统弹窗译文及已有中文 tl/ 字符串译文（仅补空缺，不覆盖人工修改）
        cache = proj.load_cache()
        added_builtin = 0
        for k, v in RENPY_BUILTIN_ZH.items():
            if k not in cache or not str(cache.get(k) or "").strip():
                cache[k] = v
                added_builtin += 1

        tl_imported = 0
        tl_root = os.path.join(gdir, "tl")
        if os.path.isdir(tl_root):
            _zh_dirs = ("schinese", "chinese", "zh_cn", "zh-cn", "zh", "chs", "simplified_chinese")
            old_re = re.compile(r'^\s*old\s+"((?:\\.|[^"\\])*)"\s*$')
            new_re = re.compile(r'^\s*new\s+"((?:\\.|[^"\\])*)"\s*$')
            for sub in sorted(os.listdir(tl_root)):
                if sub.lower() not in _zh_dirs:
                    continue
                sub_dir = os.path.join(tl_root, sub)
                if not os.path.isdir(sub_dir):
                    continue
                for r, _dirs, files in os.walk(sub_dir):
                    for fn in sorted(files):
                        if not fn.lower().endswith(".rpy"):
                            continue
                        try:
                            with open(os.path.join(r, fn), "r", encoding="utf-8-sig", errors="replace") as f:
                                pending_old = None
                                for line in f:
                                    mo = old_re.match(line)
                                    if mo:
                                        pending_old = mo.group(1).replace('\\"', '"').replace("\\n", "\n")
                                        continue
                                    if pending_old is not None:
                                        mn = new_re.match(line)
                                        if mn:
                                            dst = mn.group(1).replace('\\"', '"').replace("\\n", "\n")
                                            if dst.strip() and dst != pending_old and not validate(pending_old, dst, engine="renpy"):
                                                if not str(cache.get(pending_old) or "").strip():
                                                    cache[pending_old] = dst
                                                    tl_imported += 1
                                        pending_old = None
                        except OSError:
                            continue

        if added_builtin or tl_imported:
            proj.save_cache(cache)

        return {
            "characters": len(res["glossary"]),
            "scenes": res["contexts"]["total_scenes"],
            "stats": res["contexts"]["stats"],
            "audit_missed": res["audit"]["missed_count"],
            "coverage_summary": summary,
            "rpyc_failed_count": res["audit"]["rpyc_failed_count"],
            "builtin_added": added_builtin,
            "tl_imported": tl_imported,
            "rpyc_files": rpyc_files,
        }

    def install_hook(self, proj, game_dir: str, capture_missed: bool = True, auto_font: bool = True) -> dict:
        rt_info = inspect_renpy_runtime(game_dir)
        if rt_info["mount_block_reason"]:
            raise ValueError(rt_info["mount_block_reason"])
        _, gdir = resolve_renpy_game_dir(game_dir)
        cache = proj.load_cache(exclude_sources=("ocr",))
        merged = dict(RENPY_BUILTIN_ZH)
        for src, dst in cache.items():
            if not validate(src, dst):
                merged[src] = dst
                if "\n" in src:
                    merged[src.replace("\n", "\\n")] = dst.replace("\n", "\\n")
                    # 多行等长文本自动补录逐行映射（适配个人档案/状态栏按行渲染）
                    slines, dlines = src.split("\n"), dst.split("\n")
                    if len(slines) == len(dlines) and len(slines) <= 12:
                        for sl, dl in zip(slines, dlines):
                            ss, dd = sl.strip(), dl.strip()
                            if ss and dd and ALPHA_RE.search(ss) and ss not in merged:
                                merged[ss] = dd
                # 带 {...} 标签文本：1) 派生去标签纯文本映射（长度>=3）；2) 标签序列一致时按标签边界派生分段映射（适配 {image=...}/{/color} 分段送入 replace_text）
                if "{" in src and "}" in src:
                    ps = RENPY_TAG_RE.sub("", src).strip()
                    pd = RENPY_TAG_RE.sub("", dst).strip()
                    if len(ps) >= 3 and pd and ps != src and ALPHA_RE.search(ps) and ps not in merged:
                        merged[ps] = pd
                    stags = RENPY_TAG_RE.findall(src)
                    if stags and stags == RENPY_TAG_RE.findall(dst):
                        for ss, dd in zip(RENPY_TAG_RE.split(src), RENPY_TAG_RE.split(dst)):
                            sk, dk = ss.strip(), dd.strip()
                            if len(sk) >= 3 and dk and ALPHA_RE.search(sk) and sk not in merged:
                                merged[sk] = dk
        for ch in load_json(proj.glossary_path, []):
            name, zh = (ch.get("name") or "").strip(), (ch.get("zh") or "").strip()
            if name and zh and "[" not in name and name not in merged:
                merged[name] = zh
            for al in (ch.get("aliases") or []):
                al_s = (al or "").strip() if isinstance(al, str) else ""
                if al_s and zh and "[" not in al_s and al_s not in merged:
                    merged[al_s] = zh
        terms = load_json(proj.terms_path, {})
        if isinstance(terms, dict):
            for k, v in terms.items():
                ks, vs = (k or "").strip(), (v or "").strip()
                if ks and vs and 2 <= len(ks) <= 80 and "[" not in ks and "{" not in ks and ks not in merged:
                    merged[ks] = vs

        tpl_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "loader_template.rpy")
        live_url = os.environ.get("NEXTTRANS_SERVER_URL", "http://127.0.0.1:8765")
        with open(tpl_path, "r", encoding="utf-8") as tf:
            tpl_code = tf.read()
        rt_token = proj.ensure_runtime_token()
        code = (tpl_code
                .replace("__CAPTURE_MISSED__", "True" if capture_missed else "False")
                .replace("__AUTO_FONT__", "True" if auto_font else "False")
                .replace("__LIVE_URL__", live_url)
                .replace("__PROJECT_ID__", proj.id)
                .replace("__RUNTIME_TOKEN__", rt_token))

        compat_issues = validate_renpy_loader_code(
            code,
            target_python_major=rt_info["python_major"] or 2,
        )
        if compat_issues:
            raise RuntimeError("Ren'Py 挂载兼容预检未通过：" + "；".join(compat_issues[:3]))

        dict_path = os.path.join(gdir, DICT_NAME)
        packed = zlib.compress(json.dumps(merged, ensure_ascii=False).encode("utf-8"))
        with open(dict_path + ".tmp", "wb") as f:
            f.write(packed)
        os.replace(dict_path + ".tmp", dict_path)

        loader_path = os.path.join(gdir, LOADER_NAME)
        with open(loader_path, "w", encoding="utf-8") as f:
            f.write(code)
        stale_rpyc = loader_path + "c"
        if os.path.exists(stale_rpyc):
            try:
                os.remove(stale_rpyc)
            except OSError:
                pass

        font_warning = ""
        if auto_font:
            cjk_cands = [
                "C:/Windows/Fonts/msyh.ttc",
                "C:/Windows/Fonts/simhei.ttf",
                "C:/Windows/Fonts/msyhbd.ttc",
                "C:/Windows/Fonts/simsun.ttc",
                "C:/Windows/Fonts/NotoSansCJK-Regular.ttc",
                "/System/Library/Fonts/PingFang.ttc",
                "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
            ]
            if not any(os.path.isfile(fp) for fp in cjk_cands):
                font_warning = "当前系统未检测到常用中文字体，游戏内中文可能显示为方框（□□），建议安装思源黑体或微软雅黑"
        proj.save_meta(hook_installed=True, auto_font=auto_font)
        out = {
            "loader": loader_path,
            "dict": dict_path,
            "entries": len(merged),
            "bytes": len(packed),
            "auto_font": auto_font,
            "renpy_version": rt_info["renpy_version"],
            "python_major": rt_info["python_major"],
            "compat_checked": True,
        }
        if rt_info["warnings"]:
            out["compat_warning"] = "；".join(rt_info["warnings"])
        if font_warning:
            out["font_warning"] = font_warning
        return out
    def uninstall_hook(self, proj, game_dir: str) -> dict:
        root, gdir = resolve_renpy_game_dir(game_dir)
        removed = []
        targets = [
            (gdir, LOADER_NAME),
            (gdir, LOADER_NAME + "c"),
            (gdir, DICT_NAME),
            (root, "nexttrans_missed.json"),
            (root, "nexttrans_missed.json.tmp"),
        ]
        if os.path.normcase(os.path.abspath(gdir)) != os.path.normcase(os.path.abspath(root)):
            targets.extend([
                (gdir, "nexttrans_missed.json"),
                (gdir, "nexttrans_missed.json.tmp"),
            ])
        for base, fn in targets:
            p = os.path.join(base, fn)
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
        if mtool:
            save_json(out_path, mtool, indent=4)
        return {"out": out_path, "total": len(mtool), "translated": translated, "missing": missing, "frags": frags}
