"""GitHub Release 多层检查与容错模块：CDN latest.json 优先、API ETag 缓存、403/429 自动降级 Atom/网页解析。"""
import copy
import json
import logging
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from core.common import APP_VERSION
from core.runtime.updater_parsers import (
    apply_proxy,
    extract_sha256_from_text,
    extract_tag_from_release_url,
    infer_asset_kind,
    parse_digest_sha256,
    parse_expanded_assets_html,
    parse_releases_atom,
    pick_release_asset,
    resolve_release_sha256,
)

_LOG = logging.getLogger("kotodeck.updater")
_ETAG_LOCK = threading.Lock()
_ETAG_CACHE: dict[str, tuple[str, object]] = {}
_ETAG_CACHE_MAX = 32
_PRERELEASE_RE = re.compile(r"[-._]?(?:alpha|beta|rc)[.\-]?\d*$", re.I)


def clear_etag_cache():
    """清空内存中的 HTTP ETag 缓存（供测试或强制刷新使用）。"""
    with _ETAG_LOCK:
        _ETAG_CACHE.clear()


def _etag_get(url: str):
    with _ETAG_LOCK:
        item = _ETAG_CACHE.get(url)
        return (item[0], copy.deepcopy(item[1])) if item else (None, None)


def _etag_put(url: str, etag: str, data):
    if not etag:
        return
    with _ETAG_LOCK:
        if len(_ETAG_CACHE) >= _ETAG_CACHE_MAX and url not in _ETAG_CACHE:
            _ETAG_CACHE.pop(next(iter(_ETAG_CACHE)), None)
        _ETAG_CACHE[url] = (etag, copy.deepcopy(data))


def http_get_json(url, timeout=15, *, use_etag=True):
    """拉取 JSON，默认启用 ETag / If-None-Match 缓存（304 不消耗 GitHub API 限额）。"""
    headers = {"User-Agent": f"KotoDeck/{APP_VERSION}", "Accept": "application/json"}
    cached_etag, cached_data = _etag_get(url) if use_etag else (None, None)
    if cached_etag:
        headers["If-None-Match"] = cached_etag
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            parsed = json.loads(resp.read().decode("utf-8", errors="replace"))
            if use_etag:
                etag = str(resp.headers.get("ETag") or "").strip()
                if etag:
                    _etag_put(url, etag, parsed)
            return parsed
    except urllib.error.HTTPError as e:
        if e.code == 304 and cached_data is not None:
            return cached_data
        raise


def http_get_text(url, timeout=10, max_bytes=262144):
    req = urllib.request.Request(url, headers={"User-Agent": f"KotoDeck/{APP_VERSION}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(max_bytes).decode("utf-8", errors="replace")


def http_resolve_redirect(url, timeout=12) -> str:
    """跟随重定向并返回最终 URL（优先 HEAD，部分代理不支持时自动回退 GET）。"""
    headers = {"User-Agent": f"KotoDeck/{APP_VERSION}"}
    for method in ("HEAD", "GET"):
        req = urllib.request.Request(url, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return str(resp.geturl() or "")
        except urllib.error.HTTPError as e:
            if method == "HEAD" and e.code in (403, 405, 501):
                continue
            raise
    return ""


def _header_get(headers, name: str) -> str:
    if not headers:
        return ""
    if hasattr(headers, "get"):
        val = headers.get(name) or headers.get(name.lower())
        if val is not None:
            return str(val).strip()
    try:
        target = name.lower()
        for k, v in headers.items():
            if str(k).lower() == target:
                return str(v).strip()
    except Exception:
        pass
    return ""


def is_rate_limit_error(exc: Exception) -> bool:
    if not isinstance(exc, urllib.error.HTTPError):
        return False
    if exc.code == 429:
        return True
    if exc.code != 403:
        return False
    if _header_get(exc.headers, "X-RateLimit-Remaining") == "0" or _header_get(exc.headers, "Retry-After"):
        return True
    reason = f"{getattr(exc, 'reason', '')} {exc}".lower()
    return "rate limit" in reason or "abuse" in reason


def format_github_http_error(exc: urllib.error.HTTPError, *, now: float | None = None) -> str:
    """将 GitHub 更新检查 HTTPError 转换为准确、无误导的中文提示。"""
    code = int(getattr(exc, "code", 0) or 0)
    if is_rate_limit_error(exc):
        cur_ts = time.time() if now is None else float(now)
        wait_sec = 0
        retry_after = _header_get(exc.headers, "Retry-After")
        reset_raw = _header_get(exc.headers, "X-RateLimit-Reset")
        if retry_after.isdigit():
            wait_sec = int(retry_after)
        elif reset_raw.isdigit():
            wait_sec = max(0, int(reset_raw) - int(cur_ts))
        if wait_sec > 0:
            mins = max(1, (wait_sec + 59) // 60)
            return (
                f"检查更新失败：GitHub 接口触发访问限流（HTTP {code}），"
                f"预计约 {mins} 分钟后恢复，也可切换代理节点或前往 Releases 页面手动下载"
            )
        return f"检查更新失败：GitHub 接口触发访问限流（HTTP {code}），请稍后重试或切换代理节点"
    if code == 403:
        return "检查更新失败：GitHub 拒绝访问（HTTP 403），请检查网络代理节点或稍后重试"
    if code == 404:
        return "检查更新失败：未找到对应的 GitHub 发布版本（HTTP 404），请检查更新通道或仓库配置"
    return f"检查更新失败：GitHub 返回 HTTP {code}，请稍后重试"


def _parse_manifest_payload(data, repo: str, proxy: str, check_source: str):
    if not isinstance(data, dict):
        return None
    version = str(data.get("version") or "").strip().lstrip("vV")
    raw_dl = str(data.get("download_url") or "").strip()
    if not version or not raw_dl:
        return None
    dl = apply_proxy(raw_dl, proxy)
    notes = str(data.get("notes") or "")
    asset_name = str(data.get("asset_name") or "").strip() or os.path.basename(urllib.parse.urlparse(dl).path)
    asset_kind = str(data.get("asset_kind") or "").strip() or infer_asset_kind(asset_name)
    sha256 = parse_digest_sha256(data.get("sha256")) or extract_sha256_from_text(notes)
    tag = str(data.get("tag_name") or f"v{version}").strip()
    html_url = str(data.get("release_url") or "").strip() or f"https://github.com/{repo}/releases/tag/{tag}"
    return {
        "latest": version,
        "notes": notes,
        "published_at": str(data.get("published_at") or ""),
        "html_url": html_url,
        "download_url": dl,
        "asset_name": asset_name,
        "asset_kind": asset_kind,
        "sha256": sha256,
        "check_source": check_source,
    }


def _try_fetch_manifest(url: str, repo: str, proxy: str, check_source: str, http_get_json_fn):
    try:
        data = http_get_json_fn(apply_proxy(url, proxy), timeout=12)
        return _parse_manifest_payload(data, repo, proxy, check_source)
    except Exception as exc:
        _LOG.debug("Manifest %s unavailable: %s", url, exc)
        return None


def _fetch_via_web_fallback(
    repo: str,
    channel: str,
    proxy: str,
    *,
    http_get_json_fn,
    http_get_text_fn,
    http_resolve_redirect_fn,
    semver_key_fn,
):
    """在 GitHub REST API 403/429 限流时，改用无 API 限额的 github.com 重定向 / Atom / 资产页解析。"""
    tag, notes, published_at, html_url = "", "", "", ""

    if channel == "beta":
        atom_xml = http_get_text_fn(f"https://github.com/{repo}/releases.atom", timeout=12)
        entries = parse_releases_atom(atom_xml)
        if not entries:
            raise RuntimeError("该仓库暂未发布公开 Release")
        entries.sort(key=lambda r: semver_key_fn(r.get("tag_name") or ""), reverse=True)
        picked = entries[0]
        tag, notes, published_at = picked["tag_name"], picked.get("notes") or "", picked.get("published_at") or ""
        html_url = picked.get("html_url") or f"https://github.com/{repo}/releases/tag/{tag}"
    else:
        try:
            final_url = http_resolve_redirect_fn(f"https://github.com/{repo}/releases/latest", timeout=12)
            tag = extract_tag_from_release_url(final_url)
        except Exception:
            tag = ""
        if not tag:
            atom_xml = http_get_text_fn(f"https://github.com/{repo}/releases.atom", timeout=12)
            entries = [e for e in parse_releases_atom(atom_xml) if not _PRERELEASE_RE.search(e["tag_name"])]
            if not entries:
                raise RuntimeError("当前仓库暂无正式版（Stable）发布，可切换至 Beta 测试通道检查预发布版本")
            entries.sort(key=lambda r: semver_key_fn(r.get("tag_name") or ""), reverse=True)
            picked = entries[0]
            tag, notes, published_at = picked["tag_name"], picked.get("notes") or "", picked.get("published_at") or ""
            html_url = picked.get("html_url") or ""
        if not html_url:
            html_url = f"https://github.com/{repo}/releases/tag/{tag}"

    encoded_tag = urllib.parse.quote(tag, safe="")
    manifest = _try_fetch_manifest(
        f"https://github.com/{repo}/releases/download/{encoded_tag}/latest.json",
        repo, proxy, "github_tag_manifest", http_get_json_fn,
    )
    if manifest:
        if notes and not manifest["notes"]:
            manifest["notes"] = notes
        if published_at and not manifest["published_at"]:
            manifest["published_at"] = published_at
        return manifest

    assets_html = http_get_text_fn(f"https://github.com/{repo}/releases/expanded_assets/{encoded_tag}", timeout=12)
    assets = parse_expanded_assets_html(assets_html, repo)
    dl, asset_name, asset_kind = pick_release_asset(assets, proxy=proxy)
    sha256 = resolve_release_sha256(assets, asset_name, notes, proxy=proxy, http_get_text_fn=http_get_text_fn)
    return {
        "latest": tag.lstrip("vV"),
        "notes": notes,
        "published_at": published_at,
        "html_url": html_url,
        "download_url": dl,
        "asset_name": asset_name,
        "asset_kind": asset_kind,
        "sha256": sha256,
        "check_source": "github_web_fallback",
    }


def fetch_github_release_info(
    repo: str,
    channel: str,
    proxy: str,
    *,
    http_get_json_fn,
    http_get_text_fn,
    http_resolve_redirect_fn,
    semver_key_fn,
) -> dict:
    """三层检查 GitHub Release：Stable 优先 CDN latest.json -> REST API (ETag) -> 403/429 网页/Atom 降级。"""
    if channel != "beta":
        manifest = _try_fetch_manifest(
            f"https://github.com/{repo}/releases/latest/download/latest.json",
            repo, proxy, "github_latest_json", http_get_json_fn,
        )
        if manifest:
            return manifest

    try:
        if channel == "beta":
            arr = http_get_json_fn(f"https://api.github.com/repos/{repo}/releases?per_page=15")
            if not isinstance(arr, list) or not arr:
                raise RuntimeError("该仓库暂未发布任何 Release")
            published = [r for r in arr if isinstance(r, dict) and not r.get("draft")]
            if not published:
                raise RuntimeError("该仓库暂未发布公开 Release")
            published.sort(key=lambda r: semver_key_fn(str(r.get("tag_name") or r.get("name") or "")), reverse=True)
            rel = published[0]
        else:
            try:
                rel = http_get_json_fn(f"https://api.github.com/repos/{repo}/releases/latest")
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    raise RuntimeError("当前仓库暂无正式版（Stable）发布，可切换至 Beta 测试通道检查预发布版本") from e
                raise
    except urllib.error.HTTPError as api_err:
        if api_err.code not in (403, 429):
            raise
        _LOG.warning("GitHub API HTTP %s for %s (%s), falling back to web/atom check", api_err.code, repo, channel)
        try:
            return _fetch_via_web_fallback(
                repo, channel, proxy,
                http_get_json_fn=http_get_json_fn,
                http_get_text_fn=http_get_text_fn,
                http_resolve_redirect_fn=http_resolve_redirect_fn,
                semver_key_fn=semver_key_fn,
            )
        except RuntimeError:
            raise
        except Exception as fb_err:
            _LOG.warning("GitHub web/atom fallback also failed: %s", fb_err)
            raise api_err from fb_err

    latest = str(rel.get("tag_name") or rel.get("name") or "").lstrip("vV")
    notes = str(rel.get("body") or "")
    assets = rel.get("assets") or []
    dl, asset_name, asset_kind = pick_release_asset(assets, proxy=proxy)
    sha256 = resolve_release_sha256(assets, asset_name, notes, proxy=proxy, http_get_text_fn=http_get_text_fn)
    return {
        "latest": latest,
        "notes": notes,
        "published_at": str(rel.get("published_at") or ""),
        "html_url": str(rel.get("html_url") or ""),
        "download_url": dl,
        "asset_name": asset_name,
        "asset_kind": asset_kind,
        "sha256": sha256,
        "check_source": "github_api",
    }
