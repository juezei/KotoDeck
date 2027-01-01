"""只读提取 0.txt 明文英文模式的对白、静态选项和右键菜单。"""
import re
from pathlib import Path

from adapters.base import is_resource_path

from .preview import decode_line, is_stage_command

_TICK = '`'
_LABEL = re.compile(r'\*[\w.-]+')
_PAIR = re.compile(r'\s*"([^"\r\n]*)"\s*,\s*(\*?[\w.-]+)\s*(,|$)')
_NAME = re.compile(r'\[\s*([^\[\]]{1,64})\]')
_WAIT = re.compile(r'!w\d+', re.IGNORECASE)
_UNSAFE = re.compile(r'[$%?]\d|[$%][a-zA-Z_]|!s(?:d|\d)|![dw]\d|^[a-z]:/|#[\da-f]{6}|[\\@\x60\x00-\x1f]', re.IGNORECASE)
_REACTION = re.compile(r'''["「“]?(?:\.{3}|…|[!?])(?:[. …!?]*)(?:["」”])?''')


def has_plain_script(directory):
    """单独的 0.txt 需要定义、切换和起始标签，避免误认普通文本。"""
    path = Path(directory, '0.txt')
    if not path.is_file() or path.is_symlink():
        return False
    try:
        with path.open('rb') as stream:
            head = stream.read(8192).removeprefix(b'\xef\xbb\xbf')
    except OSError:
        return False
    commands = iter(raw.partition(b';')[0].strip().lower() for raw in head.splitlines())
    return all(marker in commands for marker in (b'*define', b'game', b'*start'))


def _literal(value):
    if not value or _UNSAFE.search(value) or is_resource_path(value):
        return False
    return any(char.isalpha() for char in value) or bool(_REACTION.fullmatch(value))


def _options(args, menu, line):
    """完整匹配成对的引号文本和目标，不解析表达式或复合命令。"""
    items = []
    cursor = 0
    while cursor < len(args):
        pair = _PAIR.match(args, cursor)
        if not pair:
            return []
        caption, target, comma = pair.groups()
        # select 目标是 *标签，rmenu 目标是系统动作。
        if target.startswith('*') == menu or (comma and pair.end() == len(args)):
            return []
        text = caption.removeprefix(_TICK).strip()
        if _literal(text):
            item = {'file': '0.txt', 'line': line, 'text': text, 'dst': '', 'id': f'0.txt:{line}:{cursor}'}
            if menu:
                item.update(type='nscripter_menu')
            else:
                item.update(type='choice', choice_group=line, branch=target, speaker=None, speaker_var=None)
            items.append(item)
        cursor = pair.end()
    return items


def read_script(directory, stop_event=None):
    path = Path(directory, '0.txt')
    if path.is_symlink() or path.stat().st_size > 16 << 20:
        raise ValueError('0.txt 为链接或超出 16 MiB 上限')
    scenes, menu, skipped = [], [], []
    scene = None
    speaker = None
    started = after_break = can_continue = False
    count = 0
    with path.open('rb') as stream:
        for number, raw in enumerate(stream, 1):
            if stop_event and stop_event.is_set():
                return [], [], []
            if number == 1:
                raw = raw.removeprefix(b'\xef\xbb\xbf')
            raw = raw.strip()
            if not raw or raw.startswith(b';'):
                continue
            try:
                line = decode_line(raw)
            except UnicodeError:
                skipped.append(number)
                speaker = None
                after_break = can_continue = False
                continue
            label = line.partition(';')[0].strip()
            if _LABEL.fullmatch(label):
                started |= label.lower() == '*start'
                scene = {'file': '0.txt', 'label': label, 'line': number, 'scene_id': f'0.txt::{label}', 'entries': []}
                speaker = None
                after_break = can_continue = False
                continue
            line = line.strip()
            if not line:
                continue
            command = line.split(maxsplit=1)[0].lower()
            continuation = (after_break and line.endswith('\\') and
                            re.match(r'(?:\.{3}\s+|!w\d+\s+)\S', line))
            after_break = can_continue and line.lower() == 'br'
            can_continue = False
            if command == 'rmenu':
                menu.extend(_options(line[len(command):].strip(), True, number))
                if len(menu) > 50000:
                    raise ValueError('菜单超过 5 万条上限')
                continue
            if not started or scene is None:
                continue
            if command == 'select':
                entries = _options(line[len(command):].strip(), False, number)
                speaker = None
                if not entries:
                    skipped.append(number)
                    continue
            elif line.startswith(_TICK) or continuation:
                # 原始换页和等待指令留在来源信息中。变量所在整行交给只读预览。
                value = line.removeprefix(_TICK)
                text = _WAIT.sub('', value).removesuffix('\\').removesuffix('/').removesuffix('@').strip()
                if not _literal(text):
                    if text:
                        skipped.append(number)
                    speaker = None
                    continue
                if text.startswith('[') and text.endswith(']'):
                    speaker = None
                    if not _NAME.sub('', text).strip():
                        speaker = ' & '.join(name.strip() for name in _NAME.findall(text))
                    continue
                entries = [{
                    'id': f'0.txt:{number}', 'line': number, 'text': text, 'dst': '', 'raw_text': value,
                    'type': 'dialogue' if speaker else 'narration', 'speaker': speaker, 'speaker_var': None,
                }]
                can_continue = not line.endswith(('\\', '@', '/'))
                if line.endswith('\\'):
                    speaker = None
            else:
                if not is_stage_command(line):
                    speaker = None
                continue
            if not scene['entries']:
                scenes.append(scene)
            scene['entries'].extend(entries)
            scene['count'] = len(scene['entries'])
            count += len(entries)
            if count > 50000:
                raise ValueError('正文超过 5 万条上限')
    if not started:
        return [], [], skipped
    return scenes, menu, skipped
