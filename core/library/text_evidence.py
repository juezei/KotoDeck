"""Classify one extracted position at a time, keeping ambiguous speakers unknown."""
import re


_SIGNED = re.compile(
    r'(?:【([^】\n]{1,32})】|\[([^\]\n]{1,32})\]|([^「『\n]{1,32}?))\s*'
    r'(?P<body>「[^「」]+」|『[^『』]+』)'
)
_NAME = re.compile(r'(?:[ぁ-ゖァ-ヺ一-龯々ー・]{1,12}|[A-Za-z][A-Za-z\-\'’]*(?: [A-Za-z][A-Za-z\-\'’]*){0,2})')
_NON_SPEAKER = re.compile(
    r'(?:看板|石碑|石板|書き置き|手紙|手記|日記|ノート|ノートの切れ端|システム|ナレーション|選択肢|提示|系统|旁白)$'
    r'|^(?:unknown|none|null|narrator|system|speaker|name|未設定|不明|未知人物|未判定)$', re.I,
)
_MENU = frozenset({
    'press start', 'new game', 'load game', 'save game', 'main menu', 'return to main menu',
    'ニューゲーム', 'セーブ', 'ロード', 'タイトルに戻る', '游戏设置', '读取存档', '保存游戏',
})
_KEY_KINDS = {
    'dialogue': 'dialogue', 'dialog': 'dialogue', 'speech': 'dialogue', 'narration': 'narration',
    'choice': 'choice', 'choices': 'choice', 'ui': 'ui', 'button': 'ui', 'system': 'system',
}


def signed_message(text):
    match = _SIGNED.fullmatch(text.strip())
    if not match or not match['body'][1:-1].strip():
        return None
    name = (match[1] or match[2] or match[3]).strip()
    if not _NAME.fullmatch(name) or _NON_SPEAKER.search(name):
        return None
    if match[2] and name.isascii():  # [mc] and similar interpolation tokens
        return None
    if match[3] and (name.endswith(('は', 'が', 'を', 'で', 'と', 'に', 'の', 'から'))
                     or (name.isascii() and not name.istitle())):
        return None
    return dict(speaker=name, speaker_raw=name, dialogue_text=match['body'])


def classify_text(text, *, key='', speaker=None, kind='unknown'):
    """Explicit source types win. Never carry a speaker over to the next string."""
    key = key.casefold()
    if kind == 'unknown':
        kind = _KEY_KINDS.get(key, 'unknown')
    if kind not in ('unknown', 'dialogue'):
        return dict(kind=kind)
    header = signed_message(text)
    if speaker is not None and (kind == 'dialogue' or key in ('text', 'line', 'lines', 'message')):
        name = speaker.strip() if isinstance(speaker, str) else ''
        if re.search(r'[\ud800-\udfff]', name):
            name = ''
        if (len(name) <= 32 and _NAME.fullmatch(name) and not _NON_SPEAKER.search(name)
                and (not header or header['speaker'] == name)):
            return dict(kind='dialogue', speaker=name, speaker_raw=name)
        return dict(kind='dialogue', speaker_known=False, speaker_raw=name or None)
    if header:
        return dict(kind='dialogue', context_speaker='未判定', **header)
    if kind == 'unknown' and text.strip().casefold() in _MENU:
        return dict(kind='ui', context_speaker='未判定')
    return dict(kind=kind)
