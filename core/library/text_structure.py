"""Installation positions and attribution never change exact source-text cache keys."""
from collections import Counter
import re

from core.models import ExtractedText
from .installations import _make_install_id

ROLES = {'narration': '旁白', 'choice': '选项', 'menu_choice': '选项', 'centered': '系统',
         'extend': '续句', 'message': '消息', 'dialogue': '未知人物', 'runtime': '运行期',
         'generic_text': '未判定', 'author_note': '作者提示'}


def role_of(entry, ui=False):
    if entry.get('role_override'):
        return entry['role_override']
    raw = entry.get('type')
    if raw == 'dialogue':
        return entry.get('speaker') if entry.get('speaker_known', bool(entry.get('speaker'))) else '未知人物'
    return ROLES.get(raw, '界面' if ui or str(raw).startswith('ui_') else '系统')


def position(entry, key, engine, scene, sequence, ordinal, *, ui=False, previous=''):
    raw = entry.get('type', 'unknown')
    role = role_of(entry, ui)
    kind = {'menu_choice': 'choice', 'message': 'system', 'centered': 'narration',
            'extend': 'narration', 'runtime': 'unknown', 'generic_text': 'unknown'}.get(raw, raw)
    if kind not in ('choice', 'dialogue', 'system', 'narration', 'unknown'):
        kind = 'ui' if role == '界面' else 'system'
    if raw == 'extend' and previous:
        role = previous
    if raw.startswith('unity_'):
        kind, role = 'unknown', '未判定'
        if raw != 'unity_text_asset' or entry.get('kind') in (None, 'unknown'):
            entry.setdefault('context_speaker', '未判定')
    elif raw.startswith(('godot_', 'mtool')):
        kind, role = 'unknown', '未判定'
    if entry.get('kind') in ('dialogue', 'narration', 'choice', 'ui', 'system', 'unknown'):
        kind = entry['kind']
        role = role_of({**entry, 'type': kind}, kind == 'ui') if kind != 'unknown' else '未判定'
    file = (entry.get('file') or scene.get('file') or 'UI').replace(chr(92), '/')
    sid = scene['scene_id']
    label = scene.get('label') or sid
    node = entry.get('node')
    known = kind == 'dialogue' and bool(entry.get('speaker')) and entry.get('speaker_known', True)
    actor = entry.get('speaker_id') or 'name:' + role
    origin = {'runtime': 'runtime', 'unity_txt': 'runtime', 'unity_mtool': 'imported',
              'mtool': 'imported'}.get(raw, 'static')
    identifier = node if node is not None else entry.get('line') or entry.get('id') or ordinal
    # Filtering or recovering a row can change reading order while old links still use its original ordinal.
    position_ordinal = entry.get('position_ordinal', ordinal)
    record = ExtractedText(id=f'{key}:{sid}:{identifier}:{position_ordinal}', engine=engine, text=entry['text'],
                           file_path=file, scene_id=sid, line=entry.get('line'), speaker=entry.get('speaker'),
                           speaker_id=actor if known else None, kind=kind, order=sequence,
                           order_in_scene=ordinal, origin=origin)
    if raw.endswith('mtool'):
        origin = 'imported'
    entry.setdefault('dst', '')
    entry.setdefault('speaker', None)
    entry.setdefault('speaker_var', None)
    entry.update(role=role, scene_id=sid, label=label, scene_label=label, chapter=scene.get('chapter'),
                 file=file, sequence=sequence, ordinal=ordinal, position=identifier,
                 position_id=record.id, kind=kind, raw_type=entry.get('raw_type', raw), speaker_known=known,
                 speaker_id=record.speaker_id, order=sequence, order_in_scene=ordinal, origin=origin,
                 location=dict(file=file, line=record.line, node=node, branch=entry.get('branch'), indent=entry.get('indent'),
                             conditions=entry.get('conditions')), gap=None)
    legacy_source = entry.get('source')
    if isinstance(legacy_source, str):
        entry.setdefault('raw_source', legacy_source)
    entry['source'] = {**entry['location'], **(legacy_source if isinstance(legacy_source, dict) else {})}
    if isinstance(legacy_source, str):
        entry['source']['archive'] = legacy_source
    if kind == 'dialogue' and not known:
        entry['gap'] = {'kind': 'unknown_speaker', 'name': entry.get('speaker_raw') or entry.get('speaker_var')}
    return role


def audit_gaps(audit, failures):
    gaps = list(audit.get('gaps', []))
    for item in failures:
        if 'limit' in item.get('reason', '') or '上限' in item.get('reason', ''):
            gaps.append(dict(item, kind='truncated', count=1))
    for file in audit.get('unread_archives', []):
        if not any(item['file'] == file for item in failures):
            gaps.append(dict(file=file, kind='unparsed_segment', reason='未读封包', count=1))
    for detail in audit.get('scripts', []):
        if isinstance(detail, dict) and detail.get('malformed'):
            gaps.append(dict(file=detail['file'], kind='unparsed_segment', count=detail['malformed']))
    for group, counts in (audit.get('scan') or {}).get('types', {}).items():
        limit = counts.get('limited', 0) + counts.get('oversized', 0)
        if limit:
            gaps.append(dict(file=group, kind='truncated', reason='扫描数量或大小上限', count=limit))
    asset_scan = (audit.get('scan') or {}).get('scan', {})
    for key in ('limited', 'oversized', 'item_limit'):
        if asset_scan.get(key):
            gaps.append(dict(kind='truncated', reason=f'TextAsset {key}', count=int(asset_scan[key])))
    for key, reason in (('iscript_blocks', '未执行 iscript 脚本块'), ('unparsed_plugins', '未识别的插件指令')):
        if audit.get(key):
            gaps.append(dict(kind='unparsed_segment', reason=reason, count=audit[key]))
    return gaps


def annotate(contexts, ui, audit, directory):
    key = _make_install_id(directory)
    contexts['installation_id'] = ui['installation_id'] = audit['installation_id'] = key
    contexts['schema_version'] = ui['schema_version'] = 2
    counts, actors, files, kinds, people = (Counter() for _ in range(5))
    sequence = 0
    engine = contexts.get('engine', '')
    seen, previous_ids = Counter(), Counter()
    scene_ids = set()
    unknown, speaker_names = [], {}
    unity_sources = set()

    def count(entry):
        files[entry['file']] += 1
        counts[entry.get('type', 'unknown')] += 1
        kinds[entry['kind']] += 1
        if entry['kind'] == 'dialogue':
            actors[entry['role']] += 1
            if entry['speaker_id']:
                people[entry['speaker_id']] += 1
                speaker_names[entry['speaker_id']] = entry['speaker']
            elif len(unknown) < 50:
                unknown.append(dict(file=entry['file'], position=entry['position'], name=entry['gap']['name']))

    for number, scene in enumerate(contexts.get('scenes', [])):
        sid = scene.get('scene_id') or scene.get('id') or scene.get('label') or f'scene_{number}'
        file = (scene.get('file') or 'script').replace(chr(92), '/')
        label = scene.get('label') or sid.split('::', 1)[-1]
        canonical = sid if sid.startswith(file + '::') else f'{file}::{label}'
        seen.setdefault(canonical, 1)
        previous_ids[sid] += 1
        candidate = canonical
        while candidate in scene_ids:
            seen[canonical] += 1
            candidate = f'{canonical}:{seen[canonical]}'
        scene_ids.add(candidate)
        scene['scene_id'] = candidate
        legacy_id = sid if previous_ids[sid] == 1 else f'{sid}:{previous_ids[sid]}'
        if legacy_id != scene['scene_id']:
            scene['context_scene_id'] = legacy_id
        scene.update(label=label, file=file)
        if match := re.match(r'(?i)(?:chapter[ _-]*)?(\d+)', file):
            scene['chapter'] = match[1]
        # Wolf map filenames are arbitrary, even when they resemble an RPG Maker map ID.
        if not file.lower().endswith('.mps') and (match := re.search(r'Map(\d+).*::ev(\d+)_p(\d+)', sid)):
            scene.update(zip(('map_id', 'event_id', 'page'), map(int, match.groups())))
        last = ''
        for index, entry in enumerate(scene.get('entries', []), 1):
            sequence += 1
            last = position(entry, key, engine, scene, sequence, index, previous=last)
            count(entry)
    per_file = Counter()
    for entry in ui.get('items', []):
        file = (entry.get('file') or 'UI').replace(chr(92), '/')
        label = entry.get('asset') or '界面'
        scene_id = f'{file}::{label}'
        per_file[scene_id] += 1
        sequence += 1
        position(entry, key, engine, dict(scene_id=scene_id, label=label), sequence, per_file[scene_id], ui=True)
        count(entry)
        if entry['raw_type'].startswith('unity_'):
            unity_sources.add(entry['text'])
    failures = [dict(item, stage=item.get('stage') or 'read', recovered=item['file'] in audit.get('recovered', []))
                if isinstance(item, dict) else dict(file=str(item), stage='read', reason='读取失败')
                for item in audit.get('failed_files', audit.get('rpyc_failed', []))]
    audit['failed_files'] = failures
    missed = audit.setdefault('missed_count', None)
    samples = audit.setdefault('samples', [])
    if missed is None:
        audit.setdefault('audit_note', '尚无独立脚本漏句审计，详见来源统计')
    gaps = audit_gaps(audit, failures)
    audit['gaps'] = gaps
    narration = kinds['narration'] - counts['centered'] - counts['extend']
    result = dict(dialogue=kinds['dialogue'], narration=narration, choices=kinds['choice'],
                  messages=counts['message'], system=kinds['system'] - counts['message'], continuation=counts['extend'],
                  ui=kinds['ui'], actors=dict(actors), source_counts=dict(files), by_kind=dict(kinds),
                  unknown_speaker=kinds['dialogue'] - people.total(), unknown_samples=unknown,
                  failed=len(failures), failures=failures[:100], missed=missed, samples=samples[:100],
                  total_positions=sequence, by_speaker=dict(people), speaker_names=speaker_names,
                  gaps=gaps[:100], audit_note=audit.get('audit_note'))
    result['scan'] = audit.get('scan') or {k: audit[k] for k in ('ks_files', 'iscript_blocks', 'image_commands', 'scanned_files') if k in audit}
    if unity_sources:
        result['unity_text'] = dict(unique=len(unity_sources), xunity=counts['unity_txt'],
                                    mtool=counts['unity_mtool'], text_asset=counts['unity_text_asset'])
    if 'compiled' in audit:
        result.update(scripts=len(audit['sources']), compiled=audit['compiled'], read=audit['rpyc_files'],
                      recovered=audit['recovered'], unread=audit['unread'], excluded=audit['excluded'],
                      differences=audit['differences'][:50], audit_missed=audit['audit_missed'])
    contexts.setdefault('stats', {}).update(by_kind=dict(kinds), by_speaker=dict(people),
        gaps=dict(failed=len(failures), missed=missed, unknown_speaker=result['unknown_speaker'],
                  truncated=sum(gap.get('count', 1) for gap in gaps if gap['kind'] == 'truncated'),
                  unparsed=sum(gap.get('count', 1) for gap in gaps if gap['kind'] == 'unparsed_segment')))
    audit['coverage'] = audit['coverage_summary'] = result
    return result
