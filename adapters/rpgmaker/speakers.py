"""Resolve Show Text speaker headers while preserving the original message key."""
import re


_QUOTED_MESSAGE = re.compile(r'^\s*(?P<name>[^\n「『]{1,64}?)\s*(?P<body>[「『][\s\S]*)$')
_ACTOR_ESCAPE = re.compile(r'\\[nN]\[(\d+)\]')
_JAPANESE_NAME = re.compile(r'[ぁ-ゖァ-ヺ一-龯々ー・]{1,12}')
_DOCUMENT_LABEL = re.compile(r'(?:看板|石碑|石板|書き置き|手紙|手記|日記|ノート|ノートの切れ端)$')


class EventSpeakers:
    def __init__(self, actors):
        self.actors = {str(actor['id']): actor['name'] for actor in actors
                       if isinstance(actor, dict) and actor.get('id') and actor.get('name')}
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

    def annotate(self, entry, speaker, scroll):
        text = entry['text']
        original_speaker = speaker
        speaker, actor_id = self._resolve_speaker(speaker)
        if original_speaker != speaker:
            entry.update(speaker_raw=original_speaker, context_speaker=original_speaker)
        if not scroll and (header := _QUOTED_MESSAGE.match(text)):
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
            if not original_speaker:
                entry['context_speaker'] = '未知人物' if entry['type'] == 'dialogue' else '旁白'
            entry.update(type='dialogue', speaker=speaker, speaker_var=speaker, speaker_id=actor_id)
            if speaker not in self.ids and entry.get('speaker_raw') is None:
                self.discovered.setdefault(actor_id, (speaker, entry['id']))

    def extra_cards(self, saved):
        return [{**saved.get(actor_id, {}), 'var': actor_id, 'speaker_id': actor_id,
                 'name': name, 'defined_at': location}
                for actor_id, (name, location) in self.discovered.items()]
