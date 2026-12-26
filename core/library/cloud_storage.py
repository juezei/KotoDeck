"""WebDAV transport and remote folder naming for saves and translations."""
import base64
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET


class CloudStorageBackend:
    """云存档后端抽象基类（当前实现 WebDAV，后续可扩展 S3 / Cloudflare R2）。"""
    def test(self): raise NotImplementedError
    def list_files(self): raise NotImplementedError
    def upload(self, local_path, remote_name): raise NotImplementedError
    def download(self, remote_name, local_path): raise NotImplementedError
    def delete(self, remote_name): raise NotImplementedError


class WebDAVBackend(CloudStorageBackend):
    def __init__(self, url, username, password, remote_dir="NextTrans_Saves", timeout=25):
        url = str(url or "").strip()
        if not url:
            raise ValueError("请先填写 WebDAV 服务器地址")
        try:
            parsed = urllib.parse.urlsplit(url)
            if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.port == 0:
                raise ValueError
            if any(ch.isspace() for ch in parsed.netloc):
                raise ValueError
        except ValueError as exc:
            raise ValueError("请填写含 https:// 或 http:// 的完整 WebDAV 地址，例如 https://example.com/dav/，并检查主机名和端口") from exc
        self.base_url = url.rstrip("/") + "/"
        self.remote_dir = (remote_dir or "NextTrans_Saves").strip("/")
        self.timeout = timeout
        token = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
        self.auth_header = f"Basic {token}"

    def _url(self, *parts):
        segs = [urllib.parse.quote(p.strip("/"), safe="/") for p in parts if p and p.strip("/")]
        return self.base_url + "/".join(segs)

    def _req(self, method, url, data=None, headers=None):
        hdrs = {"Authorization": self.auth_header, "User-Agent": "NextTrans/0.5"}
        if headers:
            hdrs.update(headers)
        r = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(r, timeout=self.timeout) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", errors="ignore")[:200]
            except Exception:
                pass
            raise RuntimeError(f"WebDAV {method} 失败 ({e.code}): {body or e.reason}") from e
        except urllib.error.URLError as e:
            raise RuntimeError(f"WebDAV 网络连接失败: {e.reason}") from e

    def ensure_dir(self, subpath=""):
        # 逐级尝试 MKCOL，已存在(405/301/409)忽略
        full = "/".join(p.strip("/") for p in (self.remote_dir, subpath) if p and p.strip("/"))
        cur = ""
        for seg in full.split("/"):
            if not seg:
                continue
            cur = f"{cur}/{seg}" if cur else seg
            try:
                self._req("MKCOL", self._url(cur) + "/")
            except RuntimeError as e:
                if "(405)" in str(e) or "(301)" in str(e) or "(409)" in str(e):
                    continue
                raise

    def test(self):
        t0 = time.time()
        self.ensure_dir()
        entries = self.list_entries()
        return {"ok": True, "ms": int((time.time() - t0) * 1000), "remote_count": len(entries)}

    def list_entries(self, subpath=""):
        url = self._url(self.remote_dir, subpath) + "/"
        try:
            _, body = self._req("PROPFIND", url, headers={"Depth": "1"})
        except RuntimeError as e:
            if "(404)" in str(e):
                return []
            raise
        out = []
        root = ET.fromstring(body)
        req_path = urllib.parse.unquote(urllib.parse.urlparse(url).path).rstrip("/")
        for resp in root.findall(".//{DAV:}response"):
            href_el = resp.find("{DAV:}href")
            if href_el is None or not href_el.text:
                continue
            raw_href = urllib.parse.unquote(href_el.text)
            href_path = urllib.parse.urlparse(raw_href).path.rstrip("/")
            if href_path == req_path:
                continue
            name = href_path.split("/")[-1]
            if not name:
                continue
            is_dir = raw_href.endswith("/") or (resp.find(".//{DAV:}collection") is not None)
            size_el = resp.find(".//{DAV:}getcontentlength")
            size = int(size_el.text) if (size_el is not None and size_el.text and size_el.text.isdigit()) else 0
            out.append({"name": name, "filename": name, "is_dir": is_dir, "size": size})
        out.sort(key=lambda x: x["name"], reverse=True)
        return out

    def list_files(self, subpath="", ext=".zip"):
        entries = self.list_entries(subpath)
        return [e for e in entries if not e["is_dir"] and (not ext or e["name"].lower().endswith(ext))]

    def upload(self, local_path, remote_name, subpath=""):
        data = open(local_path, "rb").read()
        self.upload_bytes(data, remote_name, subpath=subpath)

    def upload_bytes(self, data, remote_name, subpath="", content_type="application/zip"):
        if subpath:
            self.ensure_dir(subpath)
        self._req("PUT", self._url(self.remote_dir, subpath, remote_name), data=data,
                  headers={"Content-Type": content_type})

    def download(self, remote_name, local_path, subpath=""):
        data = self.download_bytes(remote_name, subpath=subpath)
        with open(local_path, "wb") as f:
            f.write(data)

    def download_bytes(self, remote_name, subpath=""):
        _, data = self._req("GET", self._url(self.remote_dir, subpath, remote_name))
        return data

    def delete(self, remote_name, subpath=""):
        self._req("DELETE", self._url(self.remote_dir, subpath, remote_name))


def _safe_game_folder(project_id, game_name=""):
    raw = (project_id or game_name or "default_game").strip()
    s = re.sub(r'[\\/:*?"<>|]+', "_", raw).strip(" ._")
    return s[:64] or "default_game"


def make_cloud_backend(settings):
    provider = (settings.get("cloud_provider") or "webdav").lower()
    if provider == "webdav":
        return WebDAVBackend(
            url=settings.get("webdav_url", ""),
            username=settings.get("webdav_user", ""),
            password=settings.get("webdav_pass", ""),
            remote_dir=settings.get("webdav_dir", "NextTrans"),
        )
    raise ValueError(f"暂不支持的云存储类型：{provider}")
