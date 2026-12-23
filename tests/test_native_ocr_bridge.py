"""方案 B：Rust 原生回环桥接客户端、鉴权握手与无缝回退单元测试。"""
import base64
import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer, ThreadingHTTPServer
import io
import json
import threading
import unittest
from unittest.mock import patch

from PIL import Image

from core.ocr import native_bridge as nb
from core.ocr.recognition import win_ocr_bytes, win_ocr_files
from core.ocr.screen_ocr import capture_screen_box, capture_screen_region_detailed, pick_screen_box
from server import app as server_app


def _make_png(w=40, h=20) -> bytes:
    im = Image.new("RGB", (w, h), (20, 40, 60))
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


class _FakeNativeBridgeHandler(BaseHTTPRequestHandler):
    expected_token = "secret-native-tok"
    sample_png = _make_png(80, 40)

    def log_message(self, fmt, *args):
        pass

    def _send(self, status, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _check_tok(self):
        if (self.headers.get("X-Koto-Native-Token") or "") != self.expected_token:
            self._send(403, {"error": "forbidden"})
            return False
        return True

    def do_GET(self):
        if not self._check_tok():
            return
        if self.path == "/native/ping":
            self._send(200, {"ok": True, "platform": "windows", "capabilities": ["win_ocr", "screen_capture", "screen_pick"]})
            return
        self._send(404, {"error": "not found"})

    def do_POST(self):
        if not self._check_tok():
            return
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n).decode("utf-8")) if n else {}
        if self.path == "/native/ocr/bytes":
            self._send(200, {
                "text": "こんにちは",
                "lines": [{"text": "こんにちは", "box": [10, 20, 100, 40]}],
                "error": "",
                "lang": body.get("preferred_lang") or "ja-JP",
                "available_langs": ["ja-JP", "en-US"],
            })
            return
        if self.path == "/native/ocr/files":
            results = {}
            for p in body.get("paths") or []:
                results[p] = {
                    "text": "HELLO",
                    "lines": [{"text": "HELLO", "box": [0, 0, 50, 20]}],
                    "error": "",
                    "lang": "en-US",
                    "available_langs": ["en-US"],
                }
            self._send(200, {"ok": True, "results": results})
            return
        if self.path == "/native/screen/capture-box":
            self._send(200, {"ok": True, "image_b64": base64.b64encode(self.sample_png).decode("ascii")})
            return
        if self.path == "/native/screen/pick":
            self._send(200, {
                "status": "ok",
                "box": [10, 20, 90, 60],
                "image_b64": base64.b64encode(self.sample_png).decode("ascii"),
                "reason": "",
            })
            return
        self._send(404, {"error": "not found"})


class NativeOcrBridgeTests(unittest.TestCase):
    def setUp(self):
        nb.clear_native_bridge()
        self.srv = HTTPServer(("127.0.0.1", 0), _FakeNativeBridgeHandler)
        self.port = self.srv.server_address[1]
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self._cleanup)

    def _cleanup(self):
        nb.clear_native_bridge()
        self.srv.shutdown()
        self.srv.server_close()

    def test_configure_validation_and_ocr_bytes_scaling(self):
        self.assertFalse(nb.configure_native_bridge(0, "tok"))
        self.assertFalse(nb.configure_native_bridge(70000, "tok"))
        self.assertFalse(nb.configure_native_bridge(self.port, ""))
        self.assertTrue(nb.configure_native_bridge(self.port, _FakeNativeBridgeHandler.expected_token))

        ping = nb.ping_native_bridge()
        self.assertTrue(ping and ping["ok"])
        self.assertIn("win_ocr", ping["capabilities"])

        # 小图放大 2 倍送入 OCR 后坐标框应自动按比例缩小还原
        small_png = _make_png(40, 20)
        with patch("core.ocr.recognition.subprocess.run") as mock_ps:
            res = win_ocr_bytes(small_png, preferred_lang="ja")
            mock_ps.assert_not_called()
        self.assertEqual(res["text"], "こんにちは")
        self.assertEqual(res["lines"][0]["box"], [5, 10, 50, 20])
        self.assertEqual(res["available_langs"], ["ja-JP", "en-US"])

    def test_ocr_files_and_screen_capture_prefer_native_bridge(self):
        nb.configure_native_bridge(self.port, _FakeNativeBridgeHandler.expected_token)

        with patch("core.ocr.recognition.subprocess.run") as mock_ps:
            res_map = win_ocr_files([r"C:\tmp\a.png"], preferred_lang="en")
            mock_ps.assert_not_called()
        self.assertEqual(len(res_map), 1)
        only = next(iter(res_map.values()))
        self.assertEqual(only["text"], "HELLO")

        with patch("core.ocr.screen_ocr.ImageGrab.grab") as mock_grab:
            png = capture_screen_box([10, 20, 90, 60])
            mock_grab.assert_not_called()
        self.assertEqual(png, _FakeNativeBridgeHandler.sample_png)

        with patch("core.ocr.screen_ocr._pick_screen_box_state") as mock_tk:
            cap = capture_screen_region_detailed()
            box = pick_screen_box()
            mock_tk.assert_not_called()
        self.assertEqual(cap["status"], "ok")
        self.assertEqual(cap["box"], [10, 20, 90, 60])
        self.assertEqual(cap["image_bytes"], _FakeNativeBridgeHandler.sample_png)
        self.assertEqual(box, {"x1": 10, "y1": 20, "x2": 90, "y2": 60})

    def test_http_register_bridge_and_wrong_token_fallback(self):
        api_srv = ThreadingHTTPServer(("127.0.0.1", 0), server_app.Handler)
        api_port = api_srv.server_address[1]
        threading.Thread(target=api_srv.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (api_srv.shutdown(), api_srv.server_close()))

        def post_api(path, body):
            conn = http.client.HTTPConnection("127.0.0.1", api_port, timeout=5)
            conn.request(
                "POST",
                path,
                json.dumps(body),
                {"X-NT-Token": server_app.API_TOKEN, "Content-Type": "application/json"},
            )
            resp = conn.getresponse()
            data = json.loads(resp.read().decode("utf-8"))
            conn.close()
            return resp.status, data

        st_bad, _ = post_api("/api/ocr/native-bridge", {"port": -1, "token": "x"})
        self.assertEqual(st_bad, 400)

        st_ok, data_ok = post_api(
            "/api/ocr/native-bridge",
            {"port": self.port, "token": _FakeNativeBridgeHandler.expected_token},
        )
        self.assertEqual(st_ok, 200)
        self.assertTrue(data_ok["active"])

        # 错误令牌时 bridge 返回 None，不抛异常，可交由调用方无缝回退
        nb.configure_native_bridge(self.port, "wrong-token")
        self.assertIsNone(nb.ping_native_bridge())
        self.assertIsNone(nb.native_ocr_bytes(_make_png()))

        # 回归问题 52：已配置原生桥接时 /native/screen/pick 失败/超时返回结构化错误，严禁回退已剔除的 tkinter 崩 500
        with patch("core.ocr.screen_ocr._pick_screen_box_state") as mock_tk:
            cap_err = capture_screen_region_detailed()
            mock_tk.assert_not_called()
        self.assertEqual(cap_err["status"], "error")
        self.assertIn("原生框选截屏", cap_err["reason"])
        with patch("core.ocr.screen_ocr._pick_screen_box_state") as mock_tk:
            with self.assertRaisesRegex(RuntimeError, "原生框选截屏"):
                pick_screen_box()
            mock_tk.assert_not_called()

        # 两段式 /api/ocr/capture 正常返回 image_b64；失败时返回 ok=False 结构化错误
        nb.configure_native_bridge(self.port, _FakeNativeBridgeHandler.expected_token)
        st_cap, data_cap = post_api("/api/ocr/capture", {})
        self.assertEqual(st_cap, 200)
        self.assertTrue(data_cap["ok"])
        self.assertEqual(data_cap["box"], [10, 20, 90, 60])
        self.assertTrue(bool(data_cap["image_b64"]))

        nb.configure_native_bridge(self.port, "wrong-token")
        st_cap_err, data_cap_err = post_api("/api/ocr/capture", {})
        self.assertEqual(st_cap_err, 200)
        self.assertFalse(data_cap_err["ok"])
        self.assertEqual(data_cap_err["reason_code"], "capture_failed")
        self.assertIn("原生框选截屏", data_cap_err["error"])

    def test_screen_ocr_imports_without_tkinter(self):
        """Regression: Sidecar 剔除 tkinter 后导入 core.ocr.screen_ocr 不得在顶层崩溃。"""
        import subprocess
        import sys

        code = (
            "import sys; sys.modules['tkinter'] = None; "
            "import core.ocr.screen_ocr as m; "
            "assert hasattr(m, 'capture_screen_region_detailed')"
        )
        proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr or proc.stdout)


if __name__ == "__main__":
    unittest.main()
