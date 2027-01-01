"""吉里吉里标准 XP3 / KAG 的离线只读提取与 MTool 词典桥接。"""
from __future__ import annotations

from collections import Counter
from itertools import chain
from pathlib import Path

from adapters.base import EngineAdapter
from core.common import load_json, save_json, unique_source_texts, validate
from core.library.archive_probes import probe_kirikiri_dir
from core.library.extraction import fingerprint

from .extraction import collect_scenes, publish, read_dictionaries, summarize
from .resources import read_scripts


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

    def extract(self, proj, game_dir: str, *, encoding="auto") -> dict:
        return self.extract_with_progress(proj, game_dir, None, None, encoding=encoding)

    def extract_with_progress(self, proj, game_dir, progress_cb, stop_event, *, encoding="auto"):
        if stop_event and stop_event.is_set():
            return {}
        root = Path(game_dir).absolute()
        revision = proj.meta.get('installation_revision', 0)
        signature = fingerprint(root, self.name)
        if progress_cb:
            progress_cb({"message": "检查 XP3 索引与 KAG 散件"})
        scripts, issues, resources = read_scripts(str(root))
        hints = []
        previous_keys = set(proj.extracted_sources()) if hasattr(proj, "extracted_sources") else set()
        previous_keys.update(proj.load_cache())
        scenes, details, unknown = collect_scenes(
            scripts, issues, encoding, progress_cb, stop_event, ui_items=hints, previous_keys=previous_keys,
        )
        if stop_event and stop_event.is_set():
            return {}
        native = {entry["text"] for scene in scenes for entry in scene["entries"]}
        ui_keys = {hint["text"] for hint in hints}
        extra, translations, keys = read_dictionaries(root, native | ui_keys, issues)
        items = hints + extra
        if translations:
            script_entries = (entry for scene in scenes for entry in scene["entries"])
            for entry in chain(script_entries, items):
                if entry["text"] in translations:
                    entry.update(dst=translations[entry["text"]], dst_source="mtool")
        summary = summarize(resources, details, issues, keys)
        archives = set(resources["xp3_files"] + resources["embedded_xp3_exes"])
        sealed = bool(resources["scn"] or (archives and not scripts)
                      or any(issue["file"] in archives for issue in issues))
        summary["sealed"] = sealed
        if sealed:
            summary["reason"] = "封包内中文情况未知。" + summary["reason"]
        stats = {
            "scenes": len(scenes), "ui_text": len(items), "script_unique": len(native),
            "button_hints": len(hints), "button_hint_unique": len(ui_keys), "dictionary_only": len(extra),
            "xp3_files": len(resources["xp3_files"]), "embedded_xp3_exes": len(resources["embedded_xp3_exes"]),
            "script_kinds": dict(Counter(d["kind"] for d in details)),
        }
        contexts = {"engine": "Kirikiri/KAG", "total_scenes": len(scenes), "stats": stats, "scenes": scenes}
        audit = {
            "scan": {"sealed": sealed},
            "summary": summary, "resources": resources, "scripts": details, "unknown_tags": unknown,
            "missed_count": len(issues), "samples": issues[:100], "stats": stats,
            "failed_files": [issue for issue in issues if issue.get('stage') == 'decode'
                             or '无法读取' in issue['reason'] or '不可读' in issue['reason']],
            "audit_note": "疑似漏抓按扫描提示计数，可能含归档覆盖提示及外部译文校验问题",
        }
        from core.library.text_structure import annotate
        ui = {"count": len(items), "items": items}
        coverage = annotate(contexts, ui, audit, game_dir)
        summary['coverage_summary'] = coverage
        imported = publish(proj, root, contexts, ui, audit, translations, stop_event, signature, revision)
        if imported is None:
            return {}
        return {
            "scenes": len(scenes), "ui_items": len(items), "imported_existing": imported, "sealed": sealed,
            "skipped": summary["retained"], "coverage_summary": summary["coverage_summary"],
            "xp3_files": resources["xp3_files"], "embedded_xp3_exes": resources["embedded_xp3_exes"],
            "extraction_summary": summary, "reason": summary["reason"],
        }

    def install_hook(self, proj, game_dir: str, capture_missed: bool = True, **kw) -> dict:
        return {
            "skipped": True,
            "reason": "吉里吉里支持离线提取和导出，暂不支持运行期挂载。请按 Alt+Q 使用局内 OCR。",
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
            if dst is None or validate(src, dst, engine=self.name):
                missing += 1
                if include_empty:
                    mtool[src] = src
            else:
                mtool[src] = dst
                translated += 1
        if mtool:
            save_json(out_path, mtool, indent=4)
        return {"out": out_path, "total": len(mtool), "translated": translated, "missing": missing}
