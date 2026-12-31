"""Ren'Py .rpa 归档直读与 .rpyc 安全 AST 文本提取器（只读不修改游戏目录，零第三方依赖）。"""
import io
import os
import pickle
import re
import struct
import zlib
from collections import OrderedDict, defaultdict

from adapters.base import is_numeric_choice
from adapters.renpy.extractor import SKIP_DIRS, is_meaningful, parse_quoted_prefix, spoken_name, unescape_renpy
from .compiled_cast import compiled_cast, label_name
from .python_text import compiled_phone_call, compiled_phone_messages


class _DummyNode:
    """安全占位 AST 节点：仅接收 pickle 状态，绝不执行任意代码。"""
    def __init__(self, *args, **kwargs):
        self._args = args
        self.__dict__.update(kwargs)

    def __setstate__(self, state):
        if isinstance(state, dict):
            self.__dict__.update(state)
        elif isinstance(state, tuple):
            # PyCode can store (version, source, location, mode, ...) instead of a dict.
            if getattr(self, '_renpy_type', '') == 'renpy.ast.PyCode':
                fields = state[1:] if state and isinstance(state[0], int) else state
                if (len(fields) >= 3 and isinstance(fields[0], str) and isinstance(fields[1], tuple)
                        and fields[2] in ('eval', 'exec', 'hide')):
                    self.source = fields[0]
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


class _RevertableDict(dict):
    """Older pickles restore instance attributes as well as mapping entries."""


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
            return _RevertableDict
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


def _inflate(data, limit=64 << 20):
    reader = zlib.decompressobj()
    raw = reader.decompress(data, limit + 1)
    if len(raw) > limit or not reader.eof:
        raise ValueError('压缩数据不完整或超出读取上限')
    return raw


def _index(stream):
    header = stream.readline(256).decode('ascii', errors='ignore').strip()
    parsed = _parse_rpa_header(header)
    if not parsed:
        raise ValueError('不支持的归档版本')
    offset, key = parsed
    stream.seek(offset)
    index = _safe_loads_rpa_index(_inflate(stream.read(16 << 20), 32 << 20))
    if not isinstance(index, dict) or len(index) > 100000:
        raise ValueError('归档索引无效或超过十万项')
    return index, key


def _member(stream, entries, key, limit):
    buf = bytearray()
    for item in entries:
        off, length = item[0] ^ key, item[1] ^ key
        prefix = item[2] if len(item) > 2 else b''
        if isinstance(prefix, str):
            prefix = prefix.encode('latin1')
        if not len(prefix) <= length <= limit - len(buf):
            raise ValueError('成员长度无效或超出读取上限')
        stream.seek(off)
        chunk = stream.read(length - len(prefix))
        if len(chunk) + len(prefix) != length:
            raise ValueError('成员截断')
        buf.extend(prefix)
        buf.extend(chunk)
    return bytes(buf)


def read_rpa_archive(rpa_path, issues=None, budget=128 << 20, *, translations_only=False):
    from .localization import is_translation_path
    out = []
    if issues is None:
        issues = []
    try:
        with open(rpa_path, 'rb') as stream:
            index, key = _index(stream)
            for name, entries in index.items():
                rel = os.fsdecode(name).replace('\\', '/')
                if not rel.lower().endswith(('.rpy', '.rpyc')):
                    continue
                parts = rel.lower().split('/')[:-1]
                if translations_only:
                    if not is_translation_path(rel):
                        continue
                    parts = parts[1:]
                if any(part in SKIP_DIRS or part in ('', '..', '.') for part in parts):
                    continue
                if os.path.basename(rel).lower().startswith('00_nexttrans'):
                    continue
                try:
                    if len(out) >= 10000 or budget <= 0:
                        issues.append(dict(file=rel, reason='归档脚本数量或总字节超限'))
                        break
                    data = _member(stream, entries, key, min(budget, 16 << 20))
                    budget -= len(data)
                    out.append((rel, data))
                except (OSError, ValueError, TypeError, IndexError) as exc:
                    issues.append(dict(file=rel, reason=str(exc)[:120]))
    except Exception as exc:
        issues.append(dict(file=os.path.basename(rpa_path), stage='rpa_read', reason=str(exc)[:120]))
    return out


def _decompress_rpyc(raw, slot_number=1):
    if raw.startswith(b"RENPY RPC2"):
        pos = 10
        while pos + 12 <= len(raw):
            slot, start, length = struct.unpack("<III", raw[pos:pos + 12])
            pos += 12
            if slot == 0:
                break
            if slot == slot_number:
                return _inflate(raw[start:start + length])
        return b""
    if slot_number != 1:
        return b""
    try:
        return _inflate(raw)
    except Exception:
        return b""


def _unpickle_rpyc_stmts(raw, slot_number=1):
    try:
        data = _decompress_rpyc(raw, slot_number)
    except (zlib.error, ValueError):
        return []
    if not data:
        return []
    try:
        obj = _SafeRenPyUnpickler(io.BytesIO(data), encoding="utf-8", errors="replace").load()
    except Exception:
        return []
    if isinstance(obj, tuple) and len(obj) == 2 and isinstance(obj[1], list):
        return obj[1]
    return obj if isinstance(obj, list) else []


RE_PY_STR_CALL = re.compile(r'\b(?:renpy\.notify|Notify|renpy\.input|_)\s*\(\s*([\'"])((?:\\.|(?!\1).)*)\1')


def _walk_ast(stmts, rel_path, state):
    for node in stmts or []:
        if not isinstance(node, _DummyNode):
            continue
        tname = getattr(node, "_renpy_type", "")
        short = tname.rsplit(".", 1)[-1]
        ln = getattr(node, "linenumber", 0) or 0

        if short == "Label":
            nm = label_name(node)
            if isinstance(nm, str) and nm.startswith('_call_') and not getattr(node, 'block', None):
                continue  # Generated return address inside an enclosing label.
            if isinstance(nm, str) and nm:
                state["scene"] = nm
                state["explicit_labels"].add((rel_path, nm))
            _walk_ast(getattr(node, "block", None), rel_path, state)
        elif short in ("Say", "TranslateSay"):
            if short == 'TranslateSay' and getattr(node, 'language', None):
                continue
            what = getattr(node, "what", "")
            who = getattr(node, "who", None)
            if isinstance(what, str) and (is_meaningful(what) or (who and spoken_name(what))):
                who_s = who.strip() if isinstance(who, str) else ""
                literal = parse_quoted_prefix(who_s)
                character = {}
                if literal and not literal[1] and not re.search(r'[\[\]{}]', literal[0]):
                    sp_var, sp_name = "", literal[0]
                else:
                    sp_var = who_s
                    canonical = state.get("resolved_aliases", {}).get(sp_var, sp_var)
                    character = state["chars"].get(canonical, {})
                    sp_name = character.get("name")
                kind = "dialogue" if who_s else "narration"
                if who_s in ("extend", "centered") and not character:
                    kind = who_s
                    sp_var = ""
                sc = state["scene"]
                entry = {
                    "id": f"{rel_path}:{ln}",
                    "type": kind,
                    "line": ln, "branch": state["branch"],
                    "speaker_var": sp_var,
                    "speaker_raw": who_s if kind in ('centered', 'extend') else sp_var,
                    "speaker": sp_name,
                    "text": what,
                }
                if 'context_speaker' in character:
                    entry['context_speaker'] = character['context_speaker']
                if id(node) in state.get('positions', {}):
                    position = state['positions'][id(node)]
                    if position is None:
                        entry.update(type='narration', context_speaker='未知人物')
                    else:
                        target, name, context = position
                        entry.update(_cast_target=target, speaker=name, context_speaker=context)
                state["scenes"][(rel_path, sc)].append(entry)
                state["stats"][entry["type"]] += 1
        elif short == "Menu":
            items = getattr(node, "items", None) or []
            sc = state["scene"]
            key = (rel_path, sc)
            for idx, item in enumerate(items):
                if not isinstance(item, tuple) or len(item) < 3:
                    continue
                cap, _, blk = item[0], item[1], item[2]
                choice_id = f"{rel_path}:{ln}:m{idx}"
                if isinstance(cap, str) and is_numeric_choice(cap):
                    before = len(state["scenes"][key])
                    state["literal_choices"][key].append(dict(id=choice_id, text=cap, node=ln, before=before))
                elif isinstance(cap, str) and is_meaningful(cap):
                    state["scenes"][key].append({
                        "id": choice_id, "choice_group": ln,
                        "type": "menu_choice",
                        "line": ln, "branch": state["branch"],
                        "speaker_var": "",
                        "speaker": "",
                        "text": cap,
                    })
                    state["stats"]["menu_choice"] += 1
                if blk:
                    old_br = state["branch"]
                    # Identical captions can lead to distinct branches, including nested menus.
                    branch = f"menu:{ln}:{idx}"
                    if isinstance(cap, str) and is_meaningful(cap):
                        branch += f" {cap[:28]}"
                    state["branch"] = f"{old_br} | {branch}" if old_br else branch
                    _walk_ast(blk, rel_path, state)
                    state["branch"] = old_br
                    state["scene"] = sc
        elif short == "If":
            for entry in getattr(node, "entries", None) or []:
                if isinstance(entry, tuple) and len(entry) >= 2:
                    _walk_ast(entry[1], rel_path, state)
        elif short in ("While", "Init", "Translate", "Python", "EarlyPython", "Call"):
            if short == 'Translate' and getattr(node, 'language', None):
                continue
            blk = getattr(node, "block", None)
            if isinstance(blk, list):
                _walk_ast(blk, rel_path, state)
            code = compiled_phone_call(node) if short == 'Call' else getattr(node, 'code', None)
            src = code if isinstance(code, str) else getattr(code, 'source', '')
            if isinstance(src, str) and src:
                messages = set()
                for index, (offset, txt) in enumerate(compiled_phone_messages(src)):
                    if is_meaningful(txt):
                        messages.add((offset, txt))
                        state['ui'].append(dict(id=f'{rel_path}:{ln + offset}:sms{index}', file=rel_path,
                                                line=ln + offset, type='message', text=txt))
                        state['stats']['ui'] += 1
                for m in RE_PY_STR_CALL.finditer(src):
                    txt = unescape_renpy(m.group(2))
                    if (not messages or (src.count('\n', 0, m.start()), txt) not in messages) and is_meaningful(txt):
                        state["ui"].append({"id": f"{rel_path}:{ln}:py", "file": rel_path, "type": "ui", "text": txt})
                        state["stats"]["ui"] += 1
        elif short == "TranslateString":
            if getattr(node, 'language', None):
                continue
            old_txt = getattr(node, "old", "")
            if isinstance(old_txt, str) and is_meaningful(old_txt):
                state["ui"].append({"id": f"{rel_path}:{ln}:ts", "file": rel_path, "type": "ui_ts", "text": old_txt})
                state["stats"]["ui"] += 1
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
    from .script_index import TranslationTable, script_index
    _, blobs, failed_files = script_index(game_dir)
    translations = TranslationTable(game_dir)
    failed_files.extend(issue for issue in translations.issues if issue.get('stage') != 'rpa_read')
    rpyc_blobs = {k: v for k, v in blobs.items() if k[:-5].lower() not in skip_stems}
    result = parse_compiled(rpyc_blobs, existing_glossary, failed_files, translations=translations, embedded=True)
    result['audit']['tl_imported'] = translations.apply({}, result)
    return result


def parse_compiled(rpyc_blobs, existing_glossary, failed_files, *, candidates=None, translations=None, embedded=False):
    state = {
        "scene": "global",
        "branch": "",
        "chars": {},
        "scenes": defaultdict(list),
        "literal_choices": defaultdict(list),
        "explicit_labels": set(),
        "ui": [],
        "stats": defaultdict(int),
    }

    # 第一遍：先收角色定义（Define）
    parsed_files = []
    for rel in sorted(rpyc_blobs):
        stmts = _unpickle_rpyc_stmts(rpyc_blobs[rel]) or _unpickle_rpyc_stmts(rpyc_blobs[rel], 2)
        if stmts:
            parsed_files.append((rel, stmts))
            if translations and embedded:
                translations.embedded(rel, stmts)
        else:
            failed_files.append({"file": rel, "stage": "unpickle", "reason": "empty_or_unreadable_rpyc"})

    state['positions'] = {}
    state['chars'], state['resolved_aliases'] = compiled_cast(parsed_files, state['positions'], candidates)
    # 第二遍：提取剧情对话、选项与 UI
    for rel, stmts in parsed_files:
        if translations and translations.needs_identifiers:
            translations.index_originals(rel, stmts, rpyc_blobs[rel])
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

    scenes = [dict(scene_id=f'{rel}::{sid}', file=rel, label=sid, label_explicit=(rel, sid) in state['explicit_labels'],
                   count=len(ents), entries=ents, literal_choices=state['literal_choices'].get((rel, sid), []))
              for (rel, sid), ents in state["scenes"].items() if ents or (rel, sid) in state['literal_choices']]
    return {
        "glossary": glossary,
        "contexts": {"total_scenes": len(scenes), "stats": dict(state["stats"]), "scenes": scenes},
        "ui": {"count": len(state["ui"]), "items": state["ui"]},
        "audit": {"missed_count": len(failed_files), "missed": failed_files, "failed_files": failed_files, "source": "rpyc_rpa"},
        "rpyc_files": len(parsed_files),
    }


IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp")


def list_rpa_images(rpa_path, *, with_sizes=False):
    """只读列出 .rpa 归档中的图片路径列表（不解压文件内容，速度极快）。"""
    out = []
    try:
        with open(rpa_path, "rb") as f:
            index, key = _index(f)
            for rel in index.keys():
                rel_s = rel.decode("utf-8", "ignore") if isinstance(rel, bytes) else str(rel)
                if rel_s.lower().endswith(IMG_EXTS):
                    name = rel_s.replace(chr(92), '/')
                    if with_sizes:
                        length = sum(item[1] ^ key for item in index[rel])
                        out.append((name, length))
                    else:
                        out.append(name)
    except Exception:
        pass
    return sorted(out)


def read_rpa_member(rpa_path, target_rel, *, limit=32 * 1024 * 1024):
    """从 .rpa 归档中按相对路径只读提取单个成员字节。"""
    target_norm = target_rel.replace("\\", "/")
    try:
        with open(rpa_path, "rb") as f:
            index, key = _index(f)
            for rel, entries in index.items():
                if os.fsdecode(rel).replace('\\', '/') == target_norm:
                    return _member(f, entries, key, limit)
    except Exception:
        return None
    return None
