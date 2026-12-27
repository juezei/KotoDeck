"""Publish a decoded cover without replacing the file referenced by the current metadata."""

import logging
import os
import tempfile
import uuid

from core.library.project_cache import get_cache_lock

MAX_COVER_BYTES = 10 * 1024 * 1024
_LOG = logging.getLogger(__name__)


def _remove_cover_file(project_dir: str, path: str) -> None:
    if not path or os.path.normcase(os.path.dirname(os.path.abspath(path))) != os.path.normcase(project_dir):
        return
    try:
        os.unlink(path)
    except FileNotFoundError:
        return
    except OSError as exc:
        _LOG.warning("无法清理封面文件 %s：%s", path, exc)


def publish_project_cover(
    proj, raw: bytes, ext: str, *, source: str, is_icon: bool = False,
    remote_url: str = "", preserve_previous: bool = False, expected_cover: str | None = None,
) -> str:
    """Write normalized bytes, then switch the metadata reference under the project lock."""
    with get_cache_lock(proj.id):
        meta = proj.meta
        previous_source = str(meta.get("cover_source") or "").strip().lower()
        if source != "manual" and previous_source == "manual":
            raise ValueError("当前使用手动封面，已跳过自动替换")
        if expected_cover is not None and (meta.get("cover") or "") != expected_cover:
            raise ValueError("封面已更改，请重试")
        old = proj.cover_path()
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
            proj.save_meta(cover=fname, cover_is_icon=is_icon, cover_source=source, cover_url_remote=remote_url)
        except Exception:
            if published:
                _remove_cover_file(project_dir, dest)
            raise
        finally:
            _remove_cover_file(project_dir, temp_path)

        if not (preserve_previous and (meta.get("cover_is_icon") or previous_source == "icon")):
            _remove_cover_file(project_dir, old)
        return fname


def delete_project_cover(proj) -> None:
    with get_cache_lock(proj.id):
        old = proj.cover_path()
        proj.save_meta(cover="", cover_is_icon=False, cover_source="", cover_url_remote="")
        _remove_cover_file(os.path.abspath(proj.dir), old)
