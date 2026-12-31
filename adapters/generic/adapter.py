"""通用本地游戏适配器：支持通用明文文本扫描、MTool 词典导出，以及启动/游玩时长/存档/局内 OCR。"""
from pathlib import Path

from adapters.base import EngineAdapter
from adapters.generic.text_scanner import message_lines, scan_generic_game_texts
from adapters.generic.unreal_text import extract_unreal
from core.common import load_json, save_json, unique_source_texts, validate
from core.library.character_cards import merge_cast
from core.library.import_hygiene import detect_generic_game_signature, get_generic_signature_label, unreal_signature_paths


class GenericAdapter(EngineAdapter):
    name = "generic"
    display_name = "通用本地游戏"
    capabilities = {
        "runtime_translate": False,
        "live_override": False,
        "saves_backup": True,
        "standalone_patch": False,
        "font_config": False,
        "tl_export": False,
    }

    def detect(self, game_dir: str) -> bool:
        # 仅在用户显式导入 .exe / 未命中特定引擎兜底时选用，不在递归扫盘时误判普通文件夹
        return False

    def _extract(self, proj, game_dir, progress_cb, stop_event):
        scan = scan_generic_game_texts(game_dir)
        scenes = scan["scenes"]
        ui_items = scan["ui_items"]
        scanned_files = scan["scanned_files"]
        glossary = load_json(proj.glossary_path, [])
        details = scan.setdefault("scan", {})
        if Path(game_dir, 'package.json').is_file() and Path(game_dir, 'Game.exe').is_file():
            from adapters import get_adapter
            gaps = []
            embedded = get_adapter('rpgmaker').read_embedded(game_dir, scan['failed_files'], gaps)
            if embedded:
                messages, labels, actors, _ = embedded
                scenes.extend(messages)
                scenes.extend(message_lines(messages))
                ui_items.extend(labels)
                glossary = merge_cast(actors, glossary if isinstance(glossary, list) else [])
                details.update(embedded_mz=True, unparsed_plugins=len(gaps))
                scanned_files += 1
        unreal_files = details.get("unreal_files", [])
        if unreal_files:
            localized = extract_unreal(game_dir, unreal_files, scan['failed_files'], stop_event)
            ui_items.extend(localized)
            details['unreal_localized'] = len(localized)
            scanned_files += len({row['file'] for row in localized})
            details['unreal_files'] = unreal_files[:3]
        markers = unreal_signature_paths(game_dir) if unreal_files or not scenes else []
        markers.extend(path for path in unreal_files[:3] if path not in markers)
        asar = Path(game_dir, "resources", "app.asar").is_file()
        sealed = asar or bool(unreal_files or details.get('embedded_mz'))
        details["sealed"] = sealed

        pre_tr = scan.get("pre_translations") or {}
        if pre_tr:
            for scene in scenes:
                for entry in scene["entries"]:
                    if entry["text"] in pre_tr:
                        entry.update(dst=pre_tr[entry["text"]], dst_source="mtool")

        save_json(proj.glossary_path, glossary if isinstance(glossary, list) else [])
        save_json(
            proj.contexts_path,
            {
                "engine": "Generic",
                "total_scenes": len(scenes),
                "stats": {"scenes": len(scenes), "ui_text": len(ui_items), "scanned_files": scanned_files},
                "scenes": scenes,
            },
        )
        save_json(proj.ui_path, {"count": len(ui_items), "items": ui_items})
        save_json(proj.audit_path, {"missed_count": None, "samples": [], "failed_files": scan.get("failed_files", []),
                                    "scan": details, "scanned_files": scanned_files})

        if pre_tr:
            cache = proj.load_cache()
            added = {k: v for k, v in pre_tr.items() if not str(cache.get(k) or "").strip()}
            if added:
                proj.update_cache(added, source="mtool", status="auto", respect_locked=True, return_dict=False)

        total_lines = sum(s["count"] for s in scenes) + len(ui_items)
        out = {
            "characters": len(glossary) if isinstance(glossary, list) else 0,
            "scenes": len(scenes),
            "ui_items": len(ui_items),
            "scanned_files": scanned_files,
            "generic_scan": True,
            "sealed": sealed,
        }
        evidence = f"目录特征 · {'、'.join(markers[:6])}。" if markers else ""
        if details.get('embedded_mz'):
            out['reason'] = '已从封包读取 RPG Maker 明文数据库与事件，其他资源覆盖情况未知。'
        elif details.get('unreal_localized'):
            out['reason'] = f"已读取 Unreal Engine 本地化文本 {details['unreal_localized']} 处，其他资源覆盖情况未知。"
        elif sealed:
            package = "Electron resources/app.asar" if asar else "Unreal Engine 本地化资源（PAK / IoStore / .locres）"
            out["reason"] = f"{package} 内的文本尚未解析。{evidence}封包内中文情况未知。"
        elif total_lines == 0:
            signature = 'unreal' if markers else detect_generic_game_signature(game_dir)
            engine_hint = f'识别到 {get_generic_signature_label(signature)} 特征。' if signature else ''
            out["reason"] = (
                "通用文本扫描未发现可读明文对白或界面文本。"
                + engine_hint + evidence
                + ("当前可使用局内截屏或连续 OCR。" if signature == 'unreal' else
                   "可在「概览与启动」重新识别或手动切换已知引擎，也可使用局内截屏或连续 OCR。")
            )
        return out

    def install_hook(self, proj, game_dir: str, capture_missed: bool = True, **kw) -> dict:
        return {
            "skipped": True,
            "reason": "通用本地游戏暂不支持运行期自动挂载（可导出 MTool 词典、切换正确引擎或使用局内 OCR）",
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
