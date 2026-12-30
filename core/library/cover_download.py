"""Fetch and validate cover bytes before publication."""
import re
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
