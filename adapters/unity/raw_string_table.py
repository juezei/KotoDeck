"""Bounded reader for Unity Localization StringTables with stripped type trees."""
import re
import struct
from pathlib import PurePosixPath

from .languages import locale, split_locale

_MAX_OBJECT = 16 << 20
_MAX_ENTRIES = 100_000
_MAX_STRING = 1 << 20
_MAX_METADATA = 256
_STRING_BUNDLE = re.compile(r'localization-string-tables-(.+?)_assets_all(?:_[a-f0-9]+)?\.bundle', re.IGNORECASE)
_ASSET_ADDRESS = re.compile(r'[a-f0-9]{32}(?:\[.*\])?', re.IGNORECASE | re.DOTALL)
_TERMINUS = ('Terminus', 'UnityEngine.DMAT', 'FAKE_ASM')


class _Reader:
    def __init__(self, data, endian):
        self.data = data
        self.endian = endian
        self.pos = 0

    @property
    def remaining(self):
        return len(self.data) - self.pos

    def take(self, size):
        if not 0 <= size <= self.remaining:
            raise ValueError('truncated field')
        start = self.pos
        self.pos += size
        return self.data[start:self.pos]

    def read(self, fmt):
        return struct.unpack(self.endian + fmt, self.take(struct.calcsize(self.endian + fmt)))

    def count(self, limit, min_size):
        count, = self.read('i')
        if not 0 <= count <= min(limit, self.remaining // min_size):
            raise ValueError('invalid array count')
        return count

    def string(self, limit):
        size = self.count(limit, 1)
        text = self.take(size).decode('utf-8')
        if '\0' in text or any(self.take(-self.pos % 4)):
            raise ValueError('invalid string or alignment padding')
        return text

    def type_name(self):
        return tuple(self.string(256) for _ in range(3))


def _is_string_table_script(assets, file_id, path_id):
    """Resolve only already-loaded files. None means the external script file is absent."""
    target = assets
    if file_id:
        path = assets.externals[file_id - 1].path.replace('\\', '/').rsplit('/', 1)[-1]
        if not path:
            return False
        target = assets.environment.get_cab(path)
        if target is None:
            return None
    script = getattr(target, 'objects', {}).get(path_id)
    if script is None or script.type.name != 'MonoScript' or not 0 < script.byte_size <= 4096:
        return False
    identity = script.read()
    return (identity.m_ClassName == 'StringTable' and identity.m_Namespace == 'UnityEngine.Localization.Tables'
            and identity.m_AssemblyName.removesuffix('.dll') == 'Unity.Localization')


def _read_metadata(reader, references):
    for _ in range(reader.count(_MAX_METADATA, 8)):
        rid, = reader.read('q')
        if rid < 0:
            raise ValueError('unsupported metadata reference')
        references.add(rid)


def _read_smart_tags(reader, references, ids, arrays):
    found = set()
    for _ in range(reader.count(_MAX_METADATA, 28)):
        rid, = reader.read('q')
        name, namespace, assembly = reader.type_name()
        if (rid not in references or rid in found or name != 'SmartFormatTag'
                or namespace != 'UnityEngine.Localization.Metadata'
                or assembly.removesuffix('.dll') != 'Unity.Localization'):
            raise ValueError('unsupported or invalid metadata registry entry')
        found.add(rid)
        # Localization 1.4 stores m_Entries; 1.5 also stores m_SharedEntries.
        for _ in range(arrays):
            for _ in range(reader.count(len(ids), 8)):
                key, = reader.read('q')
                if key not in ids:
                    raise ValueError('invalid SmartFormatTag entry ID')
    if reader.remaining or found != references:
        raise ValueError('incomplete metadata registry or trailing data')


def _read_registry(reader, references, ids):
    version, = reader.read('i')
    if version == 1 and not references:
        if reader.type_name() == _TERMINUS and not reader.remaining:
            return
    elif version == 2:
        start = reader.pos
        try:
            _read_smart_tags(reader, references, ids, 1)
        except ValueError:
            reader.pos = start
            _read_smart_tags(reader, references, ids, 2)
        return
    raise ValueError('unsupported or invalid metadata registry')


def read_raw_string_table(obj, rel):
    """Return a whole table, None for an unrelated component, or raise on invalid table data."""
    assets = getattr(obj, 'assets_file', None)
    if (assets is None or getattr(obj.serialized_type, 'node', None) is not None
            or not 17 <= assets.header.version <= 22):
        return None
    if not 28 <= obj.byte_size <= _MAX_OBJECT:
        return None

    data = obj.get_raw_data()
    if len(data) != obj.byte_size or obj.byte_start % 4:
        raise ValueError('invalid object bounds')
    reader = _Reader(data, assets.header.endian)
    # Player ScriptableObject header: null GameObject, aligned enabled flag, MonoScript PPtr.
    if reader.read('iq') != (0, 0) or reader.take(4) not in (bytes(4), b'\x01\0\0\0'):
        return None
    script_file, script_id = reader.read('iq')
    if not script_id or not 0 <= script_file <= len(assets.externals):
        return None
    script = _is_string_table_script(assets, script_file, script_id)
    if script is False:
        return None
    bundle = _STRING_BUNDLE.fullmatch(PurePosixPath(rel).name)
    bundle_lang = locale(bundle[1]) if bundle else None
    if script is None:
        if not bundle_lang:
            return None
        # Ignore dependency objects when the bundle lists its addressable assets.
        if assets.container and not any(
            ptr.file_id == 0 and ptr.path_id == obj.path_id for ptr in assets.container.values()
        ):
            return None

    name, code = reader.string(512), reader.string(64)
    collection, suffix = split_locale(name)
    lang = locale(code)
    if (not collection.strip() or not lang or any(ord(c) < 32 for c in name + code)
            or (suffix and suffix != lang) or (bundle_lang and bundle_lang != lang)):
        raise ValueError('invalid table name or locale')
    if script is None and (suffix != lang or not name.casefold().endswith('_' + code.casefold())):
        raise ValueError('locale suffix does not match the StringTable bundle')

    # LocalizationTable serializes locale, SharedTableData, metadata, then the entry list.
    shared_file, shared_id = reader.read('iq')
    if not shared_id or not 0 <= shared_file <= len(assets.externals):
        raise ValueError('invalid SharedTableData pointer')
    references, ids, entries = set(), set(), []
    _read_metadata(reader, references)
    for _ in range(reader.count(_MAX_ENTRIES, 16)):
        key, = reader.read('q')
        if not key or key in ids:
            raise ValueError('zero or duplicate entry ID')
        text = reader.string(_MAX_STRING)
        _read_metadata(reader, references)
        entries.append({'m_Id': key, 'm_Localized': text})
        ids.add(key)
    _read_registry(reader, references, ids)
    if script is None and not any(
        (text := row['m_Localized'].strip()) and not _ASSET_ADDRESS.fullmatch(text) for row in entries
    ):
        return None
    return {'m_Name': name, 'm_LocaleId': {'m_Code': code}, 'm_TableData': entries}
