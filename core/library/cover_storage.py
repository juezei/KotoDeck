"""Publish a decoded cover without replacing the file referenced by the current metadata."""

from contextlib import contextmanager
import hashlib
import io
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
                                       'rj_code', 'external_ids', 'release_id', 'confirmed_store_ids'))


def image_evidence(raw, source, candidate=None):
    from PIL import Image
    row = candidate or {}
    with Image.open(io.BytesIO(raw)) as im:
        width, height = im.size
    site = row.get('cover_source') or row.get('source') or source
    external = (row.get('external_ids') or {}).get(site) or row.get('external_id', '')
    return dict(source=site, external_id=external, release_id=row.get('release_id', ''),
                role=row.get('cover_role', '主图'), language=row.get('cover_language', ''),
                width=width, height=height, sha256=hashlib.sha256(raw).hexdigest(),
                method='manual' if source == 'manual' else 'auto',
                reason=row.get('cover_reason') or ('用户选定' if source == 'manual' else '已核验候选'))


def publish_project_cover(
    proj, raw: bytes, ext: str, *, source: str, is_icon: bool = False,
    remote_url: str = "", preserve_previous: bool = False, expected_cover: str | None = None,
    download_token: object | None = None, evidence=None, expected_identity=None,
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
        old = proj.cover_path()
        if source != "manual" and ((previous_source == "manual" and old) or proj.dir in _manual_downloads):
            raise ValueError("当前使用手动封面，已跳过自动替换")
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
                           cover_evidence=info)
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


def delete_project_cover(proj) -> None:
    with get_cache_lock(proj.id):
        old = proj.cover_path()
        proj.save_meta(cover="", cover_is_icon=False, cover_source="", cover_url_remote="", cover_evidence={})
        _manual_downloads.pop(proj.dir, None)
        _remove_cover_file(os.path.abspath(proj.dir), old)
