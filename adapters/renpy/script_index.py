"""Resolve loose and packaged scripts by logical path before collecting characters."""
import os
import re
from pathlib import Path

from core.common import unique_source_texts
from .extractor import SKIP_DIRS, extract_renpy_game
from .localization import TranslationTable, is_translation_path
from .rpyc_reader import parse_compiled, read_rpa_archive


def script_index(game_dir, *, translations_only=False):
    files, archives, issues = {}, [], []
    budget = 128 << 20
    for root, dirs, names in os.walk(game_dir):
        dirs[:] = sorted(d for d in dirs if d.lower() not in SKIP_DIRS or
                         (translations_only and d.lower() == 'tl' and Path(root) == Path(game_dir)))
        for name in sorted(names):
            path = Path(root, name)
            rel = path.relative_to(game_dir).as_posix()
            if path.suffix.lower() == '.rpa':
                archives.append(path)
            if path.suffix.lower() not in ('.rpy', '.rpyc') or name.lower().startswith('00_nexttrans'):
                continue
            if translations_only and not is_translation_path(rel):
                continue
            try:
                limit = min(budget, 16 << 20)
                with path.open('rb') as stream:
                    data = stream.read(limit + 1)
                if len(data) > limit or len(files) >= 10000:
                    raise ValueError('脚本读取上限')
                files[rel.lower()] = rel, data
                budget -= len(data)
            except (OSError, ValueError) as exc:
                issues.append(dict(file=rel, reason=str(exc)))
    for path in archives:
        for rel, data in read_rpa_archive(path, issues, budget, translations_only=translations_only):
            budget -= len(data)
            if len(files) >= 10000:
                issues.append(dict(file=rel, reason='脚本数量上限'))
                break
            files.setdefault(rel.lower(), (rel, data))
    sources, compiled = {}, {}
    for lower, (rel, data) in files.items():
        if lower.endswith('.rpyc'):
            compiled[rel] = data
        else:
            try:
                sources[rel] = data.decode('utf-8-sig').splitlines(keepends=True)
            except UnicodeError as exc:
                issues.append(dict(file=rel, reason=str(exc)))
    return sources, compiled, issues


def _extra(rel):
    return re.fullmatch(r'(trailer|preview|test(?:_.*)?|debug)', Path(rel).stem, re.I)


def extract_scripts(game_dir, glossary, *, translations=None):
    sources, compiled, issues = script_index(game_dir)
    excluded = sorted(rel for rel in sources if _extra(rel))
    story = {rel: lines for rel, lines in sources.items() if rel not in excluded}
    if translations is None:
        translations = TranslationTable(game_dir)
    translations.add_sources(story)
    issues.extend(issue for issue in translations.issues if issue.get('stage') != 'rpa_read')
    stems = {name[:-4].lower() for name in sources}
    duplicate, standalone = {}, {}
    for rel, data in compiled.items():
        if rel[:-5].lower() in stems or _extra(rel):
            duplicate[rel] = data
        else:
            standalone[rel] = data
    # Compare shadowed bytecode for review only. Its lines never enter the translation queue.
    failures = []
    shadow = parse_compiled(duplicate, glossary, failures, translations=translations)
    recovered = [i['file'] for i in failures if not _extra(i['file']) and i['file'][:-5].lower() in stems]
    unread = []
    candidates = {}
    other = parse_compiled(standalone, glossary, unread, candidates=candidates, translations=translations, embedded=True)
    other['cast_candidates'] = candidates
    result = extract_renpy_game(game_dir, glossary, sources=story, compiled=other['glossary'])
    audit = result['audit']
    audit['tl_imported'] = translations.apply(story, result, other)
    audit['alias_source'] = 'rpyc_partial' if standalone else 'source'
    all_failures = failures + unread + issues
    raw = set(unique_source_texts(result['contexts'], result['ui']))
    differences = [dict(file=e.get('file', ''), text=e['text'], reason='仅编译件 UI')
                   for e in shadow['ui']['items'] if not _extra(e['file']) and e['text'] not in raw]
    for scene in shadow['contexts']['scenes']:
        if _extra(scene['file']):
            continue
        for entry in scene['entries']:
            if entry['text'] not in raw:
                differences.append(dict(file=entry['id'], text=entry['text'], reason='仅编译件正文'))
    count = other['rpyc_files'] + shadow['rpyc_files']
    audit.update(rpyc_files=count, rpyc_failed=all_failures, rpyc_failed_count=len(all_failures),
                 sources=sorted(story), excluded=excluded, recovered=recovered, unread=unread + issues,
                 differences=differences, compiled=len(compiled),
                 audit_missed=audit['missed_count'] + len(all_failures))
    return result, other
