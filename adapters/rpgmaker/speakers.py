"""Resolve Show Text speaker headers while preserving the original message key."""
import re


_QUOTED_MESSAGE = re.compile(r'^\s*(?P<name>[^\n「『]{1,64}?)\s*(?P<body>[「『][\s\S]*)$')
_ACTOR_ESCAPE = re.compile(r'\\[nN]\[(\d+)\]')
_JAPANESE_NAME = re.compile(r'[ぁ-ゖァ-ヺ一-龯々ー・]{1,12}')
_DOCUMENT_LABEL = re.compile(r'(?:看板|石碑|石板|書き置き|手紙|手記|日記|ノート|ノートの切れ端)$')


_BOX = re.compile(r'^\s*\\n<(?P<name>\{[^{}<>\r\n]{1,64}\}|[^{}<>\r\n]{1,64})(?:>|(?=\{))', re.I)
_COLOR = re.compile(r'^\s*(?:\\pop\[[^\]]+\]\s*)?\\C\[\d+\](?P<name>[^\r\n]{1,64}?)\\C\[0\]\s*[:：]', re.I)
_CHARA = re.compile(r'Chara_(\d+)(?:_|$)', re.I)


def message_body(text):
    header = _BOX.match(text) or _COLOR.match(text)
    return text[header.end():] if header else text


class EventSpeakers:
    def __init__(self, actors, characters=None):
        self.characters = characters or {}
        self.actors = {str(actor['id']): actor['name'] for actor in actors
                       if isinstance(actor, dict) and actor.get('id') and isinstance(actor.get('name'), str) and actor['name']}
        self.ids = {}
        self.discovered = {}
        for actor_id, name in self.actors.items():
            # A shared display name alone cannot identify an Actors.json record.
            self.ids[name] = None if name in self.ids else 'actor_' + actor_id

    def _resolve_speaker(self, raw):
        escape = _ACTOR_ESCAPE.fullmatch(raw or '')
        if escape:
            number = escape[1].lstrip('0') or '0'
            if number in self.actors:
                return self.actors[number], 'actor_' + number
        return raw, self.ids.get(raw)

    def _window_name(self, entry, event_name, window):
        face = (entry.get('face') or [''])[0]
        if (window or self.characters) and re.fullmatch(r'Player_\d+', face, re.I):
            return '主人公'
        match = _CHARA.match(face)
        if not match and window == '女':
            match = _CHARA.match(event_name or '')
        if match:
            return self.characters.get(int(match[1]))

    def annotate(self, entry, speaker, scroll, *, window=None, event_name=None, face_name=None):
        previous = speaker or face_name or ('未知人物' if entry['type'] == 'dialogue' else '旁白')
        if scroll or window == 'ナ':
            entry.update(type='narration', speaker=None, speaker_var=None)
            if window == 'ナ':
                entry['context_speaker'] = previous
            return
        if window in ('男', '女'):
            entry['type'] = 'dialogue'
            entry['talk_window'] = window
        text = entry['text']
        box = _BOX.match(text) or _COLOR.match(text)
        if box:
            raw = box['name'].strip().strip('{}').strip()
            if raw and (not speaker or self._resolve_speaker(speaker) == self._resolve_speaker(raw)):
                speaker = raw
                entry.update(speaker_raw=box['name'], dialogue_text=text[box.end():])
        speaker = speaker or face_name or self._window_name(entry, event_name, window)
        original_speaker = speaker
        speaker, actor_id = self._resolve_speaker(speaker)
        if original_speaker != speaker:
            entry['speaker_raw'] = original_speaker
        if not box and (header := _QUOTED_MESSAGE.match(text)):
            raw = header['name'].strip()
            name, header_id = self._resolve_speaker(raw)
            separate = '\n' in text[header.end('name'):header.start('body')]
            inferred = separate and name and _JAPANESE_NAME.fullmatch(name) and not _DOCUMENT_LABEL.search(name)
            conflict = actor_id and header_id and actor_id != header_id
            if (name in self.ids or inferred) and (not speaker or speaker == name) and not conflict:
                entry.setdefault('speaker_raw', raw)
                entry['dialogue_text'] = header['body']
                speaker = name
                actor_id = actor_id or header_id
        if speaker:
            actor_id = actor_id or 'name:' + speaker
            if previous != speaker:
                entry['context_speaker'] = previous
            entry.update(type='dialogue', speaker=speaker, speaker_var=speaker, speaker_id=actor_id)
            if speaker not in self.ids and (box or entry.get('speaker_raw') is None):
                self.discovered.setdefault(actor_id, (speaker, entry['id']))

    def extra_cards(self, saved):
        return [{**saved.get(actor_id, {}), 'var': actor_id, 'speaker_id': actor_id,
                 'name': name, 'defined_at': location}
                for actor_id, (name, location) in self.discovered.items()]
