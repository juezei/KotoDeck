"""大模型客户端容错、HTML 报错中文化与连接测试超时回归测试。"""
import io
import unittest
from unittest.mock import patch

from core.translation import llm


class _FakeResponse:
    def __init__(self, body: str, content_type: str = "text/html; charset=utf-8"):
        self._buf = io.BytesIO(body.encode("utf-8"))
        self.headers = {"Content-Type": content_type}

    def read(self):
        return self._buf.read()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class _FakeOpener:
    def __init__(self, resp):
        self.resp = resp
        self.calls = 0

    def open(self, req, timeout=None):
        self.calls += 1
        return self.resp


class LlmClientTests(unittest.TestCase):
    def test_http_json_html_missing_v1_raises_chinese_hint_without_retry(self):
        opener = _FakeOpener(_FakeResponse("<!DOCTYPE html><html><body>Home</body></html>"))
        with patch.object(llm, "_opener_for", return_value=opener):
            with self.assertRaises(llm.NonRetryableHTTP) as ctx:
                llm._http_json("https://relay.example.com/chat/completions", method="POST", body={}, retries=3)
        msg = str(ctx.exception)
        self.assertIn("HTML", msg)
        self.assertIn("/v1", msg)
        self.assertNotIn("JSONDecodeError", msg)
        self.assertEqual(opener.calls, 1)

    def test_http_json_html_with_v1_raises_chinese_hint(self):
        opener = _FakeOpener(_FakeResponse("<html><body>Bad Gateway</body></html>"))
        with patch.object(llm, "_opener_for", return_value=opener):
            with self.assertRaises(llm.NonRetryableHTTP) as ctx:
                llm._http_json("https://api.example.com/v1/chat/completions", method="POST", body={}, retries=2)
        msg = str(ctx.exception)
        self.assertIn("网页", msg)
        self.assertNotIn("JSONDecodeError", msg)
        self.assertEqual(opener.calls, 1)

    def test_connection_allows_slow_model_timeout_above_25s(self):
        captured = {}

        def fake_call_llm(cfg, msgs):
            captured["timeout"] = cfg.get("timeout")
            captured["retries"] = cfg.get("http_retries")
            return "OK"

        with patch.object(llm, "call_llm", side_effect=fake_call_llm):
            res_default = llm.test_connection({"protocol": "openai", "api_key": "sk-test", "model": "gemini-3.1-pro"})
        self.assertEqual(captured["timeout"], 60)
        self.assertEqual(captured["retries"], 1)
        self.assertTrue(res_default["ok"])
        self.assertIn("ms", res_default)
        self.assertIn("latency_ms", res_default)

        with patch.object(llm, "call_llm", side_effect=fake_call_llm):
            llm.test_connection({"protocol": "openai", "api_key": "sk-test", "model": "gemini-3.1-pro", "timeout": 90})
        self.assertEqual(captured["timeout"], 90)

    def test_http_error_401_and_404_missing_v1_are_localized(self):
        import urllib.error

        def _err(code, body):
            return urllib.error.HTTPError(
                "https://relay.example.com/chat/completions", code, "Err", {}, io.BytesIO(body.encode("utf-8"))
            )

        with patch.object(llm, "_opener_for") as mock_op:
            mock_op.return_value.open.side_effect = _err(401, "<html>Unauthorized</html>")
            with self.assertRaises(llm.NonRetryableHTTP) as ctx401:
                llm._http_json("https://relay.example.com/v1/chat/completions", method="POST", body={}, retries=2)
        self.assertIn("401", str(ctx401.exception))
        self.assertIn("API Key", str(ctx401.exception))
        self.assertNotIn("<html>", str(ctx401.exception))

        with patch.object(llm, "_opener_for") as mock_op:
            mock_op.return_value.open.side_effect = _err(404, "<!DOCTYPE html><html>404</html>")
            with self.assertRaises(llm.NonRetryableHTTP) as ctx404:
                llm._http_json("https://relay.example.com/chat/completions", method="POST", body={}, retries=2)
        self.assertIn("404", str(ctx404.exception))
        self.assertIn("/v1", str(ctx404.exception))
        self.assertNotIn("<html>", str(ctx404.exception))

    def test_gemini_google_search_grounding_and_fallback_for_titles(self):
        from unittest.mock import patch
        from core.translation.llm import GeminiAdapter, NonRetryableHTTP

        calls = []

        def fake_http_json(url, method="GET", body=None, headers=None, timeout=90, retries=5):
            calls.append(dict(body or {}))
            if "tools" in (body or {}):
                raise NonRetryableHTTP("HTTP 400: google_search not supported on proxy")
            return {"candidates": [{"content": {"parts": [{"text": '{"g1": "堕落 / 崭新世界"}'}]}}]}

        ad = GeminiAdapter({"protocol": "gemini", "api_key": "fake-key", "model": "gemini-2.0-flash", "enable_web_search": True})
        with patch("core.translation.llm._http_json", side_effect=fake_http_json):
            out = ad.chat([{"role": "user", "content": "Fallen / Brand New World"}])
        self.assertEqual(calls[0].get("tools"), [{"google_search": {}}])
        self.assertNotIn("tools", calls[1])
        self.assertIn("堕落 / 崭新世界", out)


if __name__ == "__main__":
    unittest.main()
