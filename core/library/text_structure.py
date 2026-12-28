"""Installation positions and attribution never change exact source-text cache keys."""
from collections import Counter
import re

from core.models import ExtractedText
from .installations import _make_install_id

ROLES = {'narration': '旁白', 'choice': '选项', 'menu_choice': '选项', 'centered': '系统',
         'extend': '续句', 'message': '消息', 'dialogue': '未知人物', 'runtime': '运行期',
         'generic_text': '未判定'}


def role_of(entry, ui=False):
    raw = entry.get('type')
    if raw == 'dialogue':
        return entry.get('speaker') or '未知人物'
    return ROLES.get(raw, '界面' if ui or str(raw).startswith('ui_') else '系统')


def position(entry, key, engine, scene, sequence, ordinal, *, ui=False, previous=''):
    raw = entry.get('type', 'unknown')
    role = role_of(entry, ui)
    kind = {'menu_choice': 'choice', 'message': 'system', 'centered': 'system',
            'extend': 'narration', 'runtime': 'unknown', 'generic_text': 'unknown'}.get(raw, raw)
    if kind not in ('choice', 'dialogue', 'system', 'narration', 'unknown'):
        kind = 'ui' if role == '界面' else 'system'
    if raw == 'extend' and previous:
        role = previous
    if raw.startswith(('unity_', 'godot_', 'mtool')):
        kind, role = 'unknown', '未判定'
    file = entry.get('file') or scene.get('file') or 'UI'
    sid = scene['scene_id']
    label = scene.get('label') or sid
    node = entry.get('node', entry.get('id') or ordinal)
    known = kind == 'dialogue' and bool(entry.get('speaker')) and entry.get('speaker_known', True)
    actor = entry.get('speaker_var') or 'name:' + role
    origin = {'runtime': 'runtime', 'unity_txt': 'runtime', 'mtool': 'imported'}.get(raw, 'static')
    record = ExtractedText(id=f'{key}:{sid}:{node}:{ordinal}', engine=engine, text=entry['text'],
                           file_path=file, scene_id=sid, line=entry.get('line'), speaker=entry.get('speaker'),
                           speaker_id=actor if known else None, kind=kind, order=sequence,
                           order_in_scene=ordinal, origin=origin)
    if raw.endswith('mtool'):
        origin = 'imported'
    entry.setdefault('dst', '')
    entry.setdefault('speaker', None)
    entry.setdefault('speaker_var', None)
    entry.update(role=role, scene_id=sid, label=label, scene_label=label, chapter=scene.get('chapter'),
                 file=file, sequence=sequence, ordinal=ordinal, position=record.line or node,
                 position_id=record.id, kind=kind, raw_type=raw, speaker_known=known,
                 speaker_id=record.speaker_id, order=sequence, order_in_scene=ordinal, origin=origin,
                 location=dict(file=file, line=record.line, node=node, branch=entry.get('branch'), indent=entry.get('indent'),
                             conditions=entry.get('conditions')), gap=None)
    entry.setdefault('source', entry['location'])
    if kind == 'dialogue' and not known:
        entry['gap'] = 'unknown_speaker'
    return role


def annotate(contexts, ui, audit, directory):
    key = _make_install_id(directory)
    contexts['installation_id'] = ui['installation_id'] = audit['installation_id'] = key
    contexts['schema_version'] = ui['schema_version'] = 2
    counts, actors, files, kinds, people = (Counter() for _ in range(5))
    sequence = 0
    engine = contexts.get('engine', '')
    seen = Counter()
    unknown = []

    def count(entry):
        files[entry['file']] += 1
        counts[entry['raw_type']] += 1
        kinds[entry['kind']] += 1
        if entry['kind'] == 'dialogue':
            actors[entry['role']] += 1
            if entry['speaker_id']:
                people[entry['speaker_id']] += 1
            elif len(unknown) < 50:
                unknown.append(dict(file=entry['file'], position=entry['position'], name=entry.get('speaker_raw')))

    for number, scene in enumerate(contexts.get('scenes', [])):
        sid = scene.get('scene_id') or scene.get('id') or scene.get('label') or f'scene_{number}'
        seen[sid] += 1
        scene['scene_id'] = sid if seen[sid] == 1 else f'{sid}:{seen[sid]}'
        scene.setdefault('label', sid)
        file = scene.get('file') or ''
        if match := re.match(r'(?i)(?:chapter[ _-]*)?(\d+)', file):
            scene['chapter'] = match[1]
        if match := re.search(r'Map(\d+).*::ev(\d+)_p(\d+)', sid):
            scene.update(zip(('map_id', 'event_id', 'page'), map(int, match.groups())))
        last = ''
        for index, entry in enumerate(scene.get('entries', []), 1):
            sequence += 1
            last = position(entry, key, engine, scene, sequence, index, previous=last)
            count(entry)
    per_file = Counter()
    for entry in ui.get('items', []):
        file = entry.get('file') or 'UI'
        per_file[file] += 1
        sequence += 1
        position(entry, key, engine, dict(scene_id='UI:' + file, label='界面'), sequence, per_file[file], ui=True)
        count(entry)
    failures = audit.setdefault('failed_files', audit.get('rpyc_failed', []))
    missed = audit.get('missed_count')
    if missed is None:
        audit['audit_note'] = '尚无独立脚本漏句审计，详见来源统计'
    result = dict(dialogue=kinds['dialogue'], narration=counts['narration'], choices=kinds['choice'],
                  messages=counts['message'], system=kinds['system'] - counts['message'], continuation=counts['extend'],
                  ui=kinds['ui'], actors=dict(actors), source_counts=dict(files), by_kind=dict(kinds),
                  unknown_speaker=kinds['dialogue'] - people.total(), unknown_samples=unknown,
                  failed=len(failures), failures=failures[:100], missed=missed, samples=audit.get('samples', [])[:100])
    result['scan'] = audit.get('scan') or {k: audit[k] for k in ('ks_files', 'iscript_blocks', 'image_commands', 'scanned_files') if k in audit}
    if 'compiled' in audit:
        result.update(scripts=len(audit['sources']), compiled=audit['compiled'], read=audit['rpyc_files'],
                      recovered=audit['recovered'], unread=audit['unread'], excluded=audit['excluded'],
                      differences=audit['differences'][:50])
    contexts.setdefault('stats', {}).update(by_kind=dict(kinds), by_speaker=dict(people),
        gaps=dict(failed=len(failures), missed=missed, unknown_speaker=result['unknown_speaker']))
    audit['coverage_summary'] = result
    return result
