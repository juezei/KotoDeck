"""WebDAV transport and remote folder naming for saves and translations."""
import base64
import hashlib
import http.client
from pathlib import Path
import uuid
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


class WebDAVError(RuntimeError):
    """可向用户展示的 WebDAV 请求或传输错误。"""


class DAVError(WebDAVError):
    def __init__(self, method, code):
        self.code = code
        reason = {
            401: "认证失败，请检查账号和应用密码",
            403: "访问被拒绝，请检查账号和目录权限",
            404: "找不到文件或目录，请检查服务器地址",
            412: "云端存在同名文件，已停止覆盖，请重新同步",
            507: "云端空间不足，请清理空间后重试",
        }.get(code, "请求失败，请检查服务器地址和权限")
        if method == "DELETE" and code == 412:
            reason = "云端快照已变更，已停止删除，本地未删除。请刷新列表，核对内容后重试"
        elif method == "DELETE" and code == 404:
            reason = "云端快照已不存在，本地未删除。请刷新列表，如需同步删除请重试"
        super().__init__(f"WebDAV {method} ({code}) {reason}")


class WebDAVBackend(CloudStorageBackend):
    def __init__(self, url, username, password, remote_dir="NextTrans_Saves", timeout=25):
        url = str(url or "").strip()
        if not url:
            raise ValueError("请先填写 WebDAV 服务器地址")
        try:
            parsed = urllib.parse.urlsplit(url)
            if parsed.scheme not in ("http", "https") or not parsed.hostname or parsed.port == 0:
                raise ValueError
            if parsed.username is not None or parsed.query or parsed.fragment or any(ch.isspace() for ch in parsed.netloc):
                raise ValueError
        except ValueError as exc:
            raise ValueError("请填写含 https:// 或 http:// 的完整 WebDAV 地址，例如 https://example.com/dav/，并检查主机名和端口") from exc
        path = urllib.parse.quote(parsed.path, safe="/%:@")
        self.base_url = parsed._replace(path=path).geturl().rstrip("/") + "/"
        self.remote_dir = (remote_dir or "NextTrans_Saves").strip("/")
        self.timeout = timeout
        if any(part in (".", "..") or "\\" in part for part in self.remote_dir.split("/")):
            raise ValueError("请检查 WebDAV 云端目录")
        token = base64.b64encode(f"{username}:{password}".encode("utf-8")).decode("ascii")
        self.auth_header = f"Basic {token}"

    def _url(self, *parts):
        segs = [urllib.parse.quote(p.strip("/"), safe="/") for p in parts if p and p.strip("/")]
        return self.base_url + "/".join(segs)

    def _req(self, method, url, data=None, headers=None):
        hdrs = {"User-Agent": "KotoDeck"}
        if headers:
            hdrs.update(headers)
        r = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        r.add_unredirected_header("Authorization", self.auth_header)
        try:
            with urllib.request.urlopen(r, timeout=self.timeout) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as e:
            e.close()
            raise DAVError(method, e.code) from e
        except (OSError, http.client.HTTPException) as e:
            raise WebDAVError("WebDAV 网络连接失败或传输中断，请检查地址和网络后重试") from e

    def ensure_dir(self, subpath=""):
        # 逐级尝试 MKCOL，已存在(405/301)忽略
        full = "/".join(p.strip("/") for p in (self.remote_dir, subpath) if p and p.strip("/"))
        cur = ""
        for seg in full.split("/"):
            if not seg:
                continue
            cur = f"{cur}/{seg}" if cur else seg
            try:
                self._req("MKCOL", self._url(cur) + "/")
            except DAVError as e:
                if e.code in (405, 301):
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
        except DAVError as e:
            if subpath and e.code == 404:
                return []
            raise
        out = []
        try:
            root = ET.fromstring(body)
        except ET.ParseError as exc:
            raise ValueError("请检查服务器地址，未收到有效的 WebDAV 目录响应") from exc
        if root.tag != "{DAV:}multistatus":
            raise ValueError("请检查服务器地址，未收到 WebDAV 目录列表")
        req_path = urllib.parse.unquote(urllib.parse.urlparse(url).path).rstrip("/")
        for resp in root.findall(".//{DAV:}response"):
            href_el = resp.find("{DAV:}href")
            if href_el is None or not href_el.text:
                continue
            raw_href = urllib.parse.urlsplit(urllib.parse.urljoin(url, href_el.text)).path
            href_path = urllib.parse.unquote(raw_href).rstrip("/")
            if href_path == req_path:
                continue
            name = href_path.split("/")[-1]
            if name in ("", ".", "..") or "\\" in name or href_path.rpartition("/")[0] != req_path:
                continue
            is_dir = raw_href.endswith("/") or (resp.find(".//{DAV:}collection") is not None)
            size_el = resp.find(".//{DAV:}getcontentlength")
            size = int(size_el.text) if (size_el is not None and size_el.text and size_el.text.isdigit()) else 0
            etag = resp.findtext(".//{DAV:}getetag")
            out.append({"name": name, "filename": name, "is_dir": is_dir, "size": size, "etag": etag})
        out.sort(key=lambda x: x["name"], reverse=True)
        return out

    def list_files(self, subpath="", ext=".zip"):
        entries = self.list_entries(subpath)
        return [e for e in entries if not e["is_dir"] and (not ext or e["name"].lower().endswith(ext))]

    def upload(self, local_path, remote_name, subpath=""):
        data = Path(local_path).read_bytes()
        self.upload_bytes(data, remote_name, subpath=subpath)

    def upload_bytes(self, data, remote_name, subpath="", content_type="application/zip"):
        if subpath:
            self.ensure_dir(subpath)
        self._req("PUT", self._url(self.remote_dir, subpath, remote_name), data=data,
                  headers={"Content-Type": content_type})

    def publish_snapshot(self, data, name, subpath):
        """回读校验临时对象后再发布，禁止覆盖并发上传的同名快照。"""
        self.ensure_dir(subpath)
        temp = f"kotodeck-{uuid.uuid4().hex}.part"
        url = self._url(self.remote_dir, subpath, temp)
        try:
            self._req("PUT", url, data=data, headers={"Content-Type": "application/zip"})
            received = self.download_bytes(temp, subpath)
            if hashlib.sha256(received).digest() != hashlib.sha256(data).digest():
                raise ValueError(f"WebDAV 上传 SHA-256 校验失败：{name}，请重试")
            status, _ = self._req("MOVE", url, headers={
                "Destination": self._url(self.remote_dir, subpath, name), "Overwrite": "F",
            })
            if status not in (201, 204):
                raise RuntimeError(f"WebDAV 未确认快照发布：{name}，请重新同步")
        except (RuntimeError, ValueError):
            try:
                self.delete(temp, subpath)
            except RuntimeError as cleanup_error:
                raise RuntimeError(f"WebDAV 上传中断，临时文件可能未清理：{temp}，请重新同步") from cleanup_error
            raise

    def download(self, remote_name, local_path, subpath=""):
        data = self.download_bytes(remote_name, subpath=subpath)
        with open(local_path, "wb") as f:
            f.write(data)

    def download_bytes(self, remote_name, subpath=""):
        _, data = self._req("GET", self._url(self.remote_dir, subpath, remote_name))
        return data

    def delete(self, remote_name, subpath="", *, etag=None):
        headers = {"If-Match": etag} if etag else {}
        status, _ = self._req("DELETE", self._url(self.remote_dir, subpath, remote_name), headers=headers)
        if status not in (200, 204):
            raise RuntimeError("WebDAV 未确认删除，请检查云端快照后重试")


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
