"""Wolf RPG Editor 适配器：自动识别 Data.wolf / Game.dat，支持明文/MTool 词库桥接与封包覆盖审计。"""
from __future__ import annotations

import os
from typing import ClassVar

from adapters.base import EngineAdapter
from adapters.wolf.binary_reader import (
    extract_wolf_dat_positions,
    extract_wolf_event_entries,
    is_meaningful_wolf_text,
)
from adapters.wolf.event_layout import event_scenes
from adapters.wolf.report import (
    SOURCE_LANGUAGES,
    FileCoverage,
    LanguageCoverage,
    TextCoverage,
    directory_language,
    extraction_report,
    is_language_backup,
    select_language,
)
from core.common import load_json, save_json, unique_source_texts, validate
from core.library.extraction import fingerprint
from core.library.wolf_extraction import publish_wolf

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


def _is_meaningful(s: str) -> bool:
    t = s.strip()
    return len(t) <= 500 and not t.startswith("/") and is_meaningful_wolf_text(t)


def _read_lines(path: str) -> list[str]:
    with open(path, "rb") as f:
        raw = f.read()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp932")
    return [line.strip() for line in text.splitlines() if _is_meaningful(line)]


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
    source_languages = SOURCE_LANGUAGES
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

    def extract(self, proj, game_dir: str, *, source_language="auto", cancel_event=None, confirm_empty=None) -> dict:
        return self.extract_with_progress(proj, game_dir, None, cancel_event, source_language=source_language,
                                          confirm_empty=confirm_empty)

    def extract_with_progress(self, proj, game_dir, progress_cb, stop_event, *, source_language="auto",
                              confirm_empty=None) -> dict:
        try:
            return self._scan(proj, game_dir, progress_cb, stop_event, source_language, confirm_empty)
        except (FileNotFoundError, NotADirectoryError) as exc:
            if os.path.isdir(game_dir):
                raise
            raise ValueError("游戏目录已移动或删除，请重新定位游戏目录后再提取") from exc

    def _scan(self, proj, game_dir, progress_cb, stop_event, source_language, confirm_empty):
        if source_language not in self.source_languages:
            raise ValueError("不支持的 Wolf 源语言")
        if stop_event and stop_event.is_set():
            return {}
        revision = getattr(proj, 'meta', {}).get('installation_revision', 0)
        if progress_cb:
            progress_cb({"message": "正在检查 Wolf 词典与语言目录"})
        root = os.path.abspath(game_dir)
        signature = fingerprint(root, self.name)
        scenes: list[dict] = []
        ui_items: list[dict] = []
        seen: set[str] = set()
        chinese_positions: dict[str, int] = {}
        failed: list[dict] = []
        translations: dict[str, str] = {}

        plain = TextCoverage()
        coverage = {key: FileCoverage() for key in ("mtool", "map", "common_event", "database")}
        coverage["text"] = plain
        languages: dict[str, LanguageCoverage] = {}

        def record_failure(group: FileCoverage, rel: str, exc: Exception):
            group.failed += 1
            failed.append({"file": rel, "reason": str(exc)[:160]})

        def add_ui(item):
            text = item["text"]
            language = item.get("language")
            if text in seen:
                if not language and text in chinese_positions:
                    ui_items[chinese_positions.pop(text)] = item
                    languages["zh"].ui_items -= 1
                return
            if language == "zh":
                chinese_positions[text] = len(ui_items)
            if language:
                languages[language].ui_items += 1
            seen.add(text)
            ui_items.append(item)

        # 词典译文的导入独立于 UI 上限，延续原有缓存优先级。
        mtool = coverage["mtool"]
        for fn in sorted(os.listdir(root)):
            if stop_event and stop_event.is_set():
                return {}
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
                if stop_event and stop_event.is_set():
                    return {}
                if not src.strip() or src.startswith("MTool_Meta_DO_NOT_REMOVE"):
                    continue
                if src not in seen:
                    if len(ui_items) < _MAX_ITEMS:
                        add_ui({"id": f"{fn}:{idx}", "file": fn, "type": "wolf_mtool", "text": src, "dst": ""})
                    else:
                        truncated = True
                if not isinstance(dst, str) or not dst.strip() or dst.strip() == src.strip() or src in translations:
                    continue
                if not validate(src, dst, engine=self.name):
                    translations[src] = dst
            if truncated:
                mtool.truncated += 1

        # 先排除备份并盘点语言，再分配文件额度，浅层正文优先于嵌套 DLC。
        data_dir = os.path.join(root, "Data")
        folders = []

        def walk_error(exc):
            if isinstance(exc, FileNotFoundError) and exc.filename == data_dir:
                return  # 纯封包游戏没有 Data 目录。
            raise ValueError("Wolf 数据目录读取失败，请检查路径和权限后重试") from exc

        for r, dirs, files in os.walk(data_dir, onerror=walk_error):
            if stop_event and stop_event.is_set():
                return {}
            dirs[:] = sorted(d for d in dirs if d.lower() not in _SKIP_MEDIA_DIRS and not is_language_backup(d))
            names = sorted(fn for fn in files if fn.lower().endswith((".txt", ".json")))
            if not names:
                continue
            relative_dir = os.path.relpath(r, root).replace("\\", "/")
            code = directory_language(relative_dir)
            folders.append((relative_dir, code, names))
            plain.total += len(names)
            if code:
                languages.setdefault(code, LanguageCoverage()).total += len(names)

        effective_language = select_language(source_language, languages)
        if progress_cb:
            progress_cb({"message": "正在读取 Wolf 明文"})
        for relative_dir, code, names in sorted(folders, key=lambda folder: folder[0].count("/")):
            if code and code != effective_language:
                plain.skipped_language += len(names)
                continue
            lang = languages.get(code)
            for fn in names:
                if stop_event and stop_event.is_set():
                    return {}
                if len(ui_items) >= _MAX_ITEMS:
                    plain.skipped_item_limit += 1
                    continue
                if plain.scanned >= _MAX_SCAN_FILES:
                    plain.skipped_file_limit += 1
                    continue
                rel = f"{relative_dir}/{fn}"
                fp = os.path.join(root, rel)
                try:
                    if os.path.getsize(fp) > _MAX_FILE_BYTES:
                        plain.skipped_size += 1
                        continue
                    if fn.lower().endswith(".json"):
                        texts: list[str] = []
                        _iter_json_strings(load_json(fp), texts)
                    else:
                        texts = _read_lines(fp)
                except (OSError, ValueError, RecursionError) as exc:
                    record_failure(plain, rel, exc)
                    continue
                plain.scanned += 1
                if lang:
                    lang.scanned += 1
                for idx, val in enumerate(texts, 1):
                    if val not in seen and len(ui_items) >= _MAX_ITEMS:
                        plain.truncated += 1
                        break
                    item = {"id": f"{rel}:{idx}", "file": rel, "type": "wolf_text", "text": val, "dst": ""}
                    if lang:
                        item["language"] = code
                    add_ui(item)

        # 地图单独限额，公共事件不受地图文件数或 UI 条目数限制。
        if progress_cb:
            progress_cb({"message": "正在读取 Wolf 地图、公共事件与数据库"})
        binary_scanned = 0
        for folder in ("MapData", "BasicData"):
            directory = os.path.join(data_dir, folder)
            if not os.path.isdir(directory):
                continue
            for fn in sorted(os.listdir(directory)):
                if stop_event and stop_event.is_set():
                    return {}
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
                if kind == "map" and group.scanned >= _MAX_SCAN_FILES:
                    group.skipped_file_limit += 1
                    continue
                if kind == "database" and len(ui_items) >= _MAX_ITEMS:
                    group.skipped_item_limit += 1
                    continue
                try:
                    if os.path.getsize(fp) > _MAX_BINARY_BYTES:
                        group.skipped_size += 1
                        continue
                    with open(fp, "rb") as f:
                        raw = f.read()
                except OSError as exc:
                    record_failure(group, rel, exc)
                    continue
                binary_scanned += 1
                group.scanned += 1
                if kind == "database":
                    remaining = _MAX_ITEMS - len(ui_items)
                    values = extract_wolf_dat_positions(raw, max_items=remaining + 1)
                    if len(values) > remaining:
                        group.truncated += 1
                    # Keep the historical file-local ordinal of each first occurrence.
                    # Later occurrences need their own IDs even across UI pages.
                    file_texts = set()
                    for offset, val in values[:remaining]:
                        repeated = val in file_texts
                        file_texts.add(val)
                        address = f"offset:{offset}" if repeated else len(file_texts)
                        item = dict(id=f"{rel}:{address}", file=rel, type="wolf_dat", text=val, dst="",
                                    source=dict(offset=offset, duplicate=val in seen))
                        if repeated:
                            item["node"] = address
                        ui_items.append(item)
                        seen.add(val)
                    continue
                entries = extract_wolf_event_entries(raw, rel, max_entries=_MAX_EVENT_ENTRIES + 1)
                if len(entries) > _MAX_EVENT_ENTRIES:
                    group.truncated += 1
                    entries = entries[:_MAX_EVENT_ENTRIES]
                scenes.extend(event_scenes(rel, entries))

        if stop_event and stop_event.is_set():
            return {}
        wolf_archives = _find_wolf_archives(root)
        report = extraction_report(coverage, languages, scenes, ui_items, wolf_archives,
                                   source_language, effective_language)
        if not ui_items and not scenes:
            failed.extend({"file": arch, "reason": "unread_wolf_archive"} for arch in wolf_archives)

        result = {
            "scenes": len(scenes),
            "ui_items": len(ui_items),
            "failed_count": len(failed),
            "wolf_archives": len(wolf_archives),
            "binary_files_scanned": binary_scanned,
            **report,
        }
        contexts = {
            "engine": "Wolf RPG Editor",
            "total_scenes": len(scenes),
            "stats": {**result, "ui_text": len(ui_items)},
            "scenes": scenes,
        }
        audit = {"missed_count": None, "failed_files": failed, "samples": failed[:50], "unread_archives": wolf_archives,
                 "audit_note": "可统计未读来源，尚无法核定漏句数"}
        audit['gaps'] = [
            dict(file=scene['file'], kind='unknown_event_page', count=scene['count'],
                 reason='仅定位到文件内文本指令，事件与页归属未确认')
            for scene in scenes if scene.get('event_id') is None
        ]
        if not os.path.isdir(root):
            raise ValueError("游戏目录已移动或删除，请重新定位游戏目录后再提取")
        excluded = set()
        if source_language == "unlocalized" and not report["unique_sources"]:
            excluded = {f"{folder}/{name}" for folder, code, names in folders if code for name in names}
        return publish_wolf(proj, game_dir, contexts, ui_items, audit, translations, result, signature, cancel_event=stop_event,
                            excluded=excluded, confirm_empty=confirm_empty, revision=revision)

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
