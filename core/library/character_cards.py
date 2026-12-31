"""作品级人设。card_id 标识一张卡，var / speaker_id 只用于关联剧本。"""
from collections import defaultdict
import hashlib
import json
from uuid import uuid4

from core.common import load_json, save_json
from .project_lifecycle import ProjectConflict


EDITABLE = ('name', 'note', 'aliases', 'manual_aliases', 'zh', 'style', 'relations',
            'tone', 'pronoun', 'catchphrase')
SOURCE_FIELDS = ('name', 'note', 'aliases')


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def identify_cards(rows):
    """旧行首次读取只补内存标识。即使内容完全一致，也按行保留。"""
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError('人设数据格式错误，请检查人设文件')
    cards = []
    seen = set()
    for index, row in enumerate(rows):
        if any(row.get(k) is not None and not isinstance(row[k], str) for k in ('var', 'speaker_id')):
            raise ValueError('人设角色编号格式错误')
        key = row.get('card_id')
        if not isinstance(key, str) or not key.strip():
            key = 'legacy_' + _digest([index, row])[:32]
        if key in seen:
            raise ProjectConflict('人设卡编号重复，请核对后再保存', 'duplicate_card_id')
        seen.add(key)
        cards.append({**row, 'card_id': key})
    return cards


def manual_fields(card):
    fields = set(card.get('manual_fields') or [])
    if card.get('manual_name'):
        fields.add('name')
    # 兼容旧客户端及直接编辑 JSON。空字符串和空数组也是有效的人工修改。
    for field, value in (card.get('auto_fields') or {}).items():
        if field in card and card[field] != value:
            fields.add(field)
    return fields


def _protect(card, fields):
    if fields:
        card['manual_fields'] = sorted(fields)
    if 'name' in fields:
        card['manual_name'] = True
    conflicts = {k: v for k, v in (card.get('field_conflicts') or {}).items() if k not in fields}
    if conflicts:
        card['field_conflicts'] = conflicts
    else:
        card.pop('field_conflicts', None)
    return card


def read_cards(proj):
    with proj.write_scope():
        rows = load_json(proj.glossary_path, [])
        return {'glossary': identify_cards(rows), 'revision': _digest(rows)}


def _variable(card):
    var = card.get('var') or ''
    speaker = card.get('speaker_id') or ''
    if var.startswith('actor_') and speaker.startswith('actor_') and var != speaker:
        raise ProjectConflict('角色编号冲突，请核对人设卡', 'card_identity_changed')
    return var or speaker


def save_cards(proj, rows, revision=None):
    with proj.write_scope():
        current = read_cards(proj)
        if revision is not None and revision != current['revision']:
            raise ProjectConflict('人设已更新，请重新打开人设核对后保存', 'glossary_changed')
        by_id = {card['card_id']: card for card in current['glossary']}
        by_var = defaultdict(list)
        for card in current['glossary']:
            if var := _variable(card):
                by_var[var].append(card)
        result = []
        incoming_cards = identify_cards(rows)
        for row, incoming in zip(rows, incoming_cards):
            old = by_id.get(incoming['card_id'])
            # 旧客户端仅回传 var，且只能匹配唯一变量。
            matches = by_var.get(_variable(row), [])
            if not row.get('card_id') and len(matches) == 1:
                old = matches[0]
                incoming['card_id'] = old['card_id']
            if matches and not old:
                raise ProjectConflict('角色编号已关联其他人设卡，请重新核对', 'card_identity_changed')
            if old and any(k in row and row[k] != old.get(k) for k in ('var', 'speaker_id')):
                raise ProjectConflict('人设卡与角色编号冲突，请重新核对', 'card_identity_changed')
            old = old or {}
            card = {**old, **incoming}
            fields = manual_fields(old) | manual_fields(card)
            fields.update(k for k in EDITABLE if k in row and row[k] != old.get(k))
            result.append(_protect(card, fields))
        # 旧客户端按 var 找回编号后，再次校验，避免两行指向同一张卡。
        if len({card['card_id'] for card in result}) != len(result):
            raise ProjectConflict('人设卡编号重复，请核对后再保存', 'duplicate_card_id')
        save_json(proj.glossary_path, result)
        return {'result': {'saved': len(result)}, 'glossary': result, 'revision': _digest(result)}


def merge_card(source, old=None):
    """仅有上次自动值作证的字段可随源变更。来源不明时保留旧值及本次候选。"""
    old = old or {}
    card = {**old, **source}
    if 'card_id' not in card:
        card['card_id'] = uuid4().hex
    for field in ('zh', 'style', 'relations'):
        card[field] = old.get(field, '')
    fields = manual_fields(old)
    auto = dict(old.get('auto_fields') or {})
    conflicts = {}
    for key in SOURCE_FIELDS:
        if key not in source:
            continue
        if key in fields or (key in old and key not in auto):
            card[key] = old.get(key, source[key])
            if key not in fields and card[key] != source[key]:
                conflicts[key] = source[key]
        else:
            auto[key] = source[key]
    card['auto_fields'] = auto
    card['field_conflicts'] = conflicts
    return _protect(card, fields)


def has_edits(card):
    return bool(manual_fields(card) or card.get('previous_edits') or 'name' in (card.get('field_conflicts') or {})
                or any(card.get(k) for k in ('zh', 'style', 'relations', 'manual_aliases',
                                             'tone', 'pronoun', 'catchphrase'))
                or (card.get('note') and 'note' not in (card.get('auto_fields') or {})))


def merge_cast(sources, saved, *, active=None):
    """按非空引擎变量合并，无法唯一匹配的旧卡逐张保留。"""
    saved = identify_cards(saved)
    by_var = defaultdict(list)
    for old in saved:
        if var := _variable(old):
            by_var[var].append(old)
    seen = set()
    result = []
    for source in sources:
        var = source['var']
        if var in seen:
            raise ValueError(f'提取到重复角色编号 {var}，请核对角色数据')
        seen.add(var)
        matches = by_var.get(var, [])
        if len(matches) > 1:
            result.extend(matches)
            continue
        old = matches[0] if matches else None
        card = merge_card(source, old)
        if active is None or var in active or has_edits(card):
            result.append(card)
    for old in saved:
        if _variable(old) in seen:
            continue
        if active is None or not old.get('var') or has_edits(old):
            result.append(old)
    return result
