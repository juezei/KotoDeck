"""Resolve script declarations and saved character cards to one cast."""
import re
from unicodedata import normalize


def name_key(name):
    return normalize('NFKC', name.strip()).casefold()


def _display_name(card):
    name = card['name'].strip()
    var = card['var']
    if var and (match := re.fullmatch(r'(\w+?)(?:Chat)?Name(\d*)', name)):
        stem = match[1] + match[2]
        return var if name_key(var) == name_key(stem) else stem[0].upper() + stem[1:]
    return 'Charlotte' if name == 'C harlotte' else name


def _non_cast_role(name):
    key = name_key(name)
    if re.fullmatch(r'\?+', key):
        return 'dialogue', '未揭名'
    return {'thinking': ('narration', '内心独白'), 'ncrow': ('author_note', '作者提示')}.get(key)


def _merge_edits(card, old):
    conflicts = list(card.get('previous_edits', []))
    for edits in old.get('previous_edits', []):
        if edits not in conflicts:
            conflicts.append(edits)
    alternate = {}
    for field in ('zh', 'style', 'relations', 'note', 'tone', 'pronoun', 'catchphrase'):
        value = old.get(field)
        if value and not card.get(field):
            card[field] = value
        elif value and value != card.get(field):
            alternate[field] = value
    if alternate and alternate not in conflicts:
        conflicts.append(alternate)
    if conflicts:
        card['previous_edits'] = conflicts


def normalize_cast(scenes, declarations, saved):
    primary = {}
    cards = {}
    names = {}
    non_cast = {}
    entries = [entry for scene in scenes for entry in scene['entries'] if entry['type'] == 'dialogue']
    used = {entry.get('speaker_var') for entry in entries if entry.get('speaker')}
    # Prefer the definition already used by the extractor over thought/chat variants.
    for declaration in sorted(declarations, key=lambda c: c['var'] not in used):
        var = declaration['var']
        name = _display_name(declaration)
        if not name:
            continue
        if role := _non_cast_role(name):
            for alias in (var, *declaration.get('aliases', [])):
                non_cast[alias] = role
            continue
        actor = primary.get(var) or names.get(name_key(name)) or var
        card = cards.setdefault(actor, {**declaration, 'speaker_id': actor, 'name': name, 'aliases': []})
        names.setdefault(name_key(name), actor)
        primary[var] = actor
        for alias in declaration.get('aliases', []):
            primary.setdefault(alias, actor)
        if card.get('var') != var:
            _merge_edits(card, declaration)

    saved = [old for old in saved if isinstance(old, dict)]
    saved_actors = set()
    manual = set()
    generated_notes = {c['var']: c.get('note') for c in declarations}
    for old in sorted(saved, key=lambda c: c.get('var') not in cards):
        var = old.get('var') or ''
        name = _display_name({**old, 'var': var, 'name': old.get('name') or ''})
        edits = any(old.get(f) for f in ('zh', 'style', 'relations', 'tone', 'pronoun', 'catchphrase', 'previous_edits'))
        edits = edits or bool(old.get('note') and old['note'] != generated_notes.get(var))
        actor = primary.get(var) or names.get(name_key(name))
        if not actor and (name and not var or edits or old.get('manual_name') or old.get('manual_aliases')):
            if _non_cast_role(name) and not (edits or old.get('manual_name') or old.get('manual_aliases')):
                continue
            name = name or old.get('zh') or var
            if not name:
                continue
            actor = old.get('speaker_id') or var or 'name:' + name
            cards.setdefault(actor, {**old, 'var': var, 'speaker_id': actor, 'name': name, 'aliases': []})
            names.setdefault(name_key(name), actor)
        if not actor:
            continue
        if edits or (not var and not old.get('position_name')):
            saved_actors.add(actor)
        if old.get('manual_name') and name:
            cards[actor].update(name=name, manual_name=True)
            if var:
                primary[var] = actor
                manual.add(var)
        _merge_edits(cards[actor], old)
        for alias in old.get('manual_aliases', []):
            manual.add(alias)
            previous = primary.get(alias)
            if previous and previous != actor and previous in cards:
                _merge_edits(cards[actor], cards.pop(previous))
                if previous in saved_actors:
                    saved_actors.discard(previous)
                    saved_actors.add(actor)
                primary.update({key: actor for key, value in primary.items() if value == previous})
                names.update({key: actor for key, value in names.items() if value == previous})
            primary[alias] = actor
        if old.get('manual_aliases'):
            cards[actor]['manual_aliases'] = sorted(set(cards[actor].get('manual_aliases', [])) | set(old['manual_aliases']))

    for alias, actor in primary.items():
        if alias != cards[actor].get('var'):
            cards[actor]['aliases'].append(alias)
    for entry in entries:
        var = entry.get('speaker_raw') or entry.get('speaker_var')
        original = entry.get('speaker')
        target = entry.pop('_cast_target', var)
        if var in manual:
            target = var
            entry.pop('speaker_evidence', None)
        elif target == var and var not in primary and var not in non_cast:
            target = entry.get('speaker_var')
        actor = primary.get(target)
        special = None if var in manual else non_cast.get(target) or (_non_cast_role(original) if original else None)
        if special:
            kind, name = special
            entry.setdefault('context_speaker', original or '未知人物')
            entry.update(type=kind, speaker=name if kind == 'dialogue' else None, speaker_raw=var)
            if kind == 'dialogue':
                entry.update(speaker_id='@anonymous', speaker_known=True)
            elif kind == 'narration':
                entry['role_override'] = name
            continue
        if not target and original:
            actor = names.get(name_key(original)) or 'name:' + original
            cards.setdefault(actor, dict(speaker_id=actor, var='', name=original, aliases=[]))
            if var and not cards[actor].get('var'):
                cards[actor]['position_name'] = True
            names.setdefault(name_key(original), actor)
        if actor:
            name = cards[actor]['name']
            if original != name:
                entry.setdefault('context_speaker', original or '未知人物')
            entry.update(speaker=name, speaker_id=actor, speaker_known=True)
        elif var and not original:
            entry.setdefault('context_speaker', '未知人物')
            entry.update(speaker=var, speaker_known=False)
        entry['speaker_var'] = var
    active = {entry.get('speaker_id') for entry in entries}
    return [card for actor, card in cards.items() if actor in active or actor in saved_actors
            or card.get('manual_name') or card.get('manual_aliases')]
