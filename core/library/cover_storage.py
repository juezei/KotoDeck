"""Publish a decoded cover without replacing the file referenced by the current metadata."""

from contextlib import contextmanager
import hashlib
import io
import json
import logging
import os
import re
import tempfile
import uuid

from core.library.project_cache import get_cache_lock

MAX_COVER_BYTES = 10 * 1024 * 1024
_LOG = logging.getLogger(__name__)
_manual_downloads: dict[str, object] = {}


def is_sample_image(name: str) -> bool:
    """样片即使带有 title、cover 等关键词也只能由用户手选。"""
    return bool(re.search(
        r"sample|preview|img[_-]?smp|screen[_-]?shot|(?:^|[/_. -])ss[_-]|サンプル|样片|样张|截图", name, re.I,
    ))


@contextmanager
def pending_cover_download(proj, source: str):
    """同一项目并行选图时只允许最后一次手选提交，等待网络期间不持有项目锁。"""
    if source != "manual":
        yield None
        return
    token = object()
    with get_cache_lock(proj.id):
        _manual_downloads[proj.dir] = token
    try:
        yield token
    finally:
        with get_cache_lock(proj.id):
            if _manual_downloads.get(proj.dir) is token:
                del _manual_downloads[proj.dir]


def _remove_cover_file(project_dir: str, path: str) -> None:
    if not path or os.path.normcase(os.path.dirname(os.path.abspath(path))) != os.path.normcase(project_dir):
        return
    try:
        os.unlink(path)
    except FileNotFoundError:
        return
    except OSError as exc:
        _LOG.warning("无法清理封面文件 %s：%s", path, exc)


def identity_snapshot(meta):
    return tuple(meta.get(k) for k in ('active_installation_id', 'game_dir', 'engine', 'steam_app_id',
                                       'rj_code', 'external_ids', 'release_id', 'release_links',
                                       'confirmed_store_ids', 'steamgriddb_game_id'))


def cover_protected(meta, has_cover=False):
    source = str(meta.get('cover_source') or '').strip().lower()
    return source == 'manual_cleared' or (source == 'manual' and bool(has_cover))


def cover_lookup_token(meta):
    identity = json.dumps((identity_snapshot(meta), meta.get('cover_revision'), meta.get('lifecycle_generation', 0)),
                          sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(identity.encode('utf-8')).hexdigest()


def summarize_cover(meta, path, project_id, updated_at):
    has_cover = bool(path)
    source = str(meta.get('cover_source') or '').strip().lower()
    if has_cover and not source:
        source = 'icon' if meta.get('cover_is_icon') else ('remote' if meta.get('cover_url_remote') else 'local')
    return {
        'cover': os.path.basename(path) if has_cover else '',
        'cover_is_icon': bool(meta.get('cover_is_icon')) if has_cover else False,
        'cover_evidence': meta.get('cover_evidence') or {},
        'cover_manually_cleared': source == 'manual_cleared',
        'steamgriddb_game_id': meta.get('steamgriddb_game_id') or '',
        'cover_contain': bool(meta.get('cover_contain')),
        'cover_source': source if has_cover else '',
        'auth_cover_checked_at': float(meta.get('auth_cover_checked_at') or 0.0),
        'has_cover': has_cover,
        'cover_url': f"/api/projects/{project_id}/cover?t={meta.get('cover_revision') or updated_at}" if has_cover else '',
    }


def is_auto_icon(meta):
    return bool(meta.get('cover_is_icon') and (meta.get('cover_source') or 'icon') == 'icon')


def _icon_digest(record):
    path = record.cover_path()
    if not path:
        return ''
    digest = (record.meta.get('cover_evidence') or {}).get('sha256')
    if digest:
        return digest
    try:
        with open(path, 'rb') as stream:
            data = stream.read(MAX_COVER_BYTES + 1)
        return hashlib.sha256(data).hexdigest() if 0 < len(data) <= MAX_COVER_BYTES else ''
    except OSError:
        return ''


def remember_shared_icons(records):
    """同引擎不同作品共用图标时保存摘要。另一项目换图后仍可独立判定。"""
    from .name_parser import normalize_title_key
    from .project import Project, ProjectConflict
    groups = {}
    known = set()
    for record in records:
        meta = record.meta
        engine = meta.get('engine')
        if meta.get('placeholder_icon_sha256'):
            known.add((engine, meta['placeholder_icon_sha256']))
        if is_auto_icon(meta) and (digest := _icon_digest(record)):
            groups.setdefault((engine, digest), []).append(record)
    for key, group in groups.items():
        names = {normalize_title_key(r.meta.get('internal_title') or r.meta.get('original_title') or r.meta.get('name'))
                 for r in group}
        if key not in known and len(names - {''}) < 2:
            continue
        digest = key[1]
        for record in group:
            if record.meta.get('placeholder_icon_sha256') == digest:
                continue
            try:
                with get_cache_lock(record.id):
                    project = Project(record.id, must_exist=True)
                    current = project.meta
                    if not is_auto_icon(current) or any(current.get(k) != record.meta.get(k) for k in (
                        'engine', 'cover', 'cover_revision', 'cover_evidence', 'lifecycle_generation'
                    )):
                        continue
                    evidence = dict(current.get('cover_evidence') or {}, sha256=digest)
                    project.save_meta(placeholder_icon_sha256=digest, cover_evidence=evidence)
            except ProjectConflict:
                continue


def image_evidence(raw, source, candidate=None):
    from PIL import Image
    from .cover_candidates import asset_identity
    from .cover_visibility import detect_title_regions
    row = candidate or {}
    with Image.open(io.BytesIO(raw)) as im:
        width, height = im.size
        if im.getexif().get(274) in (5, 6, 7, 8):
            width, height = height, width
    site = row.get('cover_source') or row.get('source') or source
    external, release, edition = asset_identity(row, site)
    return dict(source=site, external_id=external, release_id=release, edition=edition,
                title_regions=detect_title_regions(raw),
                role=row.get('cover_role') or '主图', language=row.get('cover_language', ''),
                width=width, height=height, sha256=hashlib.sha256(raw).hexdigest(),
                method='manual' if source == 'manual' else 'auto',
                reason=row.get('cover_reason') or ('用户选定' if source == 'manual' else '已核验候选'))


def publish_project_cover(
    proj, raw: bytes, ext: str, *, source: str, is_icon: bool = False,
    remote_url: str = "", preserve_previous: bool = False, expected_cover: str | None = None,
    download_token: object | None = None, evidence=None, expected_identity=None, expected_cover_revision=None,
) -> str:
    """Write normalized bytes, then switch the metadata reference under the project lock."""
    with get_cache_lock(proj.id):
        proj.assert_active()
        meta = proj.meta
        from .id_evidence import conflicts
        if source != 'manual' and conflicts(meta):
            raise ValueError('安装编号有冲突，请先核对')
        if expected_identity is not None and identity_snapshot(meta) != expected_identity:
            raise ValueError('下载期间安装或发行版编号已改变')
        previous_source = str(meta.get("cover_source") or "").strip().lower()
        old = proj.cover_path(include_placeholder=True)
        if is_icon and source != 'manual' and meta.get('placeholder_icon_sha256'):
            if meta['placeholder_icon_sha256'] in ((evidence or {}).get('sha256'), hashlib.sha256(raw).hexdigest()):
                return ''
        if source != "manual" and (cover_protected(meta, old) or proj.dir in _manual_downloads):
            raise ValueError("手动封面或手工清空受保护，已跳过自动替换")
        if expected_cover_revision is not None and (meta.get('cover_revision') or '') != expected_cover_revision:
            raise ValueError('封面已更改，请重试')
        if download_token is not None and _manual_downloads.get(proj.dir) is not download_token:
            raise ValueError("封面已更改，请重试")
        if expected_cover is not None and (meta.get("cover") or "") != expected_cover:
            raise ValueError("封面已更改，请重试")
        project_dir = os.path.abspath(proj.dir)
        fname = f"cover{ext}"
        dest = os.path.join(project_dir, fname)
        if remote_url or os.path.lexists(dest):
            fname = f"cover.{uuid.uuid4().hex}{ext}"
            dest = os.path.join(project_dir, fname)

        temp_path = ""
        published = False
        try:
            with tempfile.NamedTemporaryFile(dir=project_dir, prefix=".cover-", suffix=".tmp", delete=False) as tmp:
                temp_path = tmp.name
                tmp.write(raw)
            os.replace(temp_path, dest)
            published = True
            info = evidence or image_evidence(raw, source)
            if is_icon:
                info['role'] = '应用图标'
            proj.save_meta(cover=fname, cover_is_icon=is_icon, cover_source=source, cover_url_remote=remote_url,
                           cover_evidence=info, cover_revision=uuid.uuid4().hex)
        except Exception:
            if published:
                _remove_cover_file(project_dir, dest)
            raise
        finally:
            _remove_cover_file(project_dir, temp_path)

        _manual_downloads.pop(proj.dir, None)
        if not (preserve_previous and (meta.get("cover_is_icon") or previous_source == "icon")):
            _remove_cover_file(project_dir, old)
        return fname


def delete_project_cover(proj, *, manual=True) -> None:
    with get_cache_lock(proj.id):
        old = proj.cover_path(include_placeholder=True)
        if not manual and (cover_protected(proj.meta, old) or proj.dir in _manual_downloads):
            return
        proj.save_meta(cover="", cover_is_icon=False, cover_source="manual_cleared" if manual else "",
                       cover_url_remote="", cover_evidence={}, cover_revision=uuid.uuid4().hex)
        if manual:
            _manual_downloads.pop(proj.dir, None)
        _remove_cover_file(os.path.abspath(proj.dir), old)


def restore_automatic_cover(proj):
    with get_cache_lock(proj.id):
        if proj.meta.get('cover_source') != 'manual_cleared':
            return False
        proj.save_meta(cover_source='', cover_revision=uuid.uuid4().hex,
                       auth_cover_checked_at=0, dlsite_upgrade_checked_at=0)
        return True
