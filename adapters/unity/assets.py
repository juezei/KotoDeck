"""Offline Unity localization scan. Plain tables work even if the binary reader is unavailable."""
import json
import os
from pathlib import Path
import re

from core.library.text_evidence import classify_text
from .languages import SURROGATE as _RE_SURROGATE
from .raw_string_table import read_raw_string_table
from .tables import Tables

_MAX_GENERIC_FILES = 80
_MAX_GENERIC_ITEMS = 20000
_MAX_TEXT_BYTES = 16 << 20
_PLAIN = ('.json', '.csv', '.tsv')
_PRIORITY = re.compile(r'locali[sz]|string[-_ ]?table|nani[-_]|s\.event|dialog|language|简体|繁體|zh[-_]', re.I)
_UNITY_SKIP_ASSET_PREFIXES = ("linebreaking",)
_RE_UNITY_CODE_ID = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\-/]*$")
_RE_UNITY_EXT = re.compile(r"\.(?:png|jpg|jpeg|webp|ogg|mp3|wav|mp4|webm|shader|cginc|hlsl|dll|exe|prefab|mat|asset)$", re.I)
_RE_UNITY_WORDS = re.compile(r"[A-Za-z]{2,}\s+[A-Za-z]{2,}")
_RE_UNITY_CJK_KANA = re.compile(r"[\u3040-\u30ff\uac00-\ud7af\u4e00-\u9fff]")


def _is_meaningful_unity_text(s: str) -> bool:
    if not isinstance(s, str) or _RE_SURROGATE.search(s):
        return False
    t = s.strip()
    if len(t) < 2 or len(t) > 500:
        return False
    if t.startswith(("#", "/", "./", "http://", "https://", "Assets/", "Shader ", "SubShader", "CGPROGRAM")):
        return False
    if _RE_UNITY_EXT.search(t) or _RE_UNITY_CODE_ID.match(t):
        return False
    if re.fullmatch(r"[\d\s\W_]+", t):
        return False
    return bool(_RE_UNITY_WORDS.search(t) or _RE_UNITY_CJK_KANA.search(t))


def _iter_json_strings(obj, out: list, path=(), speaker=None):
    if isinstance(obj, str):
        if _is_meaningful_unity_text(obj):
            key = next((part.casefold() for part in reversed(path) if isinstance(part, str)), '')
            out.append(dict(text=obj.strip(), node=path, **classify_text(obj, key=key, speaker=speaker)))
    elif isinstance(obj, dict):
        name = obj.get('speaker')
        speaker = name.strip() if isinstance(name, str) and not _RE_SURROGATE.search(name) else None
        for key, value in obj.items():
            if not _RE_SURROGATE.search(key):
                _iter_json_strings(value, out, (*path, key), speaker)
    elif isinstance(obj, list):
        for index, it in enumerate(obj):
            _iter_json_strings(it, out, (*path, index), speaker)


def _extract_strings_from_text_asset(raw_text: str) -> list[dict]:
    if not raw_text:
        return []
    stripped = raw_text.lstrip()
    if stripped.startswith(("{", "[")):
        try:
            data = json.loads(raw_text)
            found = []
            _iter_json_strings(data, found)
            return found
        except Exception:
            pass
    found = []
    for line_no, line in enumerate(raw_text.splitlines(), 1):
        s = line.strip()
        if not s or s.startswith(("//", "#", ";", "/*", "*/")):
            continue
        if _is_meaningful_unity_text(s):
            found.append(dict(text=s, line=line_no, **classify_text(s)))
    return found


def _targets(root):
    streams = []
    binary, plain = [], []
    for folder in sorted(Path(root).iterdir()):
        if not folder.is_dir():
            continue
        if folder.name.lower().endswith('_data'):
            for path in sorted(folder.iterdir()):
                if re.fullmatch(r'(resources\.assets|sharedassets.*\.assets|level\d+|data\.unity3d)', path.name, re.I):
                    binary.append(path)
            streams.append(folder / 'StreamingAssets')
        elif folder.name.lower() in ('streamingassets', 'localizedata', 'loc', 'localization'):
            streams.append(folder)
    for stream in streams:
        for folder, dirs, names in os.walk(stream):
            dirs.sort()
            for name in sorted(names):
                path = Path(folder, name)
                if name.lower().endswith(('.bundle', '.ab', '.unity3d', '.assets')):
                    binary.append(path)
                elif name.lower().endswith(_PLAIN) and not (
                    path.parent.name.lower() == 'aa' and name.lower() in ('catalog.json', 'settings.json')
                ):
                    plain.append(path)
    priority, generic = [], []
    for path in binary:
        if path.name.lower() == 'resources.assets' or _PRIORITY.search(path.relative_to(root).as_posix()):
            priority.append(path)
        else:
            generic.append(path)
    return plain, priority, generic


def _plain(tables, path, rel, scan):
    if path.stat().st_size > _MAX_TEXT_BYTES:
        scan['oversized'] += 1
        scan['skipped'].append(rel)
        return
    data = path.read_bytes()
    encoding = 'utf-16' if data.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig'
    tables.document(data.decode(encoding), rel, path.stem)
    scan['plain_read'] += 1


def _text_asset(obj, tables, rel, scan, fallback):
    data = obj.read()
    name = str(getattr(data, 'm_Name', None) or getattr(data, 'name', None) or 'TextAsset')
    if _RE_SURROGATE.search(name):
        name = f"TextAsset {getattr(obj, 'path_id', scan['text_assets'])}"
    if name.strip().lower().startswith(_UNITY_SKIP_ASSET_PREFIXES):
        return
    raw = getattr(data, 'm_Script', None)
    if raw is None:
        raw = getattr(data, 'script', '')
    if isinstance(raw, str):
        raw = raw.encode('utf-8', errors='surrogatepass')
    if not isinstance(raw, (bytes, bytearray)):
        return
    if len(raw) > _MAX_TEXT_BYTES:
        scan['oversized'] += 1
        scan['skipped'].append(name)
        return
    if b'\x00' in raw and not raw.startswith((b'\xff\xfe', b'\xfe\xff')):
        return
    encoding = 'utf-16' if raw.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig'
    text = raw.decode(encoding, errors='surrogateescape')
    scan['text_assets'] += 1
    if tables.document(text, rel, name, embedded=True):
        return
    # Keep legacy positions, including repeated lines. This cap never cuts a paired table.
    if len(fallback) >= _MAX_GENERIC_ITEMS:
        scan['item_limit'] = True
        return
    for row in _extract_strings_from_text_asset(text):
        if len(fallback) >= _MAX_GENERIC_ITEMS:
            scan['item_limit'] = True
            break
        fallback.append(dict(file=rel, asset=name, dst='', **row))


def _binary(env, rel, tables, scan, fallback, stop_event):
    bad_components = 0
    for obj in getattr(env, 'objects', ()):
        if stop_event and stop_event.is_set():
            return
        kind = getattr(getattr(obj, 'type', None), 'name', '')
        try:
            if kind == 'TextAsset':
                _text_asset(obj, tables, rel, scan, fallback)
            elif kind == 'MonoBehaviour':
                try:
                    tree = obj.read_typetree()
                except Exception:
                    try:
                        tree = read_raw_string_table(obj, rel)
                    except ValueError as exc:
                        raise ValueError(f'StringTable raw data: {exc}') from exc
                    if tree is None:
                        raise
                    if tables.string_table(tree, rel):
                        scan['raw_string_tables'] += 1
                else:
                    tables.mono(tree, rel)
        except Exception as exc:
            if kind == 'MonoBehaviour':
                # Stripped component schemas are common. Count once per file, not per component.
                bad_components += 1
                if bad_components > 1:
                    continue
            scan['failed_files'].append(dict(file=rel, stage=kind, reason=str(exc)))
    scan['unread_components'] += bad_components
    scan['read'] += 1


def _extract_unity_text_assets(root: str, ui_items: list, seen: set, *, unitypy_module=None, stop_event=None) -> dict:
    plain, priority, generic = _targets(root)
    targets = priority + generic[:_MAX_GENERIC_FILES]
    scan = dict(found=len(priority) + len(generic), read=0, plain_read=0, text_assets=0, oversized=0,
                limited=max(0, len(generic) - _MAX_GENERIC_FILES), item_limit=False,
                unread_components=0, raw_string_tables=0, failed=0, skipped=[], failed_files=[])
    if unitypy_module is None:
        try:
            import UnityPy as unitypy_module
        except Exception as exc:
            if targets:
                scan['failed_files'].append(dict(file='Unity', stage='dependency', reason=str(exc)))
            scan['limited'] += len(targets)
            targets = []
    tables = Tables()
    fallback = []
    for path in plain + targets:
        if stop_event and stop_event.is_set():
            break
        rel = path.relative_to(root).as_posix()
        try:
            if path.suffix.lower() in _PLAIN:
                _plain(tables, path, rel, scan)
            else:
                # UnityPy retains its input in a reference cycle. Own the handle so Windows releases it here.
                with path.open('rb') as stream:
                    _binary(unitypy_module.load(stream), rel, tables, scan, fallback, stop_event)
        except Exception as exc:
            scan['failed'] += 1
            scan['skipped'].append(rel)
            scan['failed_files'].append(dict(file=rel, reason=str(exc)))
    paired = tables.finish()
    scan['localized_items'] = len(paired)
    scan['skipped'] = scan['skipped'][:20]
    for idx, row in enumerate(paired + fallback, 1):
        seen.add(row['text'])
        ui_items.append(dict(id=f"{row['file']}::{row['asset']}:{idx}", type='unity_text_asset', **row))
    return dict(scan=scan, unitypy_available=unitypy_module is not None,
                text_assets_scanned=scan['text_assets'], text_asset_items=len(paired) + len(fallback))
