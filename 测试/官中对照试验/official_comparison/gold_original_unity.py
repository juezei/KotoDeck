"""两份原版 Player 的场景正文。按实测序列化字段和对象边界复核。"""
from pathlib import Path
from struct import unpack_from


def _string(blob, offset):
    length, = unpack_from('<I', blob, offset)
    start = offset + 4
    end = start + length
    aligned = (end + 3) & ~3
    if aligned > len(blob) or any(blob[end:aligned]):
        raise ValueError(f'bad Unity string at {offset}')
    return blob[start:end].decode('utf-8'), aligned


def _fields(game, script, blob):
    # 这两版均为小端，32 字节的空名头后是组件字段。用余下字节数校验布局。
    if script == 'UnityEngine.UI.Text':
        text, end = _string(blob, 144)
        fields = {'m_Text': text}
    elif script == 'TMPro.TextMeshProUGUI':
        offset, tail = (88, 408) if game == 'untrust' else (68, 552)
        text, end = _string(blob, offset)
        end += tail
        fields = {'m_text': text}
    elif game == 'untrust' and script == 'DialogueInteractions':
        # Canvas、交互提示、对话框对象，接着是整句及显示该句的 TMP 引用。
        text, end = _string(blob, 68)
        end += 12
        fields = {'dialogue': text}
    elif game == 'untrust' and script in ('Item', 'Ability'):
        _, start = _string(blob, 28)  # ScriptableObject 的内部名
        fields = {}
        if script == 'Ability':
            fields['effect'], after = _string(blob, start + 20)
            start = after + 20
        fields['title'], after = _string(blob, start)
        fields['description'], end = _string(blob, after)
        if script == 'Item':
            _, end = _string(blob, end)  # 类型代码
            end += 20
    else:
        return {}
    if end != len(blob):
        raise ValueError(f'unexpected {script} layout')
    return fields


def read(case, root):
    import UnityPy

    game = case['id']
    levels = {'untrust': 3, 'karlson': 13}[game]
    data, = Path(root).glob('*_Data')
    index = data / 'globalgamemanagers.assets'
    paths = [index, *(data / f'level{i}' for i in range(levels))]
    if game == 'untrust':
        paths.extend([data / 'sharedassets1.assets', data / 'sharedassets2.assets'])

    scripts = {}
    for obj in UnityPy.load(index.read_bytes()).objects:
        if obj.type.name == 'MonoScript':
            script = obj.read()
            scripts[obj.path_id] = '.'.join(filter(None, (script.m_Namespace, script.m_ClassName)))

    rows = []
    for path in paths[1:]:
        relative = path.relative_to(root).as_posix()
        for obj in UnityPy.load(path.read_bytes()).objects:
            if obj.type.name != 'MonoBehaviour':
                continue
            ptr = obj.parse_monobehaviour_head().m_Script
            if not ptr.m_FileID or Path(obj.assets_file.externals[ptr.m_FileID - 1].path).name != index.name:
                continue
            script = scripts[ptr.m_PathID]
            for field, value in _fields(game, script, obj.get_raw_data()).items():
                if any(char.isalpha() for char in value):
                    rows.append(dict(position=f'{relative}#{obj.path_id}/{script}.{field}',
                                     file=relative, src=value.strip(), dst='',
                                     kind='dialogue' if field == 'dialogue' else 'ui'))
    return rows, paths
