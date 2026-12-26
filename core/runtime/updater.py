"""应用版本检查与自动更新（支持 CDN latest.json / GitHub Releases / ETag / 网页降级 / NSIS 静默原地升级）。"""
import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import zipfile

from core.common import APP_VERSION, ROOT_DIR
from core.runtime.process_manager import spawn_independent_process
from core.runtime.updater_github import (
    clear_etag_cache as clear_etag_cache,
    fetch_github_release_info,
    format_github_http_error as format_github_http_error,
    http_get_json as _http_get_json_impl,
    http_get_text as _http_get_text_impl,
    http_resolve_redirect as _http_resolve_redirect_impl,
    is_rate_limit_error as is_rate_limit_error,
)
from core.runtime.updater_parsers import (
    apply_proxy as _apply_proxy,
    extract_sha256_from_text as _extract_sha256_from_text,
    infer_asset_kind as _infer_asset_kind,
    parse_checksum_file,
    parse_digest_sha256 as _parse_digest_sha256,
    parse_expanded_assets_html as parse_expanded_assets_html,
    parse_releases_atom as parse_releases_atom,
    pick_release_asset,
    resolve_release_sha256 as _resolve_release_sha256_impl,
)

# 保持历史内部符号兼容导出
_parse_checksum_file = parse_checksum_file
_pick_release_asset = pick_release_asset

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
    return _http_get_json_impl(url, timeout=timeout)


def _http_get_text(url, timeout=10, max_bytes=262144):
    return _http_get_text_impl(url, timeout=timeout, max_bytes=max_bytes)


def _http_resolve_redirect(url, timeout=12) -> str:
    return _http_resolve_redirect_impl(url, timeout=timeout)


def _resolve_release_sha256(assets, asset_name, notes="", *, proxy="", timeout=8):
    return _resolve_release_sha256_impl(
        assets, asset_name, notes, proxy=proxy, timeout=timeout, http_get_text_fn=_http_get_text
    )


def check_update(settings):
    """检查是否有新版本，支持 GitHub Releases（stable / beta 三层容错）与自定义 version.json。"""
    source = (settings.get("update_source") or "github").strip().lower()
    channel = (settings.get("update_channel") or "stable").strip().lower()
    proxy = (settings.get("update_proxy_prefix") or "").strip()
    local_v = (settings.get("current_version") or APP_VERSION).strip().lstrip("vV")

    check_source = source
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
        sha256 = _parse_digest_sha256(entry.get("sha256")) or _extract_sha256_from_text(notes)
        asset_name = os.path.basename(urllib.parse.urlparse(dl).path) if dl else ""
        asset_kind = _infer_asset_kind(asset_name) if asset_name else ""
    else:
        repo = (settings.get("update_repo") or "").strip().strip("/")
        if not repo or "/" not in repo:
            raise ValueError("请先在更新配置中填写 GitHub 仓库（格式如 juezei/KotoDeck）或改用自定义清单地址")
        info = fetch_github_release_info(
            repo,
            channel,
            proxy,
            http_get_json_fn=_http_get_json,
            http_get_text_fn=_http_get_text,
            http_resolve_redirect_fn=_http_resolve_redirect,
            semver_key_fn=_semver_key,
        )
        latest = info["latest"]
        notes = info["notes"]
        pub = info["published_at"]
        html_url = info["html_url"]
        dl = info["download_url"]
        asset_name = info["asset_name"]
        asset_kind = info["asset_kind"]
        sha256 = info["sha256"]
        check_source = info.get("check_source") or "github_api"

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
        "check_source": check_source,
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
        spawn_independent_process(["cmd.exe", "/c", bat_path], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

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

    spawn_independent_process(["cmd.exe", "/c", bat_path], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def _delayed_exit():
        time.sleep(0.8)
        os._exit(0)

    threading.Thread(target=_delayed_exit, daemon=True).start()
    return {"applying": True, "target_dir": target_dir}
