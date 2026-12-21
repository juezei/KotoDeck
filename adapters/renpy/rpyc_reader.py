"""Ren'Py .rpa 归档直读与 .rpyc 安全 AST 文本提取器（只读不修改游戏目录，零第三方依赖）。"""
import io
import os
import pickle
import re
import struct
import zlib
from collections import OrderedDict, defaultdict

from adapters.renpy.extractor import SKIP_DIRS, is_meaningful, unescape_renpy


class _DummyNode:
    """安全占位 AST 节点：仅接收 pickle 状态，绝不执行任意代码。"""
    def __init__(self, *args, **kwargs):
        self._args = args
        self.__dict__.update(kwargs)

    def __setstate__(self, state):
        if isinstance(state, dict):
            self.__dict__.update(state)
        elif isinstance(state, tuple):
            for part in state:
                if isinstance(part, dict):
                    self.__dict__.update(part)


class _PyExpr(str):
    """安全占位 Ren'Py PyExpr：继承 str 以便 AST 遍历直接按字符串处理。"""
    def __new__(cls, s, filename="", linenumber=0, *args, **kwargs):
        return str.__new__(cls, s)


_SAFE_BUILTINS = {
    "list": list,
    "dict": dict,
    "tuple": tuple,
    "str": str,
    "int": int,
    "float": float,
    "bool": bool,
    "set": set,
    "frozenset": frozenset,
    "slice": slice,
    "complex": complex,
    "bytearray": bytearray,
    "bytes": bytes,
}


class _SafeRenPyUnpickler(pickle.Unpickler):
    _NODE_CLASSES = {}

    def find_class(self, module, name):
        if module in ("builtins", "__builtin__") and name in _SAFE_BUILTINS:
            return _SAFE_BUILTINS[name]
        if module == "collections" and name == "defaultdict":
            return defaultdict
        if module == "collections" and name == "OrderedDict":
            return OrderedDict
        if name == "RevertableDict":
            return dict
        if name == "RevertableList":
            return list
        if name == "RevertableSet":
            return set
        if name == "PyExpr":
            return _PyExpr
        key = f"{module}.{name}"
        cls = self._NODE_CLASSES.get(key)
        if cls is None:
            cls = type(name, (_DummyNode,), {"_renpy_type": key})
            self._NODE_CLASSES[key] = cls
        return cls
class _SafeRpaIndexUnpickler(pickle.Unpickler):
    """只允许纯数据结构的 RPA 索引反序列化，阻止任意代码执行。"""
    def find_class(self, module, name):
        if module == "_codecs" and name == "encode":
            import codecs
            return codecs.encode
        if module in ("builtins", "__builtin__") and name in ("bytes", "bytearray", "set", "frozenset"):
            return {"bytes": bytes, "bytearray": bytearray, "set": set, "frozenset": frozenset}[name]
        raise pickle.UnpicklingError(f"forbidden class in RPA index: {module}.{name}")


def _safe_loads_rpa_index(data):
    return _SafeRpaIndexUnpickler(io.BytesIO(data), encoding="latin1").load()


def _parse_rpa_header(header: str):
    """解析 RPA-2.0 / RPA-3.0 / RPA-3.2 归档头，返回 (offset, key) 或 None。"""
    parts = (header or "").strip().split()
    if not parts:
        return None
    magic = parts[0]
    try:
        if magic in ("RPA-3.0", "RPA-3.2") and len(parts) >= 3:
            return int(parts[1], 16), int(parts[2], 16)
        if magic == "RPA-2.0" and len(parts) >= 2:
            return int(parts[1], 16), 0
    except ValueError:
        return None
    return None


def read_rpa_archive(rpa_path):
    """读取 .rpa 归档，按需产出 (rel_path, bytes)（仅返回 .rpy 与 .rpyc 文件）。"""
    out = []
    try:
        with open(rpa_path, "rb") as f:
            header = f.readline().decode("ascii", errors="ignore").strip()
            parsed = _parse_rpa_header(header)
            if not parsed:
                return out
            offset, key = parsed
            f.seek(offset)
            index = _safe_loads_rpa_index(zlib.decompress(f.read()))
            if not isinstance(index, dict):
                return out
            for rel, entries in index.items():
                rel_s = rel.decode("utf-8", "ignore") if isinstance(rel, bytes) else str(rel)
                low = rel_s.lower()
                if not (low.endswith(".rpy") or low.endswith(".rpyc")):
                    continue
                if any(seg in SKIP_DIRS for seg in rel_s.replace("\\", "/").split("/")[:-1]):
                    continue
                buf = bytearray()
                for item in entries:
                    off = item[0] ^ key
                    length = item[1] ^ key
                    prefix = item[2] if len(item) > 2 else b""
                    if isinstance(prefix, str):
                        prefix = prefix.encode("latin1")
                    if prefix:
                        buf.extend(prefix)
                    f.seek(off)
                    buf.extend(f.read(length - len(prefix)))
                out.append((rel_s.replace("\\", "/"), bytes(buf)))
    except Exception:
        pass
    return out


def _decompress_rpyc(raw):
    if raw.startswith(b"RENPY RPC2"):
        pos = 10
        while pos + 12 <= len(raw):
            slot, start, length = struct.unpack("<III", raw[pos:pos + 12])
            pos += 12
            if slot == 0:
                break
            if slot == 1:
                return zlib.decompress(raw[start:start + length])
        return b""
    try:
        return zlib.decompress(raw)
    except Exception:
        return b""


def _unpickle_rpyc_stmts(raw):
    data = _decompress_rpyc(raw)
    if not data:
        return []
    try:
        obj = _SafeRenPyUnpickler(io.BytesIO(data), encoding="utf-8", errors="replace").load()
    except Exception:
        return []
    if isinstance(obj, tuple) and len(obj) == 2 and isinstance(obj[1], list):
        return obj[1]
    return obj if isinstance(obj, list) else []


RE_PY_CHAR = re.compile(r'(?:Dynamic)?Character\s*\(\s*(?:_\(\s*)?([\'"])(.*?)\1')
RE_PY_STR_CALL = re.compile(r'\b(?:renpy\.notify|Notify|renpy\.input|_)\s*\(\s*([\'"])((?:\\.|(?!\1).)*)\1')


def _walk_ast(stmts, rel_path, state):
    for node in stmts or []:
        if not isinstance(node, _DummyNode):
            continue
        tname = getattr(node, "_renpy_type", "")
        short = tname.rsplit(".", 1)[-1]
        ln = getattr(node, "linenumber", 0) or 0

        if short == "Label":
            nm = getattr(node, "name", "")
            if isinstance(nm, str) and nm:
                state["scene"] = nm
            _walk_ast(getattr(node, "block", None), rel_path, state)
        elif short == "Say":
            what = getattr(node, "what", "")
            who = getattr(node, "who", None)
            if isinstance(what, str) and is_meaningful(what):
                who_s = who.strip() if isinstance(who, str) else ""
                if who_s.startswith('"') or who_s.startswith("'"):
                    sp_var, sp_name = "", who_s.strip("\"'")
                else:
                    sp_var = who_s.split()[0] if who_s else ""
                    sp_name = state["chars"].get(sp_var, {}).get("name", sp_var)
                sc = state["scene"]
                state["scenes"][sc].append({
                    "id": f"{rel_path}:{ln}",
                    "type": "dialogue",
                    "branch": state["branch"],
                    "speaker_var": sp_var,
                    "speaker": sp_name,
                    "text": what,
                })
                state["stats"]["dialogue"] += 1
        elif short == "Menu":
            items = getattr(node, "items", None) or []
            sc = state["scene"]
            for idx, item in enumerate(items):
                if not isinstance(item, tuple) or len(item) < 3:
                    continue
                cap, _, blk = item[0], item[1], item[2]
                if isinstance(cap, str) and is_meaningful(cap):
                    state["scenes"][sc].append({
                        "id": f"{rel_path}:{ln}:m{idx}",
                        "type": "menu_choice",
                        "branch": state["branch"],
                        "speaker_var": "",
                        "speaker": "",
                        "text": cap,
                    })
                    state["stats"]["menu_choice"] += 1
                if blk:
                    old_br = state["branch"]
                    state["branch"] = (cap[:28] if isinstance(cap, str) else "")
                    _walk_ast(blk, rel_path, state)
                    state["branch"] = old_br
        elif short == "If":
            for entry in getattr(node, "entries", None) or []:
                if isinstance(entry, tuple) and len(entry) >= 2:
                    _walk_ast(entry[1], rel_path, state)
        elif short in ("While", "Init", "Translate", "Python", "EarlyPython"):
            blk = getattr(node, "block", None)
            if isinstance(blk, list):
                _walk_ast(blk, rel_path, state)
            code = getattr(node, "code", None)
            src = getattr(code, "source", "") if isinstance(code, _DummyNode) else ""
            if isinstance(src, str) and src:
                for m in RE_PY_STR_CALL.finditer(src):
                    txt = unescape_renpy(m.group(2))
                    if is_meaningful(txt):
                        state["ui"].append({"id": f"{rel_path}:{ln}:py", "file": rel_path, "type": "ui", "text": txt})
                        state["stats"]["ui"] += 1
        elif short == "TranslateString":
            old_txt = getattr(node, "old", "")
            if isinstance(old_txt, str) and is_meaningful(old_txt):
                state["ui"].append({"id": f"{rel_path}:{ln}:ts", "file": rel_path, "type": "ui_ts", "text": old_txt})
                state["stats"]["ui"] += 1
        elif short in ("Define", "Default"):
            varname = getattr(node, "varname", "")
            code = getattr(node, "code", None)
            src = getattr(code, "source", "") if isinstance(code, _DummyNode) else ""
            if isinstance(varname, str) and isinstance(src, str):
                m = RE_PY_CHAR.search(src)
                if m:
                    state["chars"][varname] = {
                        "var": varname,
                        "name": unescape_renpy(m.group(2)),
                        "aliases": [],
                        "note": "",
                        "defined_at": f"{rel_path}:{ln}",
                    }
        elif short == "SLDisplayable":
            pos = getattr(node, "positional", None) or []
            for expr in pos:
                if isinstance(expr, str):
                    m = re.match(r'^\s*(?:_\(\s*)?([\'"])((?:\\.|(?!\1).)*)\1\s*\)?\s*$', expr)
                    if m:
                        txt = unescape_renpy(m.group(2))
                        if is_meaningful(txt):
                            state["ui"].append({"id": f"{rel_path}:{ln}:sl", "file": rel_path, "type": "ui", "text": txt})
                            state["stats"]["ui"] += 1
            for kw_item in getattr(node, "keyword", None) or []:
                if not isinstance(kw_item, (tuple, list)) or len(kw_item) < 2:
                    continue
                kname, expr = str(kw_item[0] or "").lower(), kw_item[1]
                if kname in ("tooltip", "prompt", "caption", "text", "alt") and isinstance(expr, str):
                    m = re.match(r'^\s*(?:_\(\s*)?([\'"])((?:\\.|(?!\1).)*)\1\s*\)?\s*$', expr)
                    if m:
                        txt = unescape_renpy(m.group(2))
                        if is_meaningful(txt):
                            state["ui"].append({"id": f"{rel_path}:{ln}:sl_{kname}", "file": rel_path, "type": "ui", "text": txt})
                            state["stats"]["ui"] += 1
            for attr in ("children", "block"):
                sub = getattr(node, attr, None)
                if isinstance(sub, list):
                    _walk_ast(sub, rel_path, state)
        else:
            # 兜底遍历任何带 block/children/screen 属性的节点
            for attr in ("block", "children"):
                blk = getattr(node, attr, None)
                if isinstance(blk, list):
                    _walk_ast(blk, rel_path, state)
            scr = getattr(node, "screen", None)
            if isinstance(scr, _DummyNode):
                _walk_ast([scr], rel_path, state)


def extract_from_rpyc_and_rpa(game_dir, existing_glossary=None, skip_stems=None):
    """直接从 game_dir 下的 .rpyc 文件及 .rpa 归档中提取剧情、选项、角色与 UI 文本。"""
    skip_stems = set(skip_stems or ())
    rpyc_blobs = {}  # rel_path -> bytes

    # 1. 先扫磁盘上的 .rpyc
    failed_files = []
    for root, dirs, files in os.walk(game_dir):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for fn in sorted(files):
            if fn.lower().endswith(".rpyc"):
                full = os.path.join(root, fn)
                rel = os.path.relpath(full, game_dir).replace("\\", "/")
                if os.path.basename(rel).startswith("00_nexttrans"):
                    continue
                if rel[:-5].lower() in skip_stems:
                    continue
                try:
                    with open(full, "rb") as _rf:
                        rpyc_blobs[rel] = _rf.read()
                except OSError as exc:
                    failed_files.append({"file": rel, "stage": "read", "reason": str(exc)[:160]})

    # 2. 再扫 .rpa 归档中的 .rpyc（不覆盖磁盘已有）
    for root, dirs, files in os.walk(game_dir):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for fn in sorted(files):
            if fn.lower().endswith(".rpa"):
                rpa_full = os.path.join(root, fn)
                rpa_rel = os.path.relpath(rpa_full, game_dir).replace("\\", "/")
                members = read_rpa_archive(rpa_full)
                if not members:
                    failed_files.append({"file": rpa_rel, "stage": "rpa_read", "reason": "empty_or_unsupported_archive"})
                    continue
                for rel, raw in members:
                    if rel.lower().endswith(".rpyc") and rel not in rpyc_blobs and rel[:-5].lower() not in skip_stems:
                        rpyc_blobs[rel] = raw

    state = {
        "scene": "global",
        "branch": "",
        "chars": {},
        "scenes": defaultdict(list),
        "ui": [],
        "stats": defaultdict(int),
    }

    # 第一遍：先收角色定义（Define）
    parsed_files = []
    for rel in sorted(rpyc_blobs):
        stmts = _unpickle_rpyc_stmts(rpyc_blobs[rel])
        if stmts:
            parsed_files.append((rel, stmts))
            for node in stmts:
                if isinstance(node, _DummyNode) and getattr(node, "_renpy_type", "").endswith(".Define"):
                    _walk_ast([node], rel, state)
                elif isinstance(node, _DummyNode) and getattr(node, "_renpy_type", "").endswith(".Init"):
                    for sub in getattr(node, "block", None) or []:
                        if isinstance(sub, _DummyNode) and getattr(sub, "_renpy_type", "").endswith(".Define"):
                            _walk_ast([sub], rel, state)
        else:
            failed_files.append({"file": rel, "stage": "unpickle", "reason": "empty_or_unreadable_rpyc"})

    # 第二遍：提取剧情对话、选项与 UI
    for rel, stmts in parsed_files:
        state["scene"] = os.path.splitext(os.path.basename(rel))[0]
        state["branch"] = ""
        _walk_ast(stmts, rel, state)

    old_map = {c.get("var", ""): c for c in (existing_glossary or []) if isinstance(c, dict)}
    glossary = []
    for var, ch in sorted(state["chars"].items()):
        old = old_map.get(var, {})
        glossary.append({
            "var": var,
            "name": ch["name"],
            "zh": old.get("zh", ""),
            "style": old.get("style", ""),
            "relations": old.get("relations", ""),
            "aliases": ch.get("aliases", []),
            "note": old.get("note") or ch.get("note", ""),
            "defined_at": ch.get("defined_at", ""),
        })

    scenes = [{"scene_id": sid, "count": len(ents), "entries": ents}
              for sid, ents in state["scenes"].items() if ents]
    return {
        "glossary": glossary,
        "contexts": {"total_scenes": len(scenes), "stats": dict(state["stats"]), "scenes": scenes},
        "ui": {"count": len(state["ui"]), "items": state["ui"]},
        "audit": {"missed_count": len(failed_files), "missed": failed_files, "failed_files": failed_files, "source": "rpyc_rpa"},
        "rpyc_files": len(parsed_files),
    }


IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp")


def list_rpa_images(rpa_path):
    """只读列出 .rpa 归档中的图片路径列表（不解压文件内容，速度极快）。"""
    out = []
    try:
        with open(rpa_path, "rb") as f:
            header = f.readline().decode("ascii", errors="ignore").strip()
            parsed = _parse_rpa_header(header)
            if not parsed:
                return out
            offset, _ = parsed
            f.seek(offset)
            index = _safe_loads_rpa_index(zlib.decompress(f.read()))
            if not isinstance(index, dict):
                return out
            for rel in index.keys():
                rel_s = rel.decode("utf-8", "ignore") if isinstance(rel, bytes) else str(rel)
                if rel_s.lower().endswith(IMG_EXTS):
                    out.append(rel_s.replace("\\", "/"))
    except Exception:
        pass
    return sorted(out)


def read_rpa_member(rpa_path, target_rel):
    """从 .rpa 归档中按相对路径只读提取单个成员字节。"""
    target_norm = target_rel.replace("\\", "/")
    try:
        with open(rpa_path, "rb") as f:
            header = f.readline().decode("ascii", errors="ignore").strip()
            parsed = _parse_rpa_header(header)
            if not parsed:
                return None
            offset, key = parsed
            f.seek(offset)
            index = _safe_loads_rpa_index(zlib.decompress(f.read()))
            if not isinstance(index, dict):
                return None
            for rel, entries in index.items():
                rel_s = (rel.decode("utf-8", "ignore") if isinstance(rel, bytes) else str(rel)).replace("\\", "/")
                if rel_s != target_norm:
                    continue
                buf = bytearray()
                for item in entries:
                    off = item[0] ^ key
                    length = item[1] ^ key
                    prefix = item[2] if len(item) > 2 else b""
                    if isinstance(prefix, str):
                        prefix = prefix.encode("latin1")
                    if prefix:
                        buf.extend(prefix)
                    f.seek(off)
                    buf.extend(f.read(length - len(prefix)))
                return bytes(buf)
    except Exception:
        return None
    return None
