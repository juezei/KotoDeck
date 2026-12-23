"""更新器纯解析辅助模块：SHA256 校验解析、资产筛选、GitHub Atom XML 与资产页 HTML 解析。"""
import html
import os
import re
import urllib.parse
import xml.etree.ElementTree as ET


def extract_sha256_from_text(text):
    m = re.search(r"(?i)\bsha256\s*[:=]\s*([0-9a-f]{64})\b", str(text or ""))
    return m.group(1).lower() if m else ""


def parse_digest_sha256(val):
    s = str(val or "").strip()
    m = re.fullmatch(r"(?i)(?:sha256\s*[:=]\s*)?([0-9a-f]{64})", s)
    return m.group(1).lower() if m else ""


def parse_checksum_file(text, asset_name=""):
    """解析标准 sha256sum 文件（`<64hex>  <filename>` 或纯 64 位十六进制串）。"""
    lines = [ln.strip() for ln in str(text or "").splitlines() if ln.strip() and not ln.strip().startswith("#")]
    if not lines:
        return ""
    target = os.path.basename(str(asset_name or "")).lower()
    if target:
        for ln in lines:
            if target in ln.lower():
                m = re.search(r"(?i)\b([0-9a-f]{64})\b", ln)
                if m:
                    return m.group(1).lower()
    if len(lines) == 1:
        m = re.match(r"(?i)^([0-9a-f]{64})(?:\s|$)", lines[0])
        if m:
            return m.group(1).lower()
    return extract_sha256_from_text(text)


def apply_proxy(url, prefix):
    p = (prefix or "").strip()
    if not p or not url:
        return url
    if url.startswith("https://github.com/") or url.startswith("https://raw.githubusercontent.com/"):
        return p.rstrip("/") + "/" + url
    return url


def infer_asset_kind(asset_name: str) -> str:
    low = str(asset_name or "").strip().lower()
    if low.endswith("-setup.exe") or ("setup" in low and low.endswith(".exe")):
        return "nsis_installer"
    if low.endswith(".msi"):
        return "msi_installer"
    if low.endswith(".zip"):
        return "portable_zip"
    return "exe"


def pick_release_asset(assets, proxy=""):
    """从 GitHub Release 资产中按优先级挑选安装包：NSIS setup.exe > .msi > .exe > .zip。"""
    cands = []
    for a in assets or []:
        if not isinstance(a, dict):
            continue
        name = str(a.get("name") or "").strip()
        low = name.lower()
        dl = str(a.get("browser_download_url") or "").strip()
        if not name or not dl:
            continue
        if low.endswith("-setup.exe") or ("setup" in low and low.endswith(".exe")):
            cands.append((0, "nsis_installer", name, dl))
        elif low.endswith(".msi"):
            cands.append((1, "msi_installer", name, dl))
        elif low.endswith(".exe"):
            cands.append((2, "exe", name, dl))
        elif low.endswith(".zip"):
            cands.append((3, "portable_zip", name, dl))
    if not cands:
        return "", "", ""
    cands.sort(key=lambda x: x[0])
    _, kind, name, dl = cands[0]
    return apply_proxy(dl, proxy), name, kind


def resolve_release_sha256(assets, asset_name, notes="", *, proxy="", timeout=8, http_get_text_fn=None):
    """按 资产 digest -> Release 正文 -> 伴随 .sha256 资产文件 顺序解析安装包 SHA256。"""
    target_low = str(asset_name or "").strip().lower()
    if target_low:
        for a in assets or []:
            if not isinstance(a, dict):
                continue
            if str(a.get("name") or "").strip().lower() == target_low:
                for key in ("digest", "sha256"):
                    h = parse_digest_sha256(a.get(key))
                    if h:
                        return h
                break

    from_notes = extract_sha256_from_text(notes)
    if from_notes:
        return from_notes
    if not target_low or not http_get_text_fn:
        return ""

    sha_cands = []
    exact_name = f"{target_low}.sha256"
    for a in assets or []:
        if not isinstance(a, dict):
            continue
        nm = str(a.get("name") or "").strip()
        low = nm.lower()
        dl = str(a.get("browser_download_url") or "").strip()
        if not nm or not dl:
            continue
        if low == exact_name:
            sha_cands.append((0, dl))
        elif low in ("sha256sums.txt", "sha256sums", "checksums.txt", "checksums.sha256"):
            sha_cands.append((1, dl))
        elif low.endswith(".sha256"):
            sha_cands.append((2, dl))

    sha_cands.sort(key=lambda x: x[0])
    for _, dl in sha_cands[:2]:
        try:
            txt = http_get_text_fn(apply_proxy(dl, proxy), timeout=timeout)
            h = parse_checksum_file(txt, asset_name)
            if h:
                return h
        except Exception:
            continue
    return ""


def extract_tag_from_release_url(final_url: str) -> str:
    m = re.search(r"/releases/tag/([^/?#]+)", str(final_url or ""))
    return urllib.parse.unquote(m.group(1)).strip() if m else ""


def _html_to_plain_text(raw: str) -> str:
    text = html.unescape(str(raw or ""))
    text = re.sub(r"(?i)<\s*br\s*/?>", "\n", text)
    text = re.sub(r"(?i)</\s*(?:p|div|li|h[1-6]|tr)\s*>", "\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    lines = [ln.strip() for ln in text.splitlines()]
    return "\n".join(ln for ln in lines if ln).strip()


def parse_releases_atom(xml_text: str) -> list[dict]:
    """解析 GitHub releases.atom XML，提取 tag_name / html_url / published_at / notes。"""
    if not str(xml_text or "").strip():
        return []
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    entries = []
    for elem in root:
        if not (elem.tag == "entry" or elem.tag.endswith("}entry")):
            continue
        tag, html_url, updated, content, entry_id, title = "", "", "", "", "", ""
        for child in elem:
            local = child.tag.rsplit("}", 1)[-1]
            if local == "link":
                href = str(child.attrib.get("href") or "").strip()
                if href and "/releases/tag/" in href:
                    html_url = href
                    tag = extract_tag_from_release_url(href)
            elif local == "updated":
                updated = (child.text or "").strip()
            elif local == "content":
                content = _html_to_plain_text(child.text or "")
            elif local == "id":
                entry_id = (child.text or "").strip()
            elif local == "title":
                title = (child.text or "").strip()
        if not tag and entry_id and "/" in entry_id:
            tag = urllib.parse.unquote(entry_id.rsplit("/", 1)[-1])
        if not tag:
            tag = title
        if tag:
            entries.append({
                "tag_name": tag,
                "html_url": html_url,
                "published_at": updated,
                "notes": content,
            })
    return entries


def parse_expanded_assets_html(html_text: str, repo: str) -> list[dict]:
    """解析 GitHub releases/expanded_assets/<tag> 页面，提取安装包与校验文件直链。"""
    repo_low = f"/{repo.strip('/').lower()}/releases/download/"
    assets = []
    seen = set()
    for raw_href in re.findall(r'href\s*=\s*["\']([^"\']*?/releases/download/[^"\']+)["\']', str(html_text or ""), re.I):
        href = html.unescape(raw_href).strip()
        if href.startswith("/"):
            full_url = "https://github.com" + href
        elif href.startswith("https://github.com/"):
            full_url = href
        else:
            continue
        parsed = urllib.parse.urlparse(full_url)
        if repo_low not in parsed.path.lower():
            continue
        clean_url = f"https://github.com{parsed.path}"
        if clean_url in seen:
            continue
        seen.add(clean_url)
        name = urllib.parse.unquote(os.path.basename(parsed.path)).strip()
        if name:
            assets.append({"name": name, "browser_download_url": clean_url})
    return assets
