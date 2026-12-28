"""NScripter / ONScripter 引擎适配器：识别 0.txt + arc.nsa / nscript.dat，提供中文说明与 MTool 词库桥接。"""
from __future__ import annotations

import os

from adapters.base import EngineAdapter
from core.common import load_json, save_json, unique_source_texts, validate
from core.library.archive_probes import probe_nscripter_dir

_MAX_ITEMS = 50000


class NScripterAdapter(EngineAdapter):
    name = "nscripter"
    display_name = "NScripter"
    capabilities = {
        "runtime_translate": False,
        "live_override": False,
        "saves_backup": True,
        "standalone_patch": False,
        "font_config": False,
        "tl_export": False,
    }

    def detect(self, game_dir: str) -> bool:
        return bool(probe_nscripter_dir(game_dir).get("detected"))

    def preview(self, directory):
        from .preview import preview
        return preview(directory)

    def _extract(self, proj, game_dir, progress_cb, stop_event):
        root = os.path.abspath(game_dir)
        info = probe_nscripter_dir(root)
        ui_items: list[dict] = []
        seen: set[str] = set()
        cache = proj.load_cache()
        imported_existing = 0

        if os.path.isdir(root):
            for fn in sorted(os.listdir(root)):
                if not (fn.lower().startswith("manualtransfile") and fn.lower().endswith(".json")):
                    continue
                data = load_json(os.path.join(root, fn), {})
                if not isinstance(data, dict):
                    continue
                for idx, (src, dst) in enumerate(data.items(), 1):
                    if not isinstance(src, str) or src.startswith("MTool_Meta_DO_NOT_REMOVE"):
                        continue
                    if src not in seen and len(ui_items) < _MAX_ITEMS:
                        seen.add(src)
                        ui_items.append({
                            "id": f"{fn}:{idx}",
                            "file": fn,
                            "type": "nscripter_mtool",
                            "text": src,
                            "dst": "",
                        })
                    if isinstance(dst, str) and dst and dst != src and src not in cache and not validate(src, dst):
                        cache[src] = dst
                        imported_existing += 1

        if imported_existing:
            proj.save_cache(cache)

        save_json(proj.glossary_path, load_json(proj.glossary_path, []))
        save_json(proj.contexts_path, {
            "engine": "NScripter",
            "total_scenes": 0,
            "stats": {
                "scenes": 0,
                "ui_text": len(ui_items),
                "scripts": len(info["scripts"]),
                "archives": len(info["archives"]),
            },
            "scenes": [],
        })
        save_json(proj.ui_path, {"count": len(ui_items), "items": ui_items})
        gaps = [dict(file=f, kind="unparsed_segment", reason="脚本仅支持只读预览", count=1)
                for f in info["scripts"]]
        save_json(proj.audit_path, {
            "missed_count": None, "samples": [], "gaps": gaps, "unread_archives": info["archives"],
            "audit_note": "脚本和封包的漏句数无法核定，明文 0.txt 可单独只读预览",
        })

        reason = ""
        if not ui_items:
            markers = (info["scripts"] + info["archives"])[:4]
            marker_txt = f"（{'、'.join(markers)}）" if markers else ""
            reason = (
                f"检测到 NScripter / ONScripter 引擎文件{marker_txt}，"
                "明文 0.txt 可只读预览和导出，暂不支持自动挂载。可导入词典或使用局内 OCR"
            )
        return {
            "scenes": 0,
            "ui_items": len(ui_items),
            "imported_existing": imported_existing,
            "scripts": info["scripts"],
            "archives": info["archives"],
            "reason": reason,
        }

    def install_hook(self, proj, game_dir: str, capture_missed: bool = True, **kw) -> dict:
        return {
            "skipped": True,
            "reason": "NScripter 当前仅支持识别、启动与存档管理，暂不支持静态提取与运行期挂载（建议使用局内 OCR）",
        }

    def uninstall_hook(self, proj, game_dir: str) -> dict:
        return {"removed": [], "skipped": True}

    def export_mtool(self, proj, out_path: str = None, template_path: str = None, include_empty: bool = False) -> dict:
        dc = load_json(proj.contexts_path, {"scenes": []})
        ui = load_json(proj.ui_path, {"items": []})
        srcs = unique_source_texts(dc, ui)
        if not srcs:
            return {"skipped": True, "total": 0, "translated": 0, "missing": 0}
        out_path = out_path or proj.mtool_path
        cache = proj.load_cache()
        mtool, translated, missing = {}, 0, 0
        for src in srcs:
            dst = cache.get(src)
            if dst is None or validate(src, dst):
                missing += 1
                if include_empty:
                    mtool[src] = src
            else:
                mtool[src] = dst
                translated += 1
        if mtool:
            save_json(out_path, mtool, indent=4)
        return {"out": out_path, "total": len(mtool), "translated": translated, "missing": missing}
