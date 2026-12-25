"""吉里吉里（Kirikiri / KAG）引擎适配器：识别外置 .xp3 与内嵌 XP3 的 exe，支持 MTool 词库桥接与中文提示。"""
from __future__ import annotations

import os

from adapters.base import EngineAdapter
from core.common import load_json, save_json, unique_source_texts, validate
from core.library.archive_probes import probe_kirikiri_dir

_MAX_ITEMS = 50000


class KirikiriAdapter(EngineAdapter):
    name = "kirikiri"
    display_name = "吉里吉里 (Kirikiri/KAG)"
    capabilities = {
        "runtime_translate": False,
        "live_override": False,
        "saves_backup": True,
        "standalone_patch": False,
        "font_config": False,
        "tl_export": False,
    }

    def detect(self, game_dir: str) -> bool:
        return bool(probe_kirikiri_dir(game_dir).get("detected"))

    def extract(self, proj, game_dir: str) -> dict:
        root = os.path.abspath(game_dir)
        info = probe_kirikiri_dir(root)
        ui_items: list[dict] = []
        seen: set[str] = set()
        cache = proj.load_cache()
        imported_existing = 0

        # 若目录中已有外部解包生成的 ManualTransFile*.json，自动桥接导入词库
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
                            "type": "kirikiri_mtool",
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
            "engine": "Kirikiri/KAG",
            "total_scenes": 0,
            "stats": {
                "scenes": 0,
                "ui_text": len(ui_items),
                "xp3_files": len(info["xp3_files"]),
                "embedded_xp3_exes": len(info["embedded_xp3_exes"]),
            },
            "scenes": [],
        })
        save_json(proj.ui_path, {"count": len(ui_items), "items": ui_items})
        audit_samples = [
            {"file": f, "reason": "kirikiri_xp3_not_yet_supported"}
            for f in (info["xp3_files"] + info["embedded_xp3_exes"])[:20]
        ]
        save_json(proj.audit_path, {"missed_count": len(audit_samples), "samples": audit_samples})

        reason = ""
        if not ui_items:
            if info["embedded_xp3_exes"]:
                names = "、".join(info["embedded_xp3_exes"][:2])
                reason = (
                    f"检测到吉里吉里（Kirikiri/KAG）内嵌 XP3 封包（{names}），"
                    "当前版本暂不支持吉里吉里静态文本提取与运行期挂载，建议直接使用局内截屏/连续 OCR 伴随窗游玩"
                )
            elif info["xp3_files"]:
                names = "、".join(info["xp3_files"][:3])
                reason = (
                    f"检测到吉里吉里（Kirikiri/KAG）XP3 封包（{names}），"
                    "当前版本暂不支持吉里吉里静态文本提取与运行期挂载，建议直接使用局内截屏/连续 OCR 伴随窗游玩"
                )
            else:
                reason = (
                    "已识别为吉里吉里（Kirikiri/KAG）引擎，当前版本暂不支持静态文本提取与运行期挂载，"
                    "建议直接使用局内截屏/连续 OCR 伴随窗游玩"
                )
        return {
            "scenes": 0,
            "ui_items": len(ui_items),
            "imported_existing": imported_existing,
            "xp3_files": info["xp3_files"],
            "embedded_xp3_exes": info["embedded_xp3_exes"],
            "reason": reason,
        }

    def install_hook(self, proj, game_dir: str, capture_missed: bool = True, **kw) -> dict:
        return {
            "skipped": True,
            "reason": "吉里吉里 (Kirikiri/KAG) 当前仅支持识别、启动与存档管理，暂不支持静态提取与运行期挂载（建议使用局内 OCR）",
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
