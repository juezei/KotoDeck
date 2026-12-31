"""Read plain, indexed RPG Maker MV/MZ resources from NW.js containers."""
import json
import mmap
from pathlib import Path
import re
import struct

_MAX_RESOURCE = 64 << 20
_MAX_TOTAL = 256 << 20
_NAMES = {name + '.json' for name in ('Actors', 'Armors', 'Classes', 'CommonEvents', 'Enemies', 'Items',
                                       'MapInfos', 'Skills', 'States', 'System', 'Troops', 'Weapons')}
# Only accept stock database names, never paths supplied by a container.
_ENTRY = re.compile(rb'([\x03\x04])\x00{7}((?:[A-Za-z0-9_-]\x00){1,96}\.\x00j\x00s\x00(?:o\x00n\x00)?)\x00\x00\x02\x00\x00')
_SYSTEM_START = re.compile(rb'\{\s*"(?:advanced|airship)"\s*:')


def _directory(blob):
    entries = {}
    for match in _ENTRY.finditer(blob, 0, min(len(blob), 32 << 20)):
        name = match[2].decode('utf-16-le')
        if match[1] == b'\x04':
            if not name.lower().endswith('_data.js'):
                continue
        elif name != 'plugins.js' and name not in _NAMES and not re.fullmatch(r'Map\d{3,6}\.json', name):
            continue
        pos = match.end()
        if pos + 55 > len(blob):
            return {}
        size, = struct.unpack_from('<Q', blob, pos)
        offset, stored = struct.unpack_from('<QQ', blob, pos + 39)
        if not 0 < size == stored <= _MAX_RESOURCE or name in entries or len(entries) >= 4096:
            return {}
        entries[name] = offset, size
    return entries


def _payload(blob, entries):
    # The virtual directory stores payload-relative offsets. Verify the anchor
    # against the complete JSON and all ranges before exposing any resource.
    offset, length = entries['System.json']
    attempts = 0
    for match in _SYSTEM_START.finditer(blob, offset, offset + (32 << 20)):
        start = match.start()
        if blob[start + length - 1:start + length] not in (b'}', b'\n', b'\r', b' '):
            continue
        attempts += 1
        if attempts * length > _MAX_TOTAL:
            break
        try:
            system = json.loads(blob[start:start + length])
        except (ValueError, RecursionError):
            continue
        if isinstance(system, dict) and 'gameTitle' in system and 'terms' in system:
            return start - offset
    return None


def read_database(root, temporary):
    package = Path(root, 'package.json')
    executable = Path(root, 'Game.exe')
    if not package.is_file() or not executable.is_file() or package.stat().st_size > 1 << 20:
        return False
    try:
        manifest = json.loads(package.read_bytes())
    except (ValueError, RecursionError):
        return False
    if not isinstance(manifest, dict) or manifest.get('name') not in ('rmmz-game', 'rpgmv-game'):
        return False
    with executable.open('rb') as stream:
        if stream.read(2) != b'MZ':
            return False
        with mmap.mmap(stream.fileno(), 0, access=mmap.ACCESS_READ) as blob:
            if blob.find(b'.enigma1', 0, 65536) < 0:
                return False
            entries = _directory(blob)
            if not {'System.json', 'Actors.json', 'CommonEvents.json'} <= entries.keys():
                return False
            if sum(size for _, size in entries.values()) > _MAX_TOTAL:
                return False
            origin = _payload(blob, entries)
            if origin is None or any(origin + start + size > len(blob) for start, size in entries.values()):
                return False
            for name, (offset, size) in entries.items():
                start = origin + offset
                folder = Path(temporary, 'data' if name.endswith('.json') else 'js')
                if name.lower().endswith('_data.js'):
                    folder /= 'plugins'
                folder.mkdir(parents=True, exist_ok=True)
                (folder / name).write_bytes(blob[start:start + size])
    return True
