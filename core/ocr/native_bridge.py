"""Tauri Rust 原生热路径回环桥接客户端（WinRT 进程内 OCR + Win32 原生截屏与框选遮罩）。

严格约束：
- 仅连接本机回环地址（127.0.0.1），使用随机 X-Koto-Native-Token 鉴权；
- 直接使用 http.client.HTTPConnection 绕过全局 HTTP/HTTPS 代理；
- 桥接未配置、非 Windows 或调用异常时返回 None，由调用方无缝回退 Python 兼容路径。
"""
from __future__ import annotations

import base64
import http.client
import json
import logging
import os
import threading
from typing import Any

_LOG = logging.getLogger("kotodeck.ocr.native_bridge")
_LOCK = threading.Lock()
_LOOPBACK_HOST = "127.0.0.1"
_STATE: dict[str, Any] = {
    "port": 0,
    "token": "",
}


def _load_env_bridge() -> tuple[int, str]:
    raw_port = str(os.environ.get("KOTODECK_NATIVE_PORT") or "").strip()
    token = str(os.environ.get("KOTODECK_NATIVE_TOKEN") or "").strip()
    if not raw_port or not token:
        return 0, ""
    try:
        port = int(raw_port)
    except ValueError:
        return 0, ""
    if not (1 <= port <= 65535):
        return 0, ""
    return port, token


def configure_native_bridge(port: int, token: str) -> bool:
    """在运行期注册 Tauri 原生桥接端点（仅供 Debug 开发期已鉴权握手接口使用）。"""
    try:
        port_num = int(port)
    except (TypeError, ValueError):
        return False
    tok = str(token or "").strip()
    if not (1 <= port_num <= 65535) or not tok:
        return False
    with _LOCK:
        _STATE["port"] = port_num
        _STATE["token"] = tok
    _LOG.info("Configured Tauri native bridge on loopback port=%d", port_num)
    return True


def clear_native_bridge() -> None:
    """清除运行期桥接配置（供单元测试与重置使用）。"""
    with _LOCK:
        _STATE["port"] = 0
        _STATE["token"] = ""


def _get_bridge_config() -> tuple[int, str]:
    with _LOCK:
        port = int(_STATE["port"] or 0)
        token = str(_STATE["token"] or "")
    if port > 0 and token:
        return port, token
    env_port, env_token = _load_env_bridge()
    if env_port > 0 and env_token:
        return env_port, env_token
    return 0, ""


def is_native_bridge_configured() -> bool:
    port, token = _get_bridge_config()
    return port > 0 and bool(token)


def _request_json_with_error(
    method: str,
    path: str,
    payload: dict[str, Any] | None = None,
    *,
    timeout: float = 30.0,
) -> tuple[dict[str, Any] | None, str]:
    port, token = _get_bridge_config()
    if port <= 0 or not token:
        return None, "unconfigured"
    body_bytes = None
    headers = {"X-Koto-Native-Token": token}
    if payload is not None:
        body_bytes = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json; charset=utf-8"
        headers["Content-Length"] = str(len(body_bytes))

    conn = None
    try:
        conn = http.client.HTTPConnection(_LOOPBACK_HOST, port, timeout=timeout)
        conn.request(method, path, body=body_bytes, headers=headers)
        resp = conn.getresponse()
        raw = resp.read()
        if resp.status != 200:
            _LOG.warning("Native bridge %s %s returned HTTP %d", method, path, resp.status)
            return None, f"HTTP {resp.status}"
        data = json.loads(raw.decode("utf-8"))
        if isinstance(data, dict):
            return data, ""
        return None, "invalid_response"
    except Exception as exc:
        _LOG.warning("Native bridge %s %s failed: %s", method, path, exc)
        return None, str(exc) or exc.__class__.__name__
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


def _request_json(
    method: str,
    path: str,
    payload: dict[str, Any] | None = None,
    *,
    timeout: float = 30.0,
) -> dict[str, Any] | None:
    data, _ = _request_json_with_error(method, path, payload, timeout=timeout)
    return data


def ping_native_bridge(timeout: float = 1.5) -> dict[str, Any] | None:
    """探测原生桥接是否存活并返回能力列表。"""
    return _request_json("GET", "/native/ping", timeout=timeout)


def _normalize_ocr_item(item: Any) -> dict[str, Any]:
    if not isinstance(item, dict):
        return {"text": "", "lines": [], "error": "原生 OCR 返回格式异常", "lang": "", "available_langs": []}
    avail = item.get("available_langs")
    if isinstance(avail, str):
        avail_list = [avail] if avail else []
    elif isinstance(avail, list):
        avail_list = [str(x) for x in avail if x]
    else:
        avail_list = []
    return {
        "text": str(item.get("text") or ""),
        "lines": item.get("lines") if isinstance(item.get("lines"), list) else [],
        "error": str(item.get("error") or "").strip(),
        "lang": str(item.get("lang") or "").strip(),
        "available_langs": avail_list,
    }


def native_ocr_bytes(img_bytes: bytes, preferred_lang: str = "auto", *, timeout: float = 30.0) -> dict[str, Any] | None:
    """通过 Rust WinRT 进程内 OCR 直接识别内存图片字节；不可用时返回 None。"""
    if not img_bytes or not is_native_bridge_configured():
        return None
    data = _request_json(
        "POST",
        "/native/ocr/bytes",
        {
            "image_b64": base64.b64encode(img_bytes).decode("ascii"),
            "preferred_lang": str(preferred_lang or "auto").strip().lower() or "auto",
        },
        timeout=timeout,
    )
    if data is None:
        return None
    return _normalize_ocr_item(data)


def native_ocr_files(file_paths: list[str], preferred_lang: str = "auto") -> dict[str, dict[str, Any]] | None:
    """通过 Rust WinRT 进程内 OCR 批量识别磁盘图片；不可用时返回 None。"""
    if not file_paths or not is_native_bridge_configured():
        return None
    abs_paths = [os.path.abspath(p) for p in file_paths]
    data = _request_json(
        "POST",
        "/native/ocr/files",
        {
            "paths": abs_paths,
            "preferred_lang": str(preferred_lang or "auto").strip().lower() or "auto",
        },
        timeout=max(60.0, len(abs_paths) * 2.0),
    )
    if data is None or not isinstance(data.get("results"), dict):
        return None
    out: dict[str, dict[str, Any]] = {}
    for path_key, raw_item in data["results"].items():
        out[os.path.abspath(path_key)] = _normalize_ocr_item(raw_item)
    return out


def native_capture_screen_box(x1: int, y1: int, x2: int, y2: int) -> bytes | None:
    """通过 Rust Win32 GDI 原生抓取指定屏幕矩形并返回 PNG 字节；不可用时返回 None。"""
    if not is_native_bridge_configured():
        return None
    data = _request_json(
        "POST",
        "/native/screen/capture-box",
        {"x1": int(x1), "y1": int(y1), "x2": int(x2), "y2": int(y2)},
        timeout=15.0,
    )
    if data is None or not data.get("ok") or not data.get("image_b64"):
        return None
    try:
        return base64.b64decode(str(data["image_b64"]))
    except Exception as exc:
        _LOG.warning("Native capture base64 decode failed: %s", exc)
        return None


def native_pick_screen_region() -> dict[str, Any] | None:
    """通过 Rust Win32 原生框选遮罩截取屏幕区域；未配置桥接时返回 None，已配置但超时/异常时返回结构化错误。"""
    if not is_native_bridge_configured():
        return None
    _LOG.info("Native bridge POST /native/screen/pick start")
    data, err = _request_json_with_error("POST", "/native/screen/pick", {}, timeout=300.0)
    if data is None:
        is_timeout = "timed out" in err.lower() or "timeout" in err.lower()
        reason = (
            "原生框选截屏等待超时（超过 5 分钟未完成框选或遮罩被系统阻断），请重试"
            if is_timeout
            else f"原生框选截屏调用失败（{err}），请重试或重启 KotoDeck"
        )
        return {
            "status": "error",
            "image_bytes": None,
            "box": None,
            "reason": reason,
        }
    status = str(data.get("status") or "error")
    box = data.get("box")
    _LOG.info("Native bridge POST /native/screen/pick done: status=%s box=%s", status, box)
    img_bytes = None
    if data.get("image_b64"):
        try:
            img_bytes = base64.b64decode(str(data["image_b64"]))
        except Exception as exc:
            _LOG.warning("Native pick base64 decode failed: %s", exc)
            return {
                "status": "error",
                "image_bytes": None,
                "box": None,
                "reason": "原生框选截屏数据解析失败",
            }
    return {
        "status": status,
        "image_bytes": img_bytes,
        "box": list(box) if isinstance(box, list) and len(box) == 4 else None,
        "reason": str(data.get("reason") or ""),
    }
