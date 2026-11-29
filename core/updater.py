"""应用版本检查与绿色版自动更新（支持 GitHub Releases 与自定义 version.json 清单）。"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
import zipfile

from core.common import APP_VERSION, ROOT_DIR


def parse_version(v):
    nums = [int(x) for x in re.findall(r"\d+", str(v or ""))]
    return tuple(nums[:4]) if nums else (0,)


def is_newer(remote_v, local_v=APP_VERSION):
    r, l = parse_version(remote_v), parse_version(local_v)
    n = max(len(r), len(l))
    r = r + (0,) * (n - len(r))
    l = l + (0,) * (n - len(l))
    return r > l


def _http_get_json(url, timeout=15):
    req = urllib.request.Request(url, headers={
        "User-Agent": f"NextTrans/{APP_VERSION}",
        "Accept": "application/json",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _extract_sha256_from_text(text):
    m = re.search(r"(?i)\bsha256\s*[:=]\s*([0-9a-f]{64})\b", str(text or ""))
    return m.group(1).lower() if m else ""


def _apply_proxy(url, prefix):
    p = (prefix or "").strip()
    if not p or not url:
        return url
    if url.startswith("https://github.com/") or url.startswith("https://raw.githubusercontent.com/"):
        return p.rstrip("/") + "/" + url
    return url


def check_update(settings):
    """检查是否有新版本，支持 GitHub Releases 与自定义 version.json。"""
    source = (settings.get("update_source") or "github").strip().lower()
    channel = (settings.get("update_channel") or "stable").strip().lower()
    proxy = (settings.get("update_proxy_prefix") or "").strip()

    if source == "manifest":
        murl = (settings.get("update_manifest_url") or "").strip()
        if not murl:
            raise ValueError("请先填写自定义版本清单 version.json 地址")
        data = _http_get_json(murl)
        # 支持按 channel 嵌套或平铺
        entry = data.get(channel) if isinstance(data.get(channel), dict) else data
        latest = str(entry.get("version") or "").lstrip("vV")
        dl = _apply_proxy(str(entry.get("download_url") or ""), proxy)
        notes = str(entry.get("notes") or "")
        pub = str(entry.get("published_at") or "")
        html_url = str(entry.get("release_url") or "")
        sha256 = str(entry.get("sha256") or "").strip().lower() or _extract_sha256_from_text(notes)
    else:
        repo = (settings.get("update_repo") or "").strip().strip("/")
        if not repo or "/" not in repo:
            raise ValueError("请先在更新配置中填写 GitHub 仓库（格式如 username/NextTrans）或改用自定义清单地址")
        if channel == "beta":
            arr = _http_get_json(f"https://api.github.com/repos/{repo}/releases?per_page=10")
            if not isinstance(arr, list) or not arr:
                raise RuntimeError("该仓库暂未发布任何 Release")
            rel = arr[0]
        else:
            rel = _http_get_json(f"https://api.github.com/repos/{repo}/releases/latest")
        latest = str(rel.get("tag_name") or rel.get("name") or "").lstrip("vV")
        notes = str(rel.get("body") or "")
        pub = str(rel.get("published_at") or "")
        html_url = str(rel.get("html_url") or "")
        dl = ""
        sha256 = _extract_sha256_from_text(notes)
        for a in rel.get("assets") or []:
            nm = str(a.get("name") or "").lower()
            if nm.endswith(".zip") or nm.endswith(".exe"):
                dl = _apply_proxy(str(a.get("browser_download_url") or ""), proxy)
                break

    return {
        "current_version": APP_VERSION,
        "latest_version": latest or APP_VERSION,
        "has_update": bool(latest) and is_newer(latest, APP_VERSION),
        "channel": channel,
        "notes": notes,
        "download_url": dl,
        "sha256": sha256,
        "release_url": html_url,
        "published_at": pub,
        "is_frozen": bool(getattr(sys, "frozen", False)),
    }


def _find_extracted_root(extract_dir):
    # 若压缩包内包了一层 NextTrans/ 目录，自动下钻
    entries = [e for e in os.listdir(extract_dir) if not e.startswith("__MACOSX")]
    if len(entries) == 1 and os.path.isdir(os.path.join(extract_dir, entries[0])):
        sub = os.path.join(extract_dir, entries[0])
        if os.path.isfile(os.path.join(sub, "NextTrans.exe")) or os.path.isdir(os.path.join(sub, "web")):
            return sub
    return extract_dir


def download_update(download_url, progress_cb=None, stop_event=None, expected_sha256=""):
    """流式下载更新包、可选校验 SHA256 并解压到临时目录。"""
    if not download_url:
        raise ValueError("更新包下载地址为空")
    tmp_root = tempfile.mkdtemp(prefix="nexttrans_upd_")
    is_exe = download_url.lower().split("?")[0].endswith(".exe")
    pkg_path = os.path.join(tmp_root, "NextTrans_new.exe" if is_exe else "update.zip")

    req = urllib.request.Request(download_url, headers={"User-Agent": f"NextTrans/{APP_VERSION}"})
    hasher = hashlib.sha256()
    with urllib.request.urlopen(req, timeout=60) as resp:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        with open(pkg_path, "wb") as f:
            while True:
                if stop_event and stop_event.is_set():
                    raise RuntimeError("用户已取消下载")
                chunk = resp.read(65536)
                if not chunk:
                    break
                f.write(chunk)
                hasher.update(chunk)
                done += len(chunk)
                if progress_cb:
                    pct = round(done / total * 100, 1) if total > 0 else 0
                    progress_cb({"stage": "downloading", "downloaded": done, "total": total, "pct": pct})

    actual_sha = hasher.hexdigest().lower()
    exp = (expected_sha256 or "").strip().lower()
    if exp and actual_sha != exp:
        shutil.rmtree(tmp_root, ignore_errors=True)
        raise ValueError(f"更新包 SHA256 校验失败（期望 {exp[:12]}…，实际 {actual_sha[:12]}…），已中止安装")

    if is_exe:
        extract_dir = os.path.join(tmp_root, "extracted")
        os.makedirs(extract_dir, exist_ok=True)
        shutil.move(pkg_path, os.path.join(extract_dir, "NextTrans.exe"))
        return {"tmp_root": tmp_root, "src_dir": extract_dir, "sha256": actual_sha}

    if progress_cb:
        progress_cb({"stage": "extracting", "pct": 100})
    extract_dir = os.path.join(tmp_root, "extracted")
    os.makedirs(extract_dir, exist_ok=True)
    with zipfile.ZipFile(pkg_path, "r") as zf:
        zf.extractall(extract_dir)
    return {"tmp_root": tmp_root, "src_dir": _find_extracted_root(extract_dir), "sha256": actual_sha}


def schedule_frozen_replace(src_dir, tmp_root):
    """仅在 .exe 打包态调用：生成批处理等待退出、安全覆盖程序文件（保留 projects 与 .env）并重启。"""
    target_dir = ROOT_DIR
    pid = os.getpid()
    bat_path = os.path.join(tmp_root, "_apply_update.bat")
    exe_path = os.path.join(target_dir, "NextTrans.exe")

    bat = f"""@echo off
chcp 65001 >nul
:waitloop
tasklist /FI "PID eq {pid}" 2>nul | find "{pid}" >nul
if not errorlevel 1 (
    timeout /t 1 /nobreak >nul
    goto waitloop
)
robocopy "{src_dir}" "{target_dir}" /E /XD projects _app_profile /XF .env >nul
start "" "{exe_path}"
rmdir /s /q "{tmp_root}" >nul 2>&1
"""
    with open(bat_path, "w", encoding="utf-8") as f:
        f.write(bat)

    subprocess.Popen(["cmd.exe", "/c", bat_path], creationflags=0x08000000)

    def _delayed_exit():
        time.sleep(0.8)
        os._exit(0)

    threading.Thread(target=_delayed_exit, daemon=True).start()
    return {"applying": True, "target_dir": target_dir}
