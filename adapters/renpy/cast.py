"""Resolve script declarations and saved character cards to one cast."""
import ast
import re
from unicodedata import normalize

from core.library.character_cards import has_edits, identify_cards, manual_fields, merge_card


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
    protected = manual_fields(card)
    secondary = manual_fields(old)
    alternate = {key: old[key] for key in ('name', 'aliases', 'manual_aliases')
                 if key in secondary and key in old and old[key] != card.get(key)}
    for field in ('zh', 'style', 'relations', 'note', 'tone', 'pronoun', 'catchphrase'):
        value = old.get(field)
        if value and not card.get(field) and field not in protected:
            card[field] = value
        elif value and value != card.get(field):
            alternate[field] = value
    if alternate and alternate not in conflicts:
        conflicts.append(alternate)
    if conflicts:
        card['previous_edits'] = conflicts


def source_chat_callbacks(sources):
    """Use the same NVL declarations as compiled scripts, before filtering short chat lines."""
    from .compiled_cast import _binding
    from .extractor import RE_CHAR_DEF

    callbacks, continuations = {}, {}
    for lines in sources.values():
        for line in lines:
            if 'callback' not in line or not (match := RE_CHAR_DEF.match(line)):
                continue
            var = match[1]
            try:
                expression = ast.parse(line.partition('=')[2].strip(), mode='eval')
                value = _binding(expression.body)
            except (SyntaxError, ValueError, RecursionError):
                continue
            if value and value[0] == 'character' and value[4]:
                callbacks[var] = value[4]
            elif value and value[0] == 'unnamed_nvl' and var.casefold().endswith('same'):
                continuations[var] = value[1]
    return callbacks, continuations


def normalize_cast(scenes, declarations, saved):
    primary = {}
    cards = {}
    names = {}
    non_cast = {}
    entries = [entry for scene in scenes for entry in scene['entries'] if entry['type'] == 'dialogue']
    used = {entry.get('speaker_var') for entry in entries if entry.get('speaker')}

    # 同名本身不足以归并。保留脚本别名以及有主变量佐证的聊天、思考变体。
    def priority(card):
        return card['var'] not in used, name_key(card['var']) != name_key(_display_name(card))

    for declaration in sorted(declarations, key=priority):
        # 下方的变量表独立于卡片上保留的历史别名。
        var = declaration['var']
        name = _display_name(declaration)
        if not name:
            continue
        if role := _non_cast_role(name):
            for alias in (var, *declaration.get('aliases', [])):
                non_cast[alias] = role
            continue
        actor = primary.get(var, var)
        root = names.get(name_key(name))
        if root and var in (root + 'T', 'c' + root, root + 'Name', root + 'ChatName'):
            actor = root
        card = cards.setdefault(actor, {**declaration, 'speaker_id': actor, 'name': name, 'aliases': []})
        key = name_key(name)
        if names.setdefault(key, actor) != actor:
            names[key] = None
        primary[var] = actor
        for alias in declaration.get('aliases', []):
            primary.setdefault(alias, actor)
        if card.get('var') != var:
            _merge_edits(card, declaration)

    manual = set()
    separate = []
    by_actor = {}
    inline = {}
    for old in sorted(identify_cards(saved), key=lambda c: c.get('var') not in cards):
        var = old.get('var') or ''
        sid = old.get('speaker_id') or ''
        if not var and sid in primary:
            var = sid
        if not var:
            # 仅脚本内联署名有位置身份。工作台手工卡可以彼此同名，也可以与剧本同名。
            if sid.startswith('name:') and sid not in inline:
                inline[sid] = old
            elif old.get('name') or has_edits(old) or old.get('aliases'):
                separate.append(old)
            continue
        actor = primary.get(var)
        if not actor and var.endswith('Name') and old.get('name') == var:
            # 旧版 Butterfly Soup 将 diyaName 等显示变量写成了独立角色。
            actor = names.get(name_key(_display_name(old)))
            if actor and 'name' not in manual_fields(old):
                old.pop('name')
        if not actor and has_edits(old):
            # 当前安装缺少声明时保留旧字段，不用空的自动别名覆盖上次结果。
            if not old.get('manual_aliases') and not old.get('manual_name'):
                separate.append(old)
                continue
            actor = var
            cards[actor] = {'var': var, 'speaker_id': actor, 'aliases': []}
            primary[var] = actor
        if not actor:
            continue
        if actor in by_actor:
            if var == by_actor[actor].get('var'):
                separate.append(old)
            else:
                _merge_edits(by_actor[actor], old)
            continue
        by_actor[actor] = old
        if old.get('manual_name'):
            manual.add(var)
        for alias in old.get('manual_aliases') or []:
            manual.add(alias)
            previous = primary.get(alias)
            if previous and previous != actor and previous in cards:
                cards.pop(previous)
                if previous in by_actor:
                    _merge_edits(old, by_actor.pop(previous))
                primary.update({key: actor for key, value in primary.items() if value == previous})
                names.update({key: actor for key, value in names.items() if value == previous})
            primary[alias] = actor

    for alias, actor in primary.items():
        if alias != cards[actor].get('var'):
            cards[actor]['aliases'].append(alias)
    for actor, source in cards.items():
        cards[actor] = merge_card(source, by_actor.get(actor))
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
            if actor not in cards:
                source = dict(speaker_id=actor, var='', name=original, aliases=[])
                cards[actor] = merge_card(source, inline.pop(actor, None))
            if var and not cards[actor].get('var'):
                cards[actor]['position_name'] = True
            names.setdefault(name_key(original), actor)
        if actor:
            name = cards[actor].get('name') or original or var
            if original != name:
                entry.setdefault('context_speaker', original or '未知人物')
            entry.update(speaker=name, speaker_id=actor, speaker_known=True)
        elif var and not original:
            entry.setdefault('context_speaker', '未知人物')
            entry.update(speaker=var, speaker_known=False)
        entry['speaker_var'] = var
    active = {entry.get('speaker_id') for entry in entries}
    separate.extend(card for card in inline.values() if has_edits(card) or not card.get('position_name'))
    return [card for actor, card in cards.items() if actor in active or has_edits(card)] + separate
