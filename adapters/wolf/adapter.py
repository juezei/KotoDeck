"""Wolf RPG Editor 适配器：自动识别 Data.wolf / Game.dat，支持明文/MTool 词库桥接与加密归档审计。"""
from __future__ import annotations

import os
import re

from adapters.base import EngineAdapter
from adapters.wolf.binary_reader import extract_wolf_dat_strings, extract_wolf_event_entries
from core.common import load_json, save_json, validate

_MAX_FILE_BYTES = 2 * 1024 * 1024
_MAX_BINARY_BYTES = 16 * 1024 * 1024
_MAX_ITEMS = 20000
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
    capabilities = {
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

        # 1. 桥接根目录 ManualTransFile*.json（兼容 MTool 导出的 Wolf 文本）
        for fn in sorted(os.listdir(root)):
            if fn.lower().startswith("manualtransfile") and fn.lower().endswith(".json"):
                data = load_json(os.path.join(root, fn), {})
                if isinstance(data, dict):
                    for idx, (src, dst) in enumerate(data.items(), 1):
                        if not isinstance(src, str) or src.startswith("MTool_Meta_DO_NOT_REMOVE"):
                            continue
                        if src not in seen and len(ui_items) < _MAX_ITEMS:
                            seen.add(src)
                            ui_items.append({"id": f"{fn}:{idx}", "file": fn, "type": "wolf_mtool", "text": src, "dst": ""})
                        if isinstance(dst, str) and dst and dst != src and src not in cache and not validate(src, dst, engine="wolf"):
                            cache[src] = dst
                            imported_existing += 1

        # 2. 扫描 Data/ 下已解包的明文 .txt / .json 文件（跳过音视频/图片资源目录并限制扫描文件数）
        data_dir = os.path.join(root, "Data")
        scanned_files = 0
        if os.path.isdir(data_dir):
            for r, dirs, files in os.walk(data_dir):
                dirs[:] = sorted(d for d in dirs if d.lower() not in _SKIP_MEDIA_DIRS)
                if scanned_files >= _MAX_SCAN_FILES or len(ui_items) >= _MAX_ITEMS:
                    break
                for fn in sorted(files):
                    if scanned_files >= _MAX_SCAN_FILES or len(ui_items) >= _MAX_ITEMS:
                        break
                    low = fn.lower()
                    if not low.endswith((".txt", ".json")):
                        continue
                    scanned_files += 1
                    fp = os.path.join(r, fn)
                    rel = os.path.relpath(fp, root).replace("\\", "/")
                    try:
                        if os.path.getsize(fp) > _MAX_FILE_BYTES:
                            continue
                        if low.endswith(".json"):
                            obj = load_json(fp, None)
                            texts: list[str] = []
                            _iter_json_strings(obj, texts)
                        else:
                            with open(fp, "r", encoding="utf-8-sig", errors="replace") as f:
                                texts = [ln.strip() for ln in f if _is_meaningful(ln)]
                    except OSError as exc:
                        failed.append({"file": rel, "reason": str(exc)[:160]})
                        continue
                    for idx, val in enumerate(texts, 1):
                        if val in seen or len(ui_items) >= _MAX_ITEMS:
                            continue
                        seen.add(val)
                        ui_items.append({"id": f"{rel}:{idx}", "file": rel, "type": "wolf_text", "text": val, "dst": ""})

        # 2.5 只读解析未加密 Wolf 二进制数据（MapData/*.mps + BasicData/CommonEvent.dat + BasicData/*.dat）
        binary_scanned = 0
        map_dir = os.path.join(data_dir, "MapData")
        if os.path.isdir(map_dir):
            for fn in sorted(os.listdir(map_dir)):
                if binary_scanned >= _MAX_SCAN_FILES:
                    break
                if not fn.lower().endswith(".mps"):
                    continue
                fp = os.path.join(map_dir, fn)
                if not os.path.isfile(fp) or os.path.getsize(fp) > _MAX_BINARY_BYTES:
                    continue
                binary_scanned += 1
                rel = os.path.relpath(fp, root).replace("\\", "/")
                try:
                    with open(fp, "rb") as f:
                        raw = f.read()
                    ents = extract_wolf_event_entries(raw, rel)
                    if ents:
                        scenes.append({
                            "scene_id": rel,
                            "file": rel,
                            "label": os.path.splitext(fn)[0],
                            "count": len(ents),
                            "entries": ents,
                        })
                except OSError as exc:
                    failed.append({"file": rel, "reason": str(exc)[:160]})

        basic_dir = os.path.join(data_dir, "BasicData")
        if os.path.isdir(basic_dir):
            for fn in sorted(os.listdir(basic_dir)):
                low = fn.lower()
                fp = os.path.join(basic_dir, fn)
                if not os.path.isfile(fp) or os.path.getsize(fp) > _MAX_BINARY_BYTES:
                    continue
                rel = os.path.relpath(fp, root).replace("\\", "/")
                if low == "commonevent.dat":
                    binary_scanned += 1
                    try:
                        with open(fp, "rb") as f:
                            raw = f.read()
                        ents = extract_wolf_event_entries(raw, rel)
                        if ents:
                            scenes.append({
                                "scene_id": rel,
                                "file": rel,
                                "label": "CommonEvent",
                                "count": len(ents),
                                "entries": ents,
                            })
                    except OSError as exc:
                        failed.append({"file": rel, "reason": str(exc)[:160]})
                elif low in _BASIC_DAT_TARGETS and len(ui_items) < _MAX_ITEMS:
                    binary_scanned += 1
                    try:
                        with open(fp, "rb") as f:
                            raw = f.read()
                        for idx, val in enumerate(extract_wolf_dat_strings(raw, max_items=_MAX_ITEMS - len(ui_items)), 1):
                            if val in seen or len(ui_items) >= _MAX_ITEMS:
                                continue
                            seen.add(val)
                            ui_items.append({"id": f"{rel}:{idx}", "file": rel, "type": "wolf_dat", "text": val, "dst": ""})
                    except OSError as exc:
                        failed.append({"file": rel, "reason": str(exc)[:160]})

        # 3. 检测未解包的加密 .wolf 归档，写入审计提示用户走局内 OCR 或外部解包
        wolf_archives = _find_wolf_archives(root)
        if wolf_archives and not ui_items and not scenes:
            for arch in wolf_archives:
                failed.append({"file": arch, "reason": "encrypted_wolf_archive"})

        if imported_existing:
            proj.save_cache(cache)
        save_json(proj.glossary_path, load_json(proj.glossary_path, []))
        save_json(proj.contexts_path, {
            "engine": "Wolf RPG Editor",
            "total_scenes": len(scenes),
            "stats": {
                "scenes": len(scenes),
                "ui_text": len(ui_items),
                "wolf_archives": len(wolf_archives),
                "binary_files_scanned": binary_scanned,
            },
            "scenes": scenes,
        })
        save_json(proj.ui_path, {"count": len(ui_items), "items": ui_items})
        save_json(proj.audit_path, {"missed_count": len(failed), "samples": failed[:50]})
        reason = ""
        mps_scanned = 0
        if os.path.isdir(map_dir):
            try:
                mps_scanned = sum(1 for fn in os.listdir(map_dir) if fn.lower().endswith(".mps"))
            except OSError:
                mps_scanned = 0
        if not ui_items and not scenes:
            if wolf_archives:
                reason = (
                    f"检测到 {len(wolf_archives)} 个加密 .wolf 封包（{', '.join(wolf_archives[:3])}），"
                    "当前仅支持未加密 Data/BasicData/*.dat、MapData/*.mps、明文或 MTool 词库，建议先解包或使用局内 OCR 伴随窗"
                )
            else:
                reason = "未在 Data/BasicData/*.dat、MapData/*.mps、明文或 ManualTransFile*.json 中发现可提取文本"
        elif not scenes and mps_scanned > 0:
            reason = (
                f"已扫描 {mps_scanned} 个地图文件（.mps），但未解析出剧情对白事件（scenes=0），"
                "仅提取了数据库/界面文本；可能为加密或暂不支持的 Wolf 地图格式，建议检查或使用局内 OCR 伴随窗"
            )
        return {
            "scenes": len(scenes),
            "ui_items": len(ui_items),
            "imported_existing": imported_existing,
            "wolf_archives": len(wolf_archives),
            "binary_files_scanned": binary_scanned,
            "failed_count": len(failed),
            "reason": reason,
        }

    def install_hook(self, proj, game_dir: str, capture_missed: bool = True, **kw) -> dict:
        return {"skipped": True, "reason": "Wolf RPG 适配器当前专注离线提取与词库桥接"}

    def uninstall_hook(self, proj, game_dir: str) -> dict:
        return {"removed": [], "skipped": True}

    def export_mtool(self, proj, out_path: str = None, template_path: str = None, include_empty: bool = False) -> dict:
        return {"skipped": True, "total": 0, "translated": 0, "missing": 0}
