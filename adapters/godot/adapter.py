"""Godot 引擎适配器：自动识别 project.godot / .pck，纯 Python 只读提取文本资源。"""
import os
import re
import struct

from adapters.base import EngineAdapter
from core.common import load_json, save_json

from .compiled import CompiledScripts
from .localization import csv_rows, dialogue_resource, localized_csv

_PCK_MAGIC = b"GDPC"
_MAX_ENTRY_BYTES = 4 * 1024 * 1024
_MAX_PCK_ENTRIES = 5000
_MAX_PCK_READ = 128 << 20
_SKIP_DIRS = {".godot", ".import", "__pycache__"}
_TEXT_EXTS = (".po", ".csv", ".tscn", ".tres", ".gd", ".dtl")
_COMPILED_BIN_EXTS = (".scn", ".res", ".gdc", ".translation", ".remap")

_RE_PO_MSGID = re.compile(r'^\s*msgid\s+"((?:\\.|[^"\\])*)"\s*$')
_RE_TSCN_PROP = re.compile(
    r'\b(?:text|dialog_text|tooltip_text|placeholder_text|title)\s*=\s*"((?:\\.|[^"\\])*)"'
)
_RE_GD_TR = re.compile(r'\b(?:tr|TranslationServer\.translate)\s*\(\s*(["\'])((?:\\.|(?!\1).)+)\1\s*\)')
_RE_DTL_ID_TAIL = re.compile(r"\s+#id:[A-Za-z0-9_\-]+\s*$")
_RE_CODE_ID = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\-/]*$")


def _unescape(s: str) -> str:
    return s.replace('\\"', '"').replace("\\'", "'").replace("\\n", "\n").replace("\\t", "\t").replace("\\\\", "\\")


def _is_meaningful(s: str) -> bool:
    if not isinstance(s, str):
        return False
    t = s.strip()
    if len(t) < 2 or len(t) > 500:
        return False
    if t.startswith(("res://", "user://", "http://", "https://", "#", "/")):
        return False
    if _RE_CODE_ID.match(t):
        return False
    return not re.fullmatch(r"[\d\s\W_]+", t)


def _find_pck_start(f) -> int | None:
    """定位独立 .pck（偏移 0）或内嵌于 Godot .exe 尾部的 PCK 起始字节偏移。"""
    f.seek(0)
    if f.read(4) == _PCK_MAGIC:
        return 0
    f.seek(0, os.SEEK_END)
    total = f.tell()
    if total < 16:
        return None
    f.seek(total - 12)
    tail_size, tail_magic = struct.unpack("<Q4s", f.read(12))
    if tail_magic != _PCK_MAGIC or tail_size < 16 or tail_size + 12 > total:
        return None
    start = total - tail_size - 12
    f.seek(start)
    return start if f.read(4) == _PCK_MAGIC else None


_REASON_MAP = {
    "encrypted_directory": "封包目录已加密，无法离线提取",
    "encrypted_entry": "封包内部分文本资源已加密，无法离线提取",
    "invalid_magic": "封包文件头无效，无法识别为 Godot PCK 归档",
    "invalid_file_count": "封包目录条目数异常，可能已损坏或加密",
}


def _has_pck_magic(path: str) -> bool:
    try:
        with open(path, "rb") as f:
            return _find_pck_start(f) is not None
    except OSError:
        return False


def _humanize_godot_reason(raw_reason: str) -> str:
    r = str(raw_reason or "").strip()
    if not r:
        return "未知错误"
    low = r.lower()
    for code, zh in _REASON_MAP.items():
        if code in low:
            return zh
    return r


def _read_pck_entries(pck_path: str, stats: dict | None = None) -> tuple[list[tuple[str, bytes]], list[dict]]:
    """只读解析 Godot PCK v1/v2/v3/v4（含 .exe 内嵌 PCK）归档中的文本资源，并记录二进制编译资源统计。"""
    out: list[tuple[str, bytes]] = []
    failed: list[dict] = []
    try:
        with open(pck_path, "rb") as f:
            pck_start = _find_pck_start(f)
            if pck_start is None:
                return out, [{"file": os.path.basename(pck_path), "reason": "invalid_magic"}]
            f.seek(pck_start + 4)
            pack_ver = struct.unpack("<I", f.read(4))[0]
            maj, min_, pat = struct.unpack("<III", f.read(12))
            if stats is not None:
                stats["pack_ver"] = pack_ver
                stats["godot_version"] = f"{maj}.{min_}.{pat}"
            if pack_ver >= 2:
                pack_flags = struct.unpack("<I", f.read(4))[0]
                file_base = struct.unpack("<Q", f.read(8))[0]
                if pack_flags & 1:  # PACK_DIR_ENCRYPTED
                    return out, [{"file": os.path.basename(pck_path), "reason": "encrypted_directory"}]
                if pack_ver >= 3:
                    # Godot 4.5+/4.6 PCK v3+: dir_offset 紧跟 file_base，目录表位于封包尾部，且始终启用相对偏移
                    dir_offset = struct.unpack("<Q", f.read(8))[0]
                    file_base += pck_start
                    f.seek(pck_start + dir_offset)
                else:
                    if pack_flags & 2:  # PACK_REL_FILEBASE
                        file_base += pck_start
                    f.seek(16 * 4, os.SEEK_CUR)  # reserved[16]
            else:
                file_base = 0
                f.seek(16 * 4, os.SEEK_CUR)  # reserved[16]

            file_count = struct.unpack("<I", f.read(4))[0]
            if file_count > 200000:
                return out, [{"file": os.path.basename(pck_path), "reason": "invalid_file_count"}]
            if stats is not None:
                stats["total_entries"] = stats.get("total_entries", 0) + file_count

            meta_entries = []
            for _ in range(file_count):
                path_len = struct.unpack("<I", f.read(4))[0]
                if path_len > 16384:
                    raise ValueError('invalid PCK path length')
                raw_path = f.read(path_len).rstrip(b"\x00").decode("utf-8", errors="replace")
                offset, size = struct.unpack("<QQ", f.read(16))
                f.read(16)  # md5
                eflags = struct.unpack("<I", f.read(4))[0] if pack_ver >= 2 else 0
                norm_path = raw_path.replace("\\", "/")
                low_path = norm_path.lower()
                if stats is not None and low_path.endswith(_COMPILED_BIN_EXTS):
                    stats["compiled_binary_entries"] = stats.get("compiled_binary_entries", 0) + 1
                if low_path.endswith((*_TEXT_EXTS, '.gdc')):
                    if eflags & 1:  # encrypted file
                        failed.append({"file": norm_path, "reason": "encrypted_entry"})
                        continue
                    if size <= _MAX_ENTRY_BYTES and len(meta_entries) < _MAX_PCK_ENTRIES:
                        meta_entries.append((norm_path, file_base + offset, size))
                    else:
                        failed.append(dict(file=norm_path, reason='size_limit' if size > _MAX_ENTRY_BYTES else 'count_limit'))

            budget = _MAX_PCK_READ
            for norm_path, abs_off, size in meta_entries:
                if size > budget:
                    failed.append(dict(file=norm_path, reason='pck_read_limit'))
                    continue
                if abs_off + size > os.fstat(f.fileno()).st_size:
                    failed.append(dict(file=norm_path, reason='truncated_entry'))
                    continue
                f.seek(abs_off)
                out.append((norm_path, f.read(size)))
                budget -= size
    except Exception as exc:
        failed.append({"file": os.path.basename(pck_path), "reason": str(exc)[:160]})
    return out, failed


def _extract_text_from_content(rel_path: str, content: str) -> list[tuple[str, str]]:
    """根据文件扩展名提取 (type, text) 列表。"""
    low = rel_path.lower()
    found: list[tuple[str, str]] = []
    if low.endswith(".po"):
        for line in content.splitlines():
            m = _RE_PO_MSGID.match(line)
            if m:
                val = _unescape(m.group(1))
                if _is_meaningful(val):
                    found.append(("godot_po", val))
    elif low.endswith(".csv"):
        for row in csv_rows(content):
            cells = row[1:] if len(row) >= 2 else row
            for cell in cells:
                if _is_meaningful(cell):
                    found.append(("godot_csv", cell.strip()))
    elif low.endswith((".tscn", ".tres")):
        for m in _RE_TSCN_PROP.finditer(content):
            val = _unescape(m.group(1))
            if _is_meaningful(val) or re.fullmatch(r'[A-Za-z]{2,80}', val):
                found.append(("godot_scene", val))
    elif low.endswith(".gd"):
        for m in _RE_GD_TR.finditer(content):
            val = _unescape(m.group(2))
            if _is_meaningful(val):
                found.append(("godot_gd", val))
    return found


class GodotAdapter(EngineAdapter):
    name = "godot"
    display_name = "Godot Engine"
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
        if os.path.isfile(os.path.join(p, "project.godot")):
            return True
        try:
            for fn in os.listdir(p):
                low = fn.lower()
                if low.endswith((".pck", ".exe")):
                    full = os.path.join(p, fn)
                    if os.path.isfile(full) and _has_pck_magic(full):
                        return True
        except OSError:
            return False
        return False

    def _extract(self, proj, game_dir, progress_cb, stop_event):
        root = os.path.abspath(game_dir)
        ui_items: list[dict] = []
        scenes = []
        compiled = CompiledScripts()
        seen_files: set[str] = set()
        failed: list[dict] = []
        pck_files = 0
        pck_entries_read = 0
        sealed = False
        pck_stats: dict = {"total_entries": 0, "compiled_binary_entries": 0, "pack_ver": 0, "godot_version": ""}

        def _ingest(rel: str, text: str):
            low = rel.lower()
            if low.endswith('.tres') and 'script_class="DialogueResource"' in text[:256]:
                entries = dialogue_resource(rel, text)
                if entries:
                    scenes.append(dict(scene_id=rel, file=rel, label=rel, entries=entries, count=len(entries)))
                    return
            if low.endswith('.csv'):
                entries = localized_csv(rel, text)
                if entries is not None:
                    if entries and entries[0]['kind'] == 'dialogue':
                        scenes.append(dict(scene_id=rel, file=rel, label=rel, entries=entries, count=len(entries)))
                    else:
                        ui_items.extend(entries)
                    return
            if low.endswith('.dtl'):
                entries = []
                for line, raw in enumerate(text.splitlines(), 1):
                    value = _RE_DTL_ID_TAIL.sub('', raw.strip()).strip()
                    prompt = re.match(r'\[text_input\b.*?\btext="((?:\\.|[^"\\])+)"', value)
                    if prompt:
                        ui_items.append(dict(id=f'{rel}:{line}', file=rel, line=line, type='godot_dtl',
                                             kind='ui', text=_unescape(prompt[1]), dst=''))
                    if not value or value.startswith(('#', '[', 'join ', 'leave ', 'jump ', 'call ', 'set ', 'if ', 'else', 'elif')):
                        continue
                    speaker = None
                    if value.startswith('- '):
                        kind, value = 'choice', value[2:].strip()
                    elif ':' in value and not value.startswith('"'):
                        speaker, value = map(str.strip, value.split(':', 1))
                        kind = 'dialogue'
                    else:
                        kind = 'narration'
                    if _is_meaningful(value) or re.fullmatch(r'[一-龥ぁ-ヺ]', value):
                        entries.append(dict(id=f'{rel}:{line}', line=line, type=kind, text=value, speaker=speaker, dst=''))
                if entries:
                    scenes.append(dict(scene_id=rel, file=rel, label=rel, entries=entries, count=len(entries)))
                return
            for idx, (kind, val) in enumerate(_extract_text_from_content(rel, text), 1):
                ui_items.append(dict(id=f'{rel}:{idx}', file=rel, type=kind, text=val, dst=''))

        def read_resource(rel, raw):
            try:
                if rel.lower().endswith('.gdc'):
                    ui_items.extend(compiled.ingest(rel, raw))
                else:
                    _ingest(rel, raw.decode('utf-8-sig', errors='replace'))
            except (ValueError, ImportError, struct.error, OverflowError) as exc:
                failed.append(dict(file=rel, reason=str(exc)[:160]))
                return False
            return True

        # 1. 先扫散落明文文件（开发态或已解包目录）
        for r, dirs, files in os.walk(root):
            dirs[:] = sorted(d for d in dirs if d not in _SKIP_DIRS)
            for fn in sorted(files):
                if fn.lower().endswith(".translation"):
                    sealed = True
                if not fn.lower().endswith((*_TEXT_EXTS, '.gdc')):
                    continue
                fp = os.path.join(r, fn)
                rel = os.path.relpath(fp, root).replace("\\", "/")
                try:
                    if os.path.getsize(fp) > _MAX_ENTRY_BYTES:
                        failed.append(dict(file=rel, reason='size_limit'))
                        continue
                    with open(fp, 'rb') as f:
                        content = f.read()
                    if fn.lower().endswith('.gdc'):
                        pck_stats['compiled_binary_entries'] += 1
                    seen_files.add(rel.lower())
                    read_resource(rel, content)
                except OSError as exc:
                    failed.append({"file": rel, "reason": str(exc)[:160]})

        # 2. 再扫根目录 .pck 归档与内嵌 PCK 的 .exe（不覆盖已有散落文件）
        for fn in sorted(os.listdir(root)):
            low = fn.lower()
            if not low.endswith((".pck", ".exe")):
                continue
            pck_full = os.path.join(root, fn)
            if not os.path.isfile(pck_full) or not _has_pck_magic(pck_full):
                continue
            pck_files += 1
            entries, pck_failed = _read_pck_entries(pck_full, stats=pck_stats)
            sealed |= bool(pck_failed)
            failed.extend(pck_failed)
            for rel, raw in entries:
                norm_rel = rel.removeprefix("res://")
                if norm_rel.lower() in seen_files:
                    continue
                seen_files.add(norm_rel.lower())
                if read_resource(norm_rel, raw):
                    pck_entries_read += 1

        ui_items.extend(compiled.entries())
        pck_stats['gdc_read'] = compiled.read
        save_json(proj.glossary_path, load_json(proj.glossary_path, []))
        save_json(proj.contexts_path, {
            "engine": "Godot",
            "total_scenes": len(scenes),
            "stats": {"ui_text": len(ui_items), "pck_files": pck_files, "pck_entries_read": pck_entries_read},
            "scenes": scenes,
        })
        save_json(proj.ui_path, {"count": len(ui_items), "items": ui_items})
        binary_count = pck_stats["compiled_binary_entries"]
        binary_count -= compiled.read
        sealed |= bool(binary_count or (pck_files and not scenes and not ui_items))
        save_json(proj.audit_path, {
            "missed_count": None, "failed_files": failed, "samples": failed[:50],
            "audit_note": "已检查可读取的明文和支持的 GDC 资源，无法核定未提取句数",
            "gaps": ([dict(kind="unparsed_segment", reason="二进制编译资源未解析", count=binary_count)]
                     if binary_count else []),
            "scan": {**pck_stats, "read": len(seen_files), "skipped": len(failed), "sealed": sealed},
        })
        ret = {
            "sealed": sealed,
            "ui_items": len(ui_items),
            "pck_files": pck_files,
            "pck_entries_read": pck_entries_read,
            "pck_total_entries": pck_stats["total_entries"],
            "compiled_binary_entries": pck_stats["compiled_binary_entries"],
            "godot_version": pck_stats["godot_version"],
            "failed_count": len(failed),
        }
        if not ui_items and not scenes:
            if failed and not (pck_files and binary_count):
                sample_reason = _humanize_godot_reason(failed[0].get("reason", ""))
                ret["reason"] = f"共 {len(failed)} 个文件或封包读取失败（示例：{sample_reason}）"
            elif pck_files > 0 and pck_stats["compiled_binary_entries"] > 0:
                gv = pck_stats["godot_version"] or "4.x"
                pv = pck_stats["pack_ver"]
                ret["reason"] = (
                    f"已解析 Godot {gv} 封包（PCK v{pv}，共 {pck_stats['total_entries']} 个资源，含 "
                    f"{pck_stats['compiled_binary_entries']} 个二进制编译资源 .scn/.res/.gdc/.translation），"
                    "未在支持的资源中发现可提取的对白"
                )
            elif pck_files > 0 and pck_stats["total_entries"] > 0:
                gv = pck_stats["godot_version"] or "4.x"
                ret["reason"] = (
                    f"已解析 Godot {gv} 封包（共 {pck_stats['total_entries']} 个资源），"
                    "但未发现可读明文文本（.po/.csv/.tscn/.tres/.gd/.dtl）"
                )
            elif pck_files > 0 and pck_entries_read == 0:
                ret["reason"] = "检测到 .pck 封包但未读出明文文本，可能为加密封包或暂不支持的 PCK 版本"
            else:
                ret["reason"] = "未在散件或 .pck 封包中发现可读文本资源（.po/.csv/.tscn/.tres/.gd/.dtl）"
        if sealed:
            reason = ret.get("reason", "部分 Godot 编译资源尚未解析。")
            ret["reason"] = "封包内中文情况未知。" + reason
        return ret

    def install_hook(self, proj, game_dir: str, capture_missed: bool = True, **kw) -> dict:
        return {"skipped": True, "reason": "Godot 适配器当前专注离线提取，后续支持 override .pck 挂载"}

    def uninstall_hook(self, proj, game_dir: str) -> dict:
        return {"removed": [], "skipped": True}

    def export_mtool(self, proj, out_path: str = None, template_path: str = None, include_empty: bool = False) -> dict:
        return {"skipped": True, "total": 0, "translated": 0, "missing": 0}
