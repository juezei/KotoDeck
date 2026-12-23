"""应用版本检查与自动更新（支持 GitHub Releases / 自定义清单 / NSIS 静默原地升级 / 旧绿色版覆盖）。"""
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
import urllib.parse
import urllib.request
import zipfile

from core.common import APP_VERSION, ROOT_DIR

_SEMVER_RE = re.compile(
    r"^\s*v?(\d+)(?:\.(\d+))?(?:\.(\d+))?(?:\.(\d+))?(?:[-._]?(alpha|a|beta|b|rc)[\.-]?(\d*))?\s*$",
    re.I,
)
_PRE_RANK = {"a": 1, "alpha": 1, "b": 2, "beta": 2, "rc": 3}


def parse_version(v):
    nums = [int(x) for x in re.findall(r"\d+", str(v or ""))]
    return tuple(nums[:4]) if nums else (0,)


def _semver_key(v: str):
    """生成支持 pre-release 比较的语义化版本键：0.10.0-alpha.2 < 0.10.0-beta.1 < 0.10.0。"""
    s = str(v or "").strip()
    m = _SEMVER_RE.match(s)
    if m:
        maj = int(m.group(1) or 0)
        minor = int(m.group(2) or 0)
        patch = int(m.group(3) or 0)
        extra = int(m.group(4) or 0)
        pre_tag = (m.group(5) or "").lower()
        pre_num = int(m.group(6) or 0) if pre_tag else 0
        # 正式版 (is_release=1) > 预发布版 (is_release=0)
        is_rel = 0 if pre_tag else 1
        pre_rank = _PRE_RANK.get(pre_tag, 0)
        return (maj, minor, patch, extra, is_rel, pre_rank, pre_num)
    nums = list(parse_version(s))
    while len(nums) < 4:
        nums.append(0)
    return (nums[0], nums[1], nums[2], nums[3], 1, 0, 0)


def is_newer(remote_v, local_v=APP_VERSION):
    return _semver_key(remote_v) > _semver_key(local_v)


def _http_get_json(url, timeout=15):
    req = urllib.request.Request(url, headers={
        "User-Agent": f"KotoDeck/{APP_VERSION}",
        "Accept": "application/json",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def _http_get_text(url, timeout=10, max_bytes=65536):
    req = urllib.request.Request(url, headers={
        "User-Agent": f"KotoDeck/{APP_VERSION}",
    })
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read(max_bytes).decode("utf-8", errors="replace")


def _extract_sha256_from_text(text):
    m = re.search(r"(?i)\bsha256\s*[:=]\s*([0-9a-f]{64})\b", str(text or ""))
    return m.group(1).lower() if m else ""


def _parse_digest_sha256(val):
    s = str(val or "").strip()
    m = re.fullmatch(r"(?i)(?:sha256\s*[:=]\s*)?([0-9a-f]{64})", s)
    return m.group(1).lower() if m else ""


def _parse_checksum_file(text, asset_name=""):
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
    return _extract_sha256_from_text(text)


def _resolve_release_sha256(assets, asset_name, notes="", *, proxy="", timeout=8):
    """按 资产 digest -> Release 正文 -> 伴随 .sha256 资产文件 顺序解析安装包 SHA256。"""
    target_low = str(asset_name or "").strip().lower()
    if target_low:
        for a in assets or []:
            if not isinstance(a, dict):
                continue
            if str(a.get("name") or "").strip().lower() == target_low:
                for key in ("digest", "sha256"):
                    h = _parse_digest_sha256(a.get(key))
                    if h:
                        return h
                break

    from_notes = _extract_sha256_from_text(notes)
    if from_notes:
        return from_notes

    if not target_low:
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
            txt = _http_get_text(_apply_proxy(dl, proxy), timeout=timeout)
            h = _parse_checksum_file(txt, asset_name)
            if h:
                return h
        except Exception:
            continue
    return ""


def _apply_proxy(url, prefix):
    p = (prefix or "").strip()
    if not p or not url:
        return url
    if url.startswith("https://github.com/") or url.startswith("https://raw.githubusercontent.com/"):
        return p.rstrip("/") + "/" + url
    return url


def _pick_release_asset(assets, proxy=""):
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
    return _apply_proxy(dl, proxy), name, kind


def check_update(settings):
    """检查是否有新版本，支持 GitHub Releases（stable / beta 通道）与自定义 version.json。"""
    source = (settings.get("update_source") or "github").strip().lower()
    channel = (settings.get("update_channel") or "stable").strip().lower()
    proxy = (settings.get("update_proxy_prefix") or "").strip()
    local_v = (settings.get("current_version") or APP_VERSION).strip().lstrip("vV")

    asset_name = ""
    asset_kind = ""
    if source == "manifest":
        murl = (settings.get("update_manifest_url") or "").strip()
        if not murl:
            raise ValueError("请先填写自定义版本清单 version.json 地址")
        data = _http_get_json(murl)
        entry = data.get(channel) if isinstance(data.get(channel), dict) else data
        latest = str(entry.get("version") or "").lstrip("vV")
        dl = _apply_proxy(str(entry.get("download_url") or ""), proxy)
        notes = str(entry.get("notes") or "")
        pub = str(entry.get("published_at") or "")
        html_url = str(entry.get("release_url") or "")
        sha256 = str(entry.get("sha256") or "").strip().lower() or _extract_sha256_from_text(notes)
        asset_name = os.path.basename(urllib.parse.urlparse(dl).path) if dl else ""
        low_nm = asset_name.lower()
        asset_kind = "nsis_installer" if (low_nm.endswith(".exe") and "setup" in low_nm) else ("portable_zip" if low_nm.endswith(".zip") else "exe")
    else:
        repo = (settings.get("update_repo") or "").strip().strip("/")
        if not repo or "/" not in repo:
            raise ValueError("请先在更新配置中填写 GitHub 仓库（格式如 juezei/KotoDeck）或改用自定义清单地址")
        if channel == "beta":
            arr = _http_get_json(f"https://api.github.com/repos/{repo}/releases?per_page=15")
            if not isinstance(arr, list) or not arr:
                raise RuntimeError("该仓库暂未发布任何 Release")
            published = [r for r in arr if isinstance(r, dict) and not r.get("draft")]
            if not published:
                raise RuntimeError("该仓库暂未发布公开 Release")
            # 按语义化版本选最高版本（避免旧热修复晚发布覆盖新版本）
            published.sort(
                key=lambda r: _semver_key(str(r.get("tag_name") or r.get("name") or "")),
                reverse=True,
            )
            rel = published[0]
        else:
            try:
                rel = _http_get_json(f"https://api.github.com/repos/{repo}/releases/latest")
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    raise RuntimeError("当前仓库暂无正式版（Stable）发布，可切换至 Beta 测试通道检查预发布版本") from e
                raise
        latest = str(rel.get("tag_name") or rel.get("name") or "").lstrip("vV")
        notes = str(rel.get("body") or "")
        pub = str(rel.get("published_at") or "")
        html_url = str(rel.get("html_url") or "")
        assets = rel.get("assets") or []
        dl, asset_name, asset_kind = _pick_release_asset(assets, proxy=proxy)
        sha256 = _resolve_release_sha256(assets, asset_name, notes, proxy=proxy)

    return {
        "current_version": local_v,
        "latest_version": latest or local_v,
        "has_update": bool(latest) and is_newer(latest, local_v),
        "channel": channel,
        "notes": notes,
        "release_notes": notes,
        "download_url": dl,
        "asset_name": asset_name,
        "asset_kind": asset_kind,
        "sha256": sha256,
        "release_url": html_url,
        "published_at": pub,
        "is_frozen": bool(getattr(sys, "frozen", False)),
    }


def _find_extracted_root(extract_dir):
    entries = [e for e in os.listdir(extract_dir) if not e.startswith("__MACOSX")]
    if len(entries) == 1 and os.path.isdir(os.path.join(extract_dir, entries[0])):
        sub = os.path.join(extract_dir, entries[0])
        if os.path.isfile(os.path.join(sub, "NextTrans.exe")) or os.path.isdir(os.path.join(sub, "web")):
            return sub
    return extract_dir


def _is_nsis_installer_url(url: str) -> bool:
    name = os.path.basename(urllib.parse.urlparse(url).path).lower()
    return name.endswith("-setup.exe") or ("setup" in name and name.endswith(".exe"))


def download_update(download_url, progress_cb=None, stop_event=None, expected_sha256=""):
    """流式下载更新包、可选校验 SHA256；NSIS 安装包保留原文件，ZIP 包自动解压。"""
    if not download_url:
        raise ValueError("更新包下载地址为空")
    parsed = urllib.parse.urlparse(download_url)
    if parsed.scheme not in ("http", "https"):
        raise ValueError("更新包下载地址必须为 http/https 协议")

    tmp_root = tempfile.mkdtemp(prefix="kotodeck_upd_")
    url_name = os.path.basename(parsed.path)
    is_nsis = _is_nsis_installer_url(download_url)
    is_exe = parsed.path.lower().endswith(".exe")
    if is_nsis:
        fname = re.sub(r"[^A-Za-z0-9._-]+", "_", url_name) or "KotoDeck_setup.exe"
        pkg_path = os.path.join(tmp_root, fname)
    else:
        pkg_path = os.path.join(tmp_root, "NextTrans_new.exe" if is_exe else "update.zip")

    req = urllib.request.Request(download_url, headers={"User-Agent": f"KotoDeck/{APP_VERSION}"})
    hasher = hashlib.sha256()
    with urllib.request.urlopen(req, timeout=120) as resp:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        with open(pkg_path, "wb") as f:
            while True:
                if stop_event and stop_event.is_set():
                    shutil.rmtree(tmp_root, ignore_errors=True)
                    raise RuntimeError("用户已取消下载")
                chunk = resp.read(65536)
                if not chunk:
                    break
                f.write(chunk)
                hasher.update(chunk)
                done += len(chunk)
                if progress_cb:
                    pct = round(done / total * 100, 1) if total > 0 else 0
                    progress_cb({
                        "phase": "downloading",
                        "stage": "downloading",
                        "downloaded": done,
                        "total": total,
                        "pct": pct,
                        "percent": int(round(pct)),
                    })

    actual_sha = hasher.hexdigest().lower()
    exp = (expected_sha256 or "").strip().lower()
    if exp and actual_sha != exp:
        shutil.rmtree(tmp_root, ignore_errors=True)
        raise ValueError(f"更新包 SHA256 校验失败（期望 {exp[:12]}…，实际 {actual_sha[:12]}…），已中止安装")

    if is_nsis:
        if progress_cb:
            progress_cb({"phase": "installing", "stage": "installing", "pct": 100, "percent": 100})
        return {
            "tmp_root": tmp_root,
            "kind": "nsis_installer",
            "installer_path": pkg_path,
            "src_dir": tmp_root,
            "sha256": actual_sha,
        }

    if is_exe:
        extract_dir = os.path.join(tmp_root, "extracted")
        os.makedirs(extract_dir, exist_ok=True)
        shutil.move(pkg_path, os.path.join(extract_dir, "NextTrans.exe"))
        return {"tmp_root": tmp_root, "kind": "exe", "src_dir": extract_dir, "sha256": actual_sha}

    if progress_cb:
        progress_cb({"phase": "extracting", "stage": "extracting", "pct": 100, "percent": 100})
    extract_dir = os.path.join(tmp_root, "extracted")
    os.makedirs(extract_dir, exist_ok=True)
    with zipfile.ZipFile(pkg_path, "r") as zf:
        zf.extractall(extract_dir)
    return {
        "tmp_root": tmp_root,
        "kind": "portable_zip",
        "src_dir": _find_extracted_root(extract_dir),
        "sha256": actual_sha,
    }


def schedule_nsis_upgrade(installer_path: str, tmp_root: str, target_dir: str | None = None, exit_process: bool = True):
    """在打包态调度 NSIS 静默原地升级：关闭桌面壳与后端 -> /S /D=<目录> 覆盖安装 -> 自动重启新版。"""
    install_dir = os.path.abspath(target_dir or ROOT_DIR)
    pid = os.getpid()
    bat_path = os.path.join(tmp_root, "_apply_nsis_update.bat")
    desktop_exe = os.path.join(install_dir, "kotodeck-desktop.exe")

    # 注意：NSIS 要求 /D= 必须位于命令行最后且不带引号，否则安装路径不生效
    bat = f"""@echo off
chcp 65001 >nul
timeout /t 1 /nobreak >nul
taskkill /F /IM kotodeck-desktop.exe >nul 2>&1
:waitloop
tasklist /FI "PID eq {pid}" 2>nul | find "{pid}" >nul
if not errorlevel 1 (
    timeout /t 1 /nobreak >nul
    goto waitloop
)
"{installer_path}" /S /D={install_dir}
if exist "{desktop_exe}" (
    start "" "{desktop_exe}"
)
timeout /t 2 /nobreak >nul
rmdir /s /q "{tmp_root}" >nul 2>&1
"""
    with open(bat_path, "w", encoding="utf-8") as f:
        f.write(bat)

    if exit_process:
        subprocess.Popen(["cmd.exe", "/c", bat_path], creationflags=0x08000000)

        def _delayed_exit():
            time.sleep(0.8)
            os._exit(0)

        threading.Thread(target=_delayed_exit, daemon=True).start()

    return {
        "applying": True,
        "mode": "nsis_silent_upgrade",
        "target_dir": install_dir,
        "bat_path": bat_path,
    }


def schedule_frozen_replace(src_dir, tmp_root):
    """兼容旧绿色版 .exe/.zip 覆盖更新。"""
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
