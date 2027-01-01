"""Stage adapter output away from live files and publish an installation snapshot."""
from contextlib import contextmanager
import hashlib
import logging
import os
from pathlib import Path
import tempfile
import time

from core.common import load_json, save_json, unique_source_texts
from .installations import _make_install_id, _primary_installation
from .recovery import importing
from .storage_migration import CrossMediaJournal
from .text_structure import annotate


def fingerprint(directory, engine):
    """Hash the ordered input inventory, excluding volatile saves and loader products."""
    extensions = {
        'renpy': ('.rpy', '.rpyc', '.rpa'), 'rpgmaker': ('.json', '.js'),
        'rpgmaker_rgss': ('.rgssad', '.rgss2a', '.rgss3a', '.rvdata', '.rvdata2', '.rxdata'),
        'tyrano': ('.ks', '.asar', '.nw'), 'unity': ('.assets', '.bundle', '.unity3d', '.ab', '.txt', '.json', '.csv', '.tsv'),
        'godot': ('.exe', '.pck', '.tscn', '.gd', '.csv', '.po', '.tres', '.dtl'),
        'nscripter': ('.txt', '.dat', '.nsa', '.ns2', '.ns3', '.sar', '.json'),
        'kirikiri': ('.ks', '.xp3', '.scn', '.exe', '.json'),
        'wolf': ('.wolf', '.mps', '.dat', '.txt', '.json', '.csv'),
    }.get(engine, ('.json', '.csv', '.txt', '.xml', '.po', '.ini', '.yaml', '.tsv'))
    h = hashlib.sha256(engine.encode())
    for folder, dirs, files in os.walk(directory):
        dirs[:] = sorted(d for d in dirs if d.lower() not in ('cache', 'saves', 'save', 'logs', '__pycache__'))
        for name in sorted(files):
            low = name.lower()
            mtool = low.startswith('manualtransfile') and low.endswith('.json')
            if not (mtool or low.endswith(extensions)) or low.startswith(('nexttrans', '00_nexttrans')):
                continue
            path = os.path.join(folder, name)
            try:
                stat = os.stat(path)
                h.update(f'{os.path.relpath(path, directory)}:{stat.st_size}:{stat.st_mtime_ns}'.encode('utf-8', 'replace'))
                with open(path, 'rb') as source:
                    h.update(source.read(4096))
                    if stat.st_size > 4096:
                        source.seek(-4096, 2)
                        h.update(source.read())
            except OSError:
                h.update(b'missing')
    return h.hexdigest()


@contextmanager
def transaction(proj, paths):
    journal = CrossMediaJournal(proj.dir, 'extract_snapshot').begin(paths)
    try:
        yield
        journal.commit()
    except Exception:
        journal.rollback()
        raise
    finally:
        if not os.path.exists(journal.journal_path):
            for file in filter(None, journal.backups.values()):
                try:
                    Path(file).unlink(missing_ok=True)
                except OSError:
                    logging.getLogger(__name__).warning('提取备份清理失败 %s', file)


class _Stage:
    def __init__(self, directory, meta, proj):
        self.project = proj
        self.dir = directory
        self.meta = meta
        self.additions = {}
        for kind in ('contexts', 'ui', 'audit', 'glossary'):
            setattr(self, kind + '_path', os.path.join(directory, kind + '.json'))

    def load_cache(self):
        return self.project.load_cache()

    def extracted_sources(self):
        return self.project.extracted_sources()

    def save_cache(self, mapping):
        self.additions.update(mapping)

    def update_cache(self, mapping, **kwargs):
        self.additions.update(mapping)


class _Cancelled(Exception):
    pass


def extract_snapshot(adapter, proj, directory, progress, stop, *, review=None):
    if not hasattr(proj, 'cache_db_path'):
        return adapter._extract(proj, directory, progress, stop)
    meta = proj.meta
    key = _make_install_id(directory)
    signature = fingerprint(directory, adapter.name)
    try:
        with tempfile.TemporaryDirectory(prefix='kd-extract-') as folder:
            stage = _Stage(folder, meta, proj)
            glossary = load_json(proj.glossary_path, [])
            save_json(stage.glossary_path, glossary)
            result = adapter._extract(stage, directory, progress, stop)
            if stop and stop.is_set():
                return {}
            if result.get('skipped') or not os.path.isfile(stage.contexts_path):
                return result
            contexts = load_json(stage.contexts_path)
            ui = load_json(stage.ui_path)
            audit = load_json(stage.audit_path)
            coverage = result.get('coverage_summary') or annotate(contexts, ui, audit, directory)
            for snapshot in (contexts, ui, audit):
                snapshot['fingerprint'] = signature
            result['coverage_summary'] = coverage
            with importing(proj):
                current = proj.meta
                if (current.get('game_dir') != meta.get('game_dir') or current.get('engine') != meta.get('engine')
                        or current.get('installation_revision', 0) != meta.get('installation_revision', 0)
                        or current.get('active_installation_id') != meta.get('active_installation_id')
                        or (current.get('game_dir') and _make_install_id(current['game_dir']) != key)
                        or fingerprint(directory, adapter.name) != signature):
                    raise ValueError('提取期间安装、引擎或源文件改变，请重新提取')
                proj._bind_extraction_files(current)
                if load_json(proj.glossary_path, []) != glossary:
                    raise ValueError('提取期间人设已修改，请重新提取')
                if stop and stop.is_set():
                    return {}
                from .runtime_sources import merge_snapshot_runtime, read_runtime
                runtime = read_runtime(proj)
                old = set(proj.extracted_sources())
                static = unique_source_texts(contexts, ui)
                previous_static = old.difference(runtime['texts'])
                if previous_static and (not static or ((coverage.get('unread') or result.get('failed_count')) and previous_static.difference(static))):
                    raise ValueError('部分脚本未读或结果为空，已保留上次成功快照')
                for item in ui.get('items', []):
                    if item.get('type') == 'unity_txt':
                        runtime['texts'][item['text']] = item['file']
                merge_snapshot_runtime(contexts, ui, coverage, runtime)
                audit['coverage'] = audit['coverage_summary'] = coverage
                new = set(unique_source_texts(contexts, ui)) - old
                coverage['added_characters'] = sum(map(len, new))
                coverage['added_sources'] = len(new)
                from .translation_sources import prepare_translations
                from .text_updates import compare_snapshot
                writes, covered = prepare_translations(proj, contexts, ui, audit, stage, directory)
                if stage.additions:
                    extras = set(stage.additions).difference(unique_source_texts(contexts, ui))
                    existing = proj.get_cached_many(extras)
                    for src in extras:
                        if not existing.get(src):
                            writes['imported'][src] = stage.additions[src]
                compare_snapshot(proj, contexts, ui, audit, coverage)
                result.update(existing_chinese=len(covered), missing=audit['missing'])
                coverage['has_mtool'] = audit['has_mtool']
                pending = len(new.difference(covered))
                result['review_budget'] = pending >= 500 and pending > len(old)
                reports = dict(current.get('text_extractions', {}))
                now = int(time.time())
                reports[key] = dict(at=now, engine=adapter.name, fingerprint=signature,
                                    coverage_summary=coverage, reason=result.get('reason', ''))
                paths = [proj.contexts_path, proj.ui_path, proj.audit_path, proj.glossary_path, proj.meta_path]
                if runtime['texts']:
                    paths.append(proj.runtime_path)
                if writes:
                    paths.append(proj.cache_db_path)
                from . import extraction_review
                if review:
                    preview = extraction_review.compare(proj, current, contexts, ui,
                                                        load_json(stage.glossary_path, []), signature)
                    if review == 'preview':
                        return {'review': preview, 'skipped': True}
                    if review != preview['token']:
                        raise ValueError('提取预览已过期，请重新核对')
                backup = extraction_review.undo_file(proj)
                if review or backup.exists():
                    paths.append(str(backup))
                with transaction(proj, paths):
                    if review:
                        checksum = extraction_review.save_previous(proj, current, key)
                    else:
                        backup.unlink(missing_ok=True)
                    save_json(proj.contexts_path, contexts, indent=None)
                    save_json(proj.ui_path, ui, indent=None)
                    if runtime['texts']:
                        save_json(proj.runtime_path, runtime)
                    save_json(proj.audit_path, audit)
                    # 暂存区已含旧卡，由适配器按角色来源合并，提交时保留完整列表。
                    chars = load_json(stage.glossary_path, glossary)
                    save_json(proj.glossary_path, chars)
                    for source, additions in writes.items():
                        proj.update_cache(additions, source=source, respect_locked=True, return_dict=False)
                    undo = None
                    if review:
                        updated = {**current, 'text_extractions': reports}
                        undo = dict(installation=key, state=extraction_review.state(proj, updated),
                                    digest=checksum, token=review)
                    proj.save_meta(text_extractions=reports, extraction_undo=undo, last_extract_at=now,
                                   last_extract_reason=reports[key]['reason'],
                                   text_primary_installation=_primary_installation(current) or key)
                    if stop and stop.is_set():
                        raise _Cancelled()
                return result
    except _Cancelled:
        return {}
    except Exception as exc:
        raise ValueError(f'安装 {key} 提取失败：{exc}') from exc
