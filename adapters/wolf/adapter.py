"""Wolf RPG Editor 适配器：自动识别 Data.wolf / Game.dat，支持明文/MTool 词库桥接与封包覆盖审计。"""
from __future__ import annotations

import os
import re
from typing import ClassVar

from adapters.base import EngineAdapter
from adapters.wolf.binary_reader import (
    extract_wolf_dat_strings,
    extract_wolf_event_entries,
)
from adapters.wolf.report import (
    FileCoverage,
    LanguageCoverage,
    directory_language,
    extraction_report,
)
from core.common import load_json, save_json, unique_source_texts, validate

_MAX_FILE_BYTES = 2 * 1024 * 1024
_MAX_BINARY_BYTES = 16 * 1024 * 1024
_MAX_ITEMS = 20000
_MAX_EVENT_ENTRIES = 10000
_MAX_SCAN_FILES = 400
_BASIC_DAT_TARGETS = ("game.dat", "database.dat", "cdatabase.dat", "sysdatabase.dat")
_SKIP_MEDIA_DIRS = {
    "bgm", "se", "sound", "voice", "movie", "video",
    "cg", "picture", "pictures", "cutin", "systemgraphic",
    "charachip", "mapchip", "enemygraphic", "battleeffect", "ficon",
}
_RE_CODE_ID = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\-/]*$")
_RE_WORDS = re.compile(r"[A-Za-z]{2,}\s+[A-Za-z]{2,}")
_RE_CJK_KANA = re.compile(r"[\u3040-\u30ff\uac00-\ud7af\u4e00-\u9fff]")


def _is_meaningful(s: str) -> bool:
    if not isinstance(s, str):
        return False
    t = s.strip()
    if len(t) < 2 or len(t) > 500:
        return False
    if t.startswith(("#", "//", "/", "./", "http://", "https://")):
        return False
    if _RE_CODE_ID.match(t) or re.fullmatch(r"[\d\s\W_]+", t):
        return False
    return bool(_RE_WORDS.search(t) or _RE_CJK_KANA.search(t))


def _iter_json_strings(obj, out: list[str]):
    if isinstance(obj, str):
        if _is_meaningful(obj):
            out.append(obj.strip())
    elif isinstance(obj, dict):
        for v in obj.values():
            _iter_json_strings(v, out)
    elif isinstance(obj, list):
        for it in obj:
            _iter_json_strings(it, out)


def _find_wolf_archives(root: str) -> list[str]:
    found: list[str] = []
    try:
        for fn in sorted(os.listdir(root)):
            if fn.lower().endswith(".wolf") and os.path.isfile(os.path.join(root, fn)):
                found.append(fn)
    except OSError:
        pass
    data_dir = os.path.join(root, "Data")
    if os.path.isdir(data_dir):
        try:
            for fn in sorted(os.listdir(data_dir)):
                if fn.lower().endswith(".wolf") and os.path.isfile(os.path.join(data_dir, fn)):
                    found.append(f"Data/{fn}")
        except OSError:
            pass
    return found


class WolfAdapter(EngineAdapter):
    name = "wolf"
    display_name = "Wolf RPG Editor"
    capabilities: ClassVar[dict[str, bool]] = {
        "runtime_translate": False,
        "live_override": False,
        "saves_backup": True,
        "standalone_patch": False,
        "font_config": False,
        "tl_export": False,
    }

    def detect(self, game_dir: str) -> bool:
        p = os.path.abspath(game_dir)
        if not os.path.isdir(p):
            return False
        if _find_wolf_archives(p):
            return True
        basic = os.path.join(p, "Data", "BasicData")
        if os.path.isdir(basic):
            for fn in ("Game.dat", "SysDataBase.dat", "DataBase.dat"):
                if os.path.isfile(os.path.join(basic, fn)):
                    return True
        return False

    def extract(self, proj, game_dir: str) -> dict:
        root = os.path.abspath(game_dir)
        scenes: list[dict] = []
        ui_items: list[dict] = []
        seen: set[str] = set()
        failed: list[dict] = []
        cache = proj.load_cache()
        imported_existing = 0

        coverage = {key: FileCoverage() for key in ("mtool", "text", "map", "common_event", "database")}
        languages: dict[str, LanguageCoverage] = {}

        def record_failure(group: FileCoverage, rel: str, exc: Exception):
            group.failed += 1
            failed.append({"file": rel, "reason": str(exc)[:160]})

        # 词典译文的导入独立于 UI 上限，延续原有缓存优先级。
        mtool = coverage["mtool"]
        for fn in sorted(os.listdir(root)):
            if not (fn.lower().startswith("manualtransfile") and fn.lower().endswith(".json")):
                continue
            mtool.total += 1
            try:
                data = load_json(os.path.join(root, fn))
                if not isinstance(data, dict):
                    raise TypeError("MTool 词典应为 JSON 对象")
            except (OSError, TypeError, ValueError, RecursionError) as exc:
                record_failure(mtool, fn, exc)
                continue
            mtool.scanned += 1
            truncated = False
            for idx, (src, dst) in enumerate(data.items(), 1):
                if src.startswith("MTool_Meta_DO_NOT_REMOVE"):
                    continue
                if src not in seen:
                    if len(ui_items) < _MAX_ITEMS:
                        seen.add(src)
                        ui_items.append({"id": f"{fn}:{idx}", "file": fn, "type": "wolf_mtool", "text": src, "dst": ""})
                    else:
                        truncated = True
                if isinstance(dst, str) and dst and dst != src and src not in cache and not validate(src, dst, engine=self.name):
                    cache[src] = dst
                    imported_existing += 1
            if truncated:
                mtool.truncated += 1

        # 额度耗尽后仅枚举候选文件名，以便统计未读目录及实际分母。
        data_dir = os.path.join(root, "Data")
        plain = coverage["text"]
        for r, dirs, files in os.walk(data_dir):
            dirs[:] = sorted(d for d in dirs if d.lower() not in _SKIP_MEDIA_DIRS)
            relative_dir = os.path.relpath(r, root).replace("\\", "/")
            code = directory_language(relative_dir)
            lang = None
            for fn in sorted(files):
                low = fn.lower()
                if not low.endswith((".txt", ".json")):
                    continue
                if code:
                    if lang is None:
                        lang = languages.setdefault(code, LanguageCoverage())
                    lang.total += 1
                plain.total += 1
                if len(ui_items) >= _MAX_ITEMS:
                    plain.skipped_item_limit += 1
                    continue
                if plain.total > _MAX_SCAN_FILES:
                    plain.skipped_file_limit += 1
                    continue
                fp = os.path.join(r, fn)
                rel = f"{relative_dir}/{fn}"
                try:
                    if os.path.getsize(fp) > _MAX_FILE_BYTES:
                        plain.skipped_size += 1
                        continue
                    if low.endswith(".json"):
                        texts: list[str] = []
                        _iter_json_strings(load_json(fp), texts)
                    else:
                        with open(fp, "r", encoding="utf-8-sig", errors="replace") as f:
                            texts = [ln.strip() for ln in f if _is_meaningful(ln)]
                except (OSError, ValueError, RecursionError) as exc:
                    record_failure(plain, rel, exc)
                    continue
                plain.scanned += 1
                if lang:
                    lang.scanned += 1
                for idx, val in enumerate(texts, 1):
                    if val in seen:
                        continue
                    if len(ui_items) >= _MAX_ITEMS:
                        plain.truncated += 1
                        break
                    seen.add(val)
                    ui_items.append({"id": f"{rel}:{idx}", "file": rel, "type": "wolf_text", "text": val, "dst": ""})
                    if lang:
                        lang.ui_items += 1

        # 地图单独限额，公共事件不受地图文件数或 UI 条目数限制。
        binary_scanned = 0
        for folder in ("MapData", "BasicData"):
            directory = os.path.join(data_dir, folder)
            if not os.path.isdir(directory):
                continue
            for fn in sorted(os.listdir(directory)):
                low = fn.lower()
                if folder == "MapData":
                    if not low.endswith(".mps"):
                        continue
                    kind = "map"
                elif low == "commonevent.dat":
                    kind = "common_event"
                elif low in _BASIC_DAT_TARGETS:
                    kind = "database"
                else:
                    continue
                fp = os.path.join(directory, fn)
                if not os.path.isfile(fp):
                    continue
                rel = f"Data/{folder}/{fn}"
                group = coverage[kind]
                group.total += 1
                if kind == "map" and binary_scanned >= _MAX_SCAN_FILES:
                    group.skipped_file_limit += 1
                    continue
                if kind == "database" and len(ui_items) >= _MAX_ITEMS:
                    group.skipped_item_limit += 1
                    continue
                try:
                    if os.path.getsize(fp) > _MAX_BINARY_BYTES:
                        group.skipped_size += 1
                        continue
                    binary_scanned += 1
                    with open(fp, "rb") as f:
                        raw = f.read()
                except OSError as exc:
                    record_failure(group, rel, exc)
                    continue
                group.scanned += 1
                if kind == "database":
                    remaining = _MAX_ITEMS - len(ui_items)
                    values = extract_wolf_dat_strings(raw, max_items=remaining + 1)
                    if len(values) > remaining:
                        group.truncated += 1
                    for idx, val in enumerate(values[:remaining], 1):
                        if val not in seen:
                            seen.add(val)
                            ui_items.append({"id": f"{rel}:{idx}", "file": rel, "type": "wolf_dat", "text": val, "dst": ""})
                    continue
                entries = extract_wolf_event_entries(raw, rel, max_entries=_MAX_EVENT_ENTRIES)
                if len(entries) >= _MAX_EVENT_ENTRIES:
                    group.truncated += 1
                if entries:
                    scenes.append({
                        "scene_id": rel,
                        "file": rel,
                        "label": "CommonEvent" if kind == "common_event" else os.path.splitext(fn)[0],
                        "count": len(entries),
                        "entries": entries,
                    })

        wolf_archives = _find_wolf_archives(root)
        report = extraction_report(coverage, languages, scenes, ui_items, wolf_archives)
        if not ui_items and not scenes:
            failed.extend({"file": arch, "reason": "unread_wolf_archive"} for arch in wolf_archives)

        if imported_existing:
            proj.save_cache(cache)
        save_json(proj.glossary_path, load_json(proj.glossary_path, []))
        stats = {
            "scenes": len(scenes),
            "wolf_archives": len(wolf_archives),
            "binary_files_scanned": binary_scanned,
            **report,
        }
        save_json(proj.contexts_path, {
            "engine": "Wolf RPG Editor",
            "total_scenes": len(scenes),
            "stats": {**stats, "ui_text": len(ui_items)},
            "scenes": scenes,
        })
        save_json(proj.ui_path, {"count": len(ui_items), "items": ui_items})
        save_json(proj.audit_path, {
            "missed_count": len(failed), "samples": failed[:50], "unread_archives": wolf_archives, **report,
        })
        return {
            **stats,
            "ui_items": len(ui_items),
            "imported_existing": imported_existing,
            "failed_count": len(failed),
        }

    def install_hook(self, proj, game_dir: str, capture_missed: bool = True, **kw) -> dict:
        return {"skipped": True, "reason": "Wolf RPG 适配器当前专注离线提取与词库桥接"}

    def uninstall_hook(self, proj, game_dir: str) -> dict:
        return {"removed": [], "skipped": True}

    def export_mtool(self, proj, out_path: str | None = None, template_path: str | None = None,
                     include_empty: bool = False) -> dict:
        contexts = load_json(proj.contexts_path, {"scenes": []})
        ui = load_json(proj.ui_path, {"items": []})
        sources = unique_source_texts(contexts, ui)
        if not sources:
            return {"skipped": True, "total": 0, "translated": 0, "missing": 0}
        out_path = out_path or proj.mtool_path
        cache = proj.load_cache()
        output = {}
        translated = 0
        for src in sources:
            dst = cache.get(src)
            if dst is not None and not validate(src, dst, engine=self.name):
                output[src] = dst
                translated += 1
            elif include_empty:
                output[src] = src
        if output:
            save_json(out_path, output, indent=4)
        return {"out": out_path, "total": len(output), "translated": translated, "missing": len(sources) - translated}
