"""Per-project cover results for both batch entry points."""
from urllib.error import HTTPError

from .cover_storage import cover_protected
from .cover_download import InvalidCover
from .id_evidence import conflicts
from .scrape_report import split_errors

_MESSAGES = {
    'ready': '有已核验封面候选',
    'applied': '已采用封面',
    'no_result': '没有找到可用封面',
    'needs_review': '有封面待核验或存在身份冲突',
    'channel_unavailable': '封面渠道不可用或限流',
    'download_failed': '封面下载失败',
    'invalid_image': '图片质检失败',
    'manual_protected': '手选封面或手工清空受保护',
    'existing': '已有可用封面',
}


def cover_outcome(status, reason='', errors=None):
    info = {'cover_status': status, 'cover_reason': reason or _MESSAGES[status]}
    if errors:
        info['cover_source_errors'] = errors
    return info


def cover_lookup_outcome(proj, aggregate, evaluation, enabled):
    if not enabled:
        return {}
    errors = split_errors(aggregate)['cover_source_errors']
    meta = proj.meta
    has_cover = bool(proj.cover_path())
    if cover_protected(meta, has_cover):
        # Replace any shared lookup errors already collected while looking for a title.
        return dict(cover_outcome('manual_protected'), cover_source_errors={})
    if has_cover and not meta.get('cover_is_icon'):
        return cover_outcome('existing', errors=errors)
    if (evaluation.get('best') or {}).get('cover_url'):
        return cover_outcome('ready', errors=errors)
    if (conflicts(meta) or aggregate.get('cover_assets') or any(
            row.get('cover_url') and (row.get('relation') != 'same' or meta.get('release_id'))
            for row in evaluation.get('candidates') or []
    ) or any('待核验' in str(error) or '编号不一致' in str(error) for error in errors.values())):
        return cover_outcome('needs_review', errors=errors)
    if any(error != '未配置' for error in errors.values()):
        return cover_outcome('channel_unavailable', errors=errors)
    return cover_outcome('no_result', errors=errors)


def lookup_failure(proj, error, apply_cover, *, cover_only=False):
    message = str(error) or type(error).__name__
    errors = {'查询': message}
    result = {} if cover_only else dict(title_source_errors=errors)
    if apply_cover:
        if cover_protected(proj.meta, proj.cover_path()):
            result.update(cover_outcome('manual_protected'))
        else:
            result.update(cover_outcome('channel_unavailable', message, errors))
    return result


def cover_download_outcome(proj, failures):
    if cover_protected(proj.meta, proj.cover_path()) or any('手工清空受保护' in str(exc) for exc in failures):
        return cover_outcome('manual_protected')
    if any('发行版编号已改变' in str(exc) or '编号有冲突' in str(exc) for exc in failures):
        return cover_outcome('needs_review', '下载期间安装或发行版编号已改变')
    if any('封面已更改' in str(exc) for exc in failures):
        return cover_outcome('needs_review', '下载期间封面已更改')
    if failures and all(isinstance(exc, HTTPError) and (exc.code == 429 or exc.code >= 500) for exc in failures):
        return cover_outcome('channel_unavailable', str(failures[-1]))
    reason = '；'.join(dict.fromkeys(str(exc) for exc in failures))
    if failures and all(isinstance(exc, InvalidCover) for exc in failures):
        return cover_outcome('invalid_image', reason)
    return cover_outcome('download_failed', reason)
