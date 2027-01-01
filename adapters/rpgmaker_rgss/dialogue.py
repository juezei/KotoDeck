"""RGSS 事件的署名、脸图和汉化正文。缓存键保留原始命令文字。"""
from collections import Counter, defaultdict
import re

from core.common import CJK_RE, iter_source_texts
from core.library.chinese_detector import is_confirmed_local_chinese_title
from core.library.text_evidence import signed_message

from .marshal_reader import to_text


_CONTROL = re.compile(r"\\[A-Za-z]+\[[^\]]*\]|\\[.$|!><^{}]|%\d+")
_FOREIGN = re.compile(r"[ぁ-ゖァ-ヺｦ-ﾟ가-힣]")
_GARBLED = re.compile(r"[縺繧繝][ｦ-ﾟ?]|[一-鿿][ｦ-ﾝ]")
_DECORATION = re.compile(r"[ッー・]|ミ(?=[☆＠])|(?<=☆)ミ|[っぃぅ](?=[…♡！？」])")
_NAMEBOX = re.compile(r"(?:【([^】\n]{1,32})】|\\(?:n|name|nm)<([^>\n]{1,32})>|\\(?:name|nm)\[([^\]\n]{1,32})\])\s*(.+)", re.I | re.S)
_ACTOR = re.compile(r"\\n\[(\d{1,8})\]", re.I)
_ACTOR_PREFIX = re.compile(r'(\\n\[\d{1,8}\])\s*([「『“"].+)', re.I | re.S)
_FACE_LABEL = re.compile(r"(?:[ぁ-ゖァ-ヺ一-龯々ー・]{1,24}|[A-Z][a-z]+(?: [A-Z][a-z]+)?)")
_GENERIC_FACE = re.compile(r"(?:actor|people|monster|evil|face|npc|vehicle|animal|damage|system|default|none|unknown|主人公|顔|立ち絵|表情|系统|旁白|不明)\d*", re.I)
_SYSTEM = re.compile(
    r"BONFIRE LIT|YOU DIED|VICTORY ACHIEVED|GAME (?:START|END)"
    r"|(?:要回想|是否|要强化).+[？?]|.*(?:不足|无法打开|强化好了)[。！？.?…]*", re.I,
)


def choice_labels(code, params):
    if not params:
        return []
    if code == 102:
        return params[0] if isinstance(params[0], list) else []
    # A choice extension stores labels in one comment command. Ignore ordinary notes.
    directive = re.fullmatch(r'選択肢\[[0-9]+\](?:\(\*\))?[:：]([^\r\n]+)', to_text(params[0]))
    if not directive or '|' not in directive[1]:
        return []
    return directive[1].split('|')


def _header(text):
    if box := _NAMEBOX.fullmatch(text):
        return (box[1] or box[2] or box[3]).strip(), box[4]
    if actor := _ACTOR_PREFIX.fullmatch(text):
        return actor[1], actor[2]
    if signature := signed_message(text):
        return signature['speaker'], signature['dialogue_text']
    return '', ''


class EventCast:
    def __init__(self):
        self.actors = {}
        self.faces = defaultdict(set)
        self.names = defaultdict(set)
        self.sheets = defaultdict(set)
        self.discovered = {}

    def add_actor(self, var, name, face, index):
        self.actors[var] = name
        self.names[name].add(var)
        if face and isinstance(index, int):
            self.faces[face, index].add(var)
            self.sheets[face].add(var)

    def _resolve(self, label, face, index):
        if label:
            if match := _ACTOR.fullmatch(label):
                var = f"actor_{int(match[1])}"
                return var, self.actors.get(var)
            matches = self.names.get(label)
            if matches and len(matches) == 1:
                return next(iter(matches)), label
            if matches:
                matches = matches.intersection(self.faces.get((face, index), ()))
                if len(matches) == 1:
                    return next(iter(matches)), label
                return None, None
            if label == face:
                matches = self.faces.get((face, index), ())
                if len(matches) == 1:
                    var = next(iter(matches))
                    return var, self.actors[var]
            if (not _GENERIC_FACE.fullmatch(label) and len(label) <= 32 and label.isprintable()
                    and not re.search(r'[\\\[\]<>]', label) and any(ch.isalpha() for ch in label)):
                return 'name:' + label, label
        elif face:
            matches = self.faces.get((face, index), ())
            if len(matches) == 1:
                var = next(iter(matches))
                return var, self.actors[var]
            # 无角色表对应时仅接受像姓名的文件标签，拒绝通用多人物图集。
            base = re.sub(r'[（(]\d+[）)]$', '', face)
            if face not in self.sheets and _FACE_LABEL.fullmatch(base) and not _GENERIC_FACE.fullmatch(base):
                return self._resolve(base, '', None)
        return None, None

    def annotate(self, entry):
        if entry.get('raw_type') != '101':
            return
        original = entry.get('speaker')
        source = entry.get('source', {})
        face = source.get('face_name', '')
        text = entry.get('dialogue_text', entry['text']).strip()
        header, body = _header(text)
        label = original or header
        key, name = self._resolve(label, face, source.get('face_index'))
        entry['context_speaker'] = original or '未知人物'
        entry['speaker'] = name
        if label or face:
            entry['speaker_raw'] = label or face
        if name and body and (not original or original == header):
            entry['dialogue_text'] = body
        if name:
            entry.update(speaker_id=key, speaker_var=key)
            if key not in self.actors:
                self.discovered.setdefault(key, dict(var=key, speaker_id=key, name=name, defined_at=entry['id']))
            return
        plain = _CONTROL.sub('', text).strip()
        if face or label or plain.startswith(('「', '『', '“', '"')):
            return
        if _SYSTEM.fullmatch(plain):
            entry['type'] = 'system'
        elif CJK_RE.search(plain) and not _FOREIGN.search(plain):
            entry['type'] = 'narration'


def mark_chinese(scenes, ui_items, cast):
    """逐句识别替换正文。短汉字词还需要整批正文支持，避免把日文汉字表当作汉化。"""
    matches = {}
    foreign = 0
    for text, item in iter_source_texts({'scenes': scenes}, {'items': ui_items}):
        cast.annotate(item)
        if text in matches:
            continue
        plain = _DECORATION.sub('', _CONTROL.sub('', item.get('dialogue_text', text)))
        if _FOREIGN.search(plain) or '�' in plain:
            foreign += 1
            matches[text] = False
        elif CJK_RE.search(plain):
            matches[text] = True if is_confirmed_local_chinese_title(plain) else None
        else:
            matches[text] = False
    confirmed = sum(flag is True for flag in matches.values())
    localized = confirmed >= 2 and confirmed > foreign * 2
    for text, item in iter_source_texts({'scenes': scenes}, {'items': ui_items}):
        if matches[text] or (localized and matches[text] is None):
            item.update(dst=text, translation_source='builtin')


def _mojibake(text):
    if '�' in text:
        return True
    markers = sum(text.count(ch) for ch in '縺繧繝')
    if markers:
        return markers > 1 or bool(_GARBLED.search(text))
    return '?' in text and len(_GARBLED.findall(text)) >= 2


def discard_mojibake(scenes, ui_items):
    """只排除有重复乱码特征的条目。正常半角日文和混杂未译句仍可查漏。"""
    ignored = 0
    for group in [scene['entries'] for scene in scenes]:
        # Inserted options must not move existing position IDs or change locked context keys.
        legacy = [item for item in group if item.get('raw_type') not in ('108', '408')
                  and not item.get('recovered_literal')]
        if len(legacy) != len(group):
            for i, item in enumerate(legacy):
                item.update(position_ordinal=i + 1,
                            context_prev_src=legacy[i - 1]['text'] if i else '',
                            context_next_src=legacy[i + 1]['text'] if i + 1 < len(legacy) else '',
                            translation_prev_src=(legacy[i - 1]['text'] if i and
                                legacy[i - 1].get('branch', '') == item.get('branch', '') else ''),
                            translation_next_src=(legacy[i + 1]['text'] if i + 1 < len(legacy) and
                                legacy[i + 1].get('branch', '') == item.get('branch', '') else ''))
        keep = [not _mojibake(item['text']) for item in group]
        if all(keep):
            continue
        retained = []
        for index, item in enumerate(group):
            if keep[index]:
                if index and not keep[index - 1]:
                    item.setdefault('context_prev_src', group[index - 1]['text'])
                if index + 1 < len(group) and not keep[index + 1]:
                    item.setdefault('context_next_src', group[index + 1]['text'])
                item.setdefault('position_ordinal', index + 1)
                retained.append(item)
        ignored += len(group) - len(retained)
        group[:] = retained
    positions = Counter()
    retained_ui = []
    for item in ui_items:
        file = item.get('file', '')
        positions[file] += 1
        if _mojibake(item['text']):
            ignored += 1
        else:
            item['position_ordinal'] = positions[file]
            retained_ui.append(item)
    ui_items[:] = retained_ui
    for scene in scenes:
        scene['count'] = len(scene['entries'])
    scenes[:] = [scene for scene in scenes if scene['count']]
    return ignored
