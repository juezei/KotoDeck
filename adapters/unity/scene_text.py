"""Static text in Unity player scenes and their shared ScriptableObjects."""
from pathlib import Path
import re

from adapters.base import is_resource_path
from core.common import get_token_regex
from core.library.text_evidence import classify_text
from .languages import valid_text
from .raw_string_table import _MAX_STRING, _Reader

_MANAGER = 'globalgamemanagers.assets'
_UI = {('UnityEngine.UI', 'UnityEngine.UI', 'Text'): 'm_Text',
       ('Unity.TextMeshPro', 'TMPro', 'TextMeshProUGUI'): 'm_text',
       ('Unity.TextMeshPro', 'TMPro', 'TextMeshPro'): 'm_text'}
# Unity's old_type_hash identifies the serialized field layout. A class name
# alone (especially Item or Ability) cannot establish a stripped schema.
_LAYOUTS = {
    ('Text', '699619b86d9359741a4f58540298c80b'): (112, 0),
    ('TextMeshProUGUI', '760787567e1b60d64a3e421ab83ee14a'): (56, 408),
    ('TextMeshProUGUI', '3b760e6526e13f7504f59e210145899a'): (36, 552),
}
_CUSTOM = {
    'DialogueInteractions': '36b104bf468bd69af66bcdc1e07c0392',
    'Item': 'd8498991f92e59f092a3570b027b6e33',
    'Ability': 'ef69a5726b67782bdd92ffa7c09f9ba3',
}
_RAW_HASHES = {bytes.fromhex(h) for _, h in _LAYOUTS} | {bytes.fromhex(h) for h in _CUSTOM.values()}


def scene_scripts(path, module, cache, scan):
    """Load only a sibling script index, never a path supplied by a PPtr."""
    if not path.parent.name.lower().endswith('_data') or not re.fullmatch(
            r'level\d+|sharedassets\d+\.assets', path.name, re.I):
        return None
    manager = path.with_name(_MANAGER)
    if manager in cache:
        return cache[manager]
    scripts = cache[manager] = {}
    if not manager.is_file():
        return scripts
    try:
        with manager.open('rb') as stream:
            for obj in module.load(stream).objects:
                if obj.type.name != 'MonoScript' or not 0 < obj.byte_size <= 4096:
                    continue
                script = obj.read()
                identity = (script.m_AssemblyName.removesuffix('.dll'), script.m_Namespace, script.m_ClassName)
                if identity in _UI or (identity[:2] == ('Assembly-CSharp', '') and identity[2] in _CUSTOM):
                    scripts[obj.path_id] = identity
    except Exception as exc:
        scan['failed_files'].append(dict(file=manager.name, stage='MonoScript', reason=str(exc)))
    return scripts


def _raw_fields(obj, identity):
    cls = identity[2]
    signature = obj.serialized_type.old_type_hash.hex()
    layout = _LAYOUTS.get((cls, signature))
    if layout is None and signature != _CUSTOM.get(cls):
        return None
    reader = _Reader(obj.get_raw_data(), obj.assets_file.header.endian)
    owner_file, owner_id, enabled = reader.read('iqI')
    if owner_file or enabled not in (0, 1):
        raise ValueError('invalid scene component header')
    reader.take(12)  # m_Script was resolved against the external file table
    name = reader.string(4096)
    if layout:
        if not owner_id:
            raise ValueError('text component without GameObject')
        prefix, suffix = layout
        reader.take(prefix)  # Graphic, MaskableGraphic, and (for UI.Text) FontData
        fields = {_UI[identity]: reader.string(_MAX_STRING)}
        reader.take(suffix)
    elif cls == 'DialogueInteractions':
        reader.take(3 * 12)  # Canvas, popup and dialogue box
        fields = {'dialogue': reader.string(_MAX_STRING)}
        if not owner_id or not reader.read('iq')[1]:
            raise ValueError('unbound dialogue component')
    else:
        if owner_id or not name:
            raise ValueError('expected a named ScriptableObject')
        fields = {}
        if cls == 'Ability':
            reader.take(20)  # parameters before and after the battle message
            fields['effect'] = reader.string(_MAX_STRING)
            reader.take(20)
        fields['title'] = reader.string(_MAX_STRING)
        fields['description'] = reader.string(_MAX_STRING)
        if cls == 'Item':
            reader.string(4096)  # internal category
            reader.take(20)
    if reader.remaining:
        raise ValueError(f'trailing {cls} data')
    return fields


def _visible(value):
    if not valid_text(value) or '\ufffd' in value or len(value) > _MAX_STRING:
        return False
    plain = get_token_regex('unity').sub('', value).strip()
    return (any(c.isalpha() for c in plain) and not is_resource_path(plain)
            and plain not in ('New Text', 'New Text (TMP)')
            and all(c.isprintable() or c.isspace() for c in value))


def scene_component(obj, rel, scripts):
    """None delegates to the existing table readers. [] is a known empty label."""
    if not 0 < getattr(obj, 'byte_size', 0) <= 4 * _MAX_STRING:
        return None
    level = Path(rel).name.lower().startswith('level')
    if obj.type.name == 'TextMesh' and level:
        cls = 'TextMesh'
        fields = {'m_Text': obj.read().m_Text}
    elif obj.type.name == 'MonoBehaviour' and scripts:
        # Most player objects have no type tree and no display fields. Avoid
        # reading their header twice or intercepting the legacy table readers.
        schema = getattr(obj, 'serialized_type', None)
        if schema is None or (schema.node is None and schema.old_type_hash not in _RAW_HASHES):
            return None
        ptr = obj.parse_monobehaviour_head().m_Script
        refs = obj.assets_file.externals
        if not 1 <= ptr.m_FileID <= len(refs) or refs[ptr.m_FileID - 1].path.lower() != _MANAGER:
            return None
        identity = scripts.get(ptr.m_PathID)
        if not identity:
            return None
        cls = identity[2]
        if not level and cls not in ('Item', 'Ability'):
            return None
        if schema.node is not None and identity in _UI:
            field = _UI[identity]
            fields = {field: obj.read_typetree()[field]}
        else:
            fields = _raw_fields(obj, identity)
            if fields is None:
                return None
    else:
        return None
    rows = []
    for field, value in fields.items():
        if _visible(value):
            kind = 'dialogue' if field == 'dialogue' else 'ui'
            rows.append(dict(file=rel, asset=cls, node=[obj.path_id, field], text=value.strip(), dst='',
                             **classify_text(value, kind=kind)))
    return rows
