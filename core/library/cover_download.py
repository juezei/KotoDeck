"""Fetch and validate cover bytes before publication."""
from dataclasses import dataclass
import re
import time
import urllib.error
import urllib.request

from .cover_storage import MAX_COVER_BYTES
from .http_client import detect_image_ext


class InvalidCover(ValueError):
    """The channel responded, but the returned artwork failed validation."""


def download_cover_bytes(url: str, timeout: float, reject_low_quality: bool, *, read, steam_header, user_agent, exact_asset=False) -> tuple[bytes, str, str]:
    from core.library.import_hygiene import inspect_cover_quality

    m_tiny = re.search(r"/steam/apps/(\d+)/[^?]*capsule_(?:231x87|sm_120)", url, re.I)
    if m_tiny and not exact_asset:
        url = steam_header(m_tiny.group(1), timeout=min(timeout, 5.0)) or url
    req = urllib.request.Request(url, headers={"User-Agent": user_agent}, method="GET")
    try:
        raw, ctype, final_url = read(req, timeout=timeout, max_bytes=MAX_COVER_BYTES + 1)
        if exact_asset:
            url = final_url or url
    except urllib.error.HTTPError as e:
        if exact_asset or getattr(e, "code", 0) != 404:
            raise
        m_cap = re.search(r"/steam/apps/(\d+)/capsule_616x353\.jpg", url, re.I)
        m_aid = re.search(r"/steam/apps/(\d+)/header\.jpg", url, re.I)
        fallbacks: list[str] = []
        if m_cap:
            aid = m_cap.group(1)
            fallbacks.append(f"https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/{aid}/header.jpg")
            alt = steam_header(aid, timeout=min(timeout, 5.0))
            if alt:
                fallbacks.append(alt)
        elif m_aid:
            alt = steam_header(m_aid.group(1), timeout=min(timeout, 5.0))
            if alt:
                fallbacks.append(alt)
        raw = b""
        ctype = ""
        last_err = e
        for fb in dict.fromkeys(u for u in fallbacks if u and u != url):
            try:
                raw, ctype, _ = read(
                    urllib.request.Request(fb, headers={"User-Agent": user_agent}),
                    timeout=timeout,
                    max_bytes=MAX_COVER_BYTES + 1,
                )
                url = fb
                last_err = None
                break
            except urllib.error.HTTPError as fb_err:
                last_err = fb_err
        if last_err is not None:
            raise last_err
    if len(raw) > MAX_COVER_BYTES:
        raise InvalidCover("远程封面体积超过 10MB 上限")
    ext = detect_image_ext(raw, ctype, url)
    if not ext:
        raise InvalidCover("远程资源不是有效的图片格式")
    if reject_low_quality:
        q = inspect_cover_quality(raw)
        if not q.get("usable", True) or q.get("is_icon"):
            raise InvalidCover(f"远程封面质量不达标（{q.get('width')}x{q.get('height')}, {q.get('reason') or 'low_res'}）")
    return raw, ext, url


@dataclass
class DownloadedCover:
    data: bytes
    ext: str
    url: str
    evidence: dict
    score: float


def _fetch_cover(url, asset, source, layout, timeout, reject_low_quality):
    from .cover_candidates import card_score, image_url, steam_image_url, store_url_fields
    from .cover_storage import image_evidence
    from .import_hygiene import normalize_cover_bytes
    from .metadata_scraper import USER_AGENT, _fetch_steam_header_image, _urlopen_read

    asset_source = asset.get('cover_source')
    asset_id = str(asset.get('cover_external_id') or '')
    domain = {'vndb': 'vndb.org', 'steamgriddb': 'steamgriddb.com'}.get(asset_source) if asset_id else None

    def validate(address):
        if asset_id and asset_source == 'steam' and not steam_image_url(address, asset_id):
            raise ValueError('封面地址与 Steam AppID 不一致')
        if domain and not image_url(address, domain):
            raise ValueError('封面地址与来源不一致')

    validate(url)
    raw, ext, final_url = download_cover_bytes(
        url, timeout, reject_low_quality, read=_urlopen_read, steam_header=_fetch_steam_header_image,
        user_agent=USER_AGENT, exact_asset=bool(asset_id),
    )
    validate(final_url)
    row = asset if asset_id else {**asset, **store_url_fields(final_url)}
    try:
        normalized, ext = normalize_cover_bytes(raw, ext)
    except ValueError as exc:
        raise InvalidCover(str(exc)) from exc
    evidence = image_evidence(raw, source, row)
    measured = dict(row, cover_width=evidence['width'], cover_height=evidence['height'],
                    title_regions=evidence['title_regions'])
    return DownloadedCover(normalized, ext, final_url, evidence, card_score(layout, measured))


def select_download(url, asset, source, layout, timeout, reject_low_quality, alternatives):
    """Compare decoded variants of one verified store entry before publishing once."""
    from .cover_candidates import AUTO_COVER_ROLES, asset_identity
    from .metadata_scraper import _normalize_url

    deadline = time.monotonic() + timeout
    best = _fetch_cover(url, asset, source, layout, timeout, reject_low_quality)
    if source not in ('steam', 'vndb') or source != asset.get('cover_source') or not asset.get('cover_external_id'):
        return best
    identity = asset_identity(asset, source)
    portrait = layout['cover_portrait']
    seen = {url}
    for other in alternatives:
        # Bound speculative work. Keep the first valid result if a peer is unavailable.
        remaining = deadline - time.monotonic()
        if len(seen) >= 3 or best.score >= 90 or remaining < 0.1:
            break
        if (other.get('cover_source') != source or other.get('cover_external_id') != asset['cover_external_id']
                or asset_identity(other, source) != identity):
            continue
        if other.get('cover_role') not in AUTO_COVER_ROLES:
            continue
        width, height = other.get('cover_width'), other.get('cover_height')
        if (type(width) is int and type(height) is int and min(width, height) > 0
                and (width < height) != portrait
                and (best.evidence['width'] < best.evidence['height']) == portrait):
            continue
        other_url = _normalize_url(other.get('cover_url'))
        if not other_url or other_url in seen:
            continue
        seen.add(other_url)
        try:
            option = _fetch_cover(other_url, other, source, layout, remaining, True)
        except (OSError, ValueError):
            continue
        if option.score > best.score:
            best = option
    return best
