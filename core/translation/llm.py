"""多协议大模型翻译适配层：统一封装 OpenAI 兼容 / Anthropic Claude / Google Gemini / 本地 Ollama。"""
import json
import random
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

_KEY_POOL_LOCK = threading.Lock()
_KEY_POOL_IDX = {}


def parse_api_keys(raw_key):
    """支持单个 Key 或用逗号/换行分隔的多个 Key。"""
    if not raw_key:
        return []
    parts = [x.strip() for x in re.split(r"[\r\n,]+", str(raw_key)) if x.strip()]
    return parts


def pick_api_key(raw_key, pool_id="default"):
    keys = parse_api_keys(raw_key)
    if not keys:
        return ""
    if len(keys) == 1:
        return keys[0]
    with _KEY_POOL_LOCK:
        idx = _KEY_POOL_IDX.get(pool_id, 0) % len(keys)
        _KEY_POOL_IDX[pool_id] = (idx + 1) % len(keys)
        return keys[idx]


class NonRetryableHTTP(Exception):
    pass


PROVIDER_PRESETS = [
    {"id": "deepseek", "label": "DeepSeek", "protocol": "openai", "api_base": "https://api.deepseek.com/v1", "model": "deepseek-chat", "need_key": True},
    {"id": "openai", "label": "OpenAI", "protocol": "openai", "api_base": "https://api.openai.com/v1", "model": "gpt-4o-mini", "need_key": True},
    {"id": "siliconflow", "label": "硅基流动", "protocol": "openai", "api_base": "https://api.siliconflow.cn/v1", "model": "Qwen/Qwen2.5-72B-Instruct", "need_key": True},
    {"id": "openrouter", "label": "OpenRouter", "protocol": "openai", "api_base": "https://openrouter.ai/api/v1", "model": "deepseek/deepseek-chat", "need_key": True},
    {"id": "anthropic", "label": "Claude (原生)", "protocol": "anthropic", "api_base": "https://api.anthropic.com", "model": "claude-3-5-sonnet-20241022", "need_key": True},
    {"id": "gemini", "label": "Gemini (原生)", "protocol": "gemini", "api_base": "https://generativelanguage.googleapis.com/v1beta", "model": "gemini-2.0-flash", "need_key": True},
    {"id": "ollama", "label": "本地 Ollama", "protocol": "ollama", "api_base": "http://127.0.0.1:11434", "model": "qwen2.5:14b", "need_key": False},
    {"id": "custom", "label": "自定义中转站", "protocol": "openai", "api_base": "https://api.openai.com/v1", "model": "gpt-4o-mini", "need_key": True},
]


def _opener_for(url):
    low = (url or "").lower()
    if "127.0.0.1" in low or "localhost" in low:
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener()


def _http_json(url, method="GET", body=None, headers=None, timeout=90, retries=5):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    hdrs = {"User-Agent": "NextTrans/0.6"}
    if body is not None:
        hdrs["Content-Type"] = "application/json"
    if headers:
        hdrs.update(headers)

    last_err = None
    for attempt in range(max(1, int(retries))):
        wait = min(60, 2 ** attempt * 2) + random.uniform(0, 1)
        try:
            req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
            with _opener_for(url).open(req, timeout=timeout) as resp:
                ctype = (resp.headers.get("Content-Type") or "").lower() if resp.headers else ""
                raw = resp.read().decode("utf-8", errors="replace")
            if not raw.strip():
                return {}
            try:
                return json.loads(raw)
            except json.JSONDecodeError as je:
                head = raw.lstrip()[:200].lower()
                is_html = "text/html" in ctype or head.startswith(("<!doctype", "<html"))
                if is_html:
                    low_url = (url or "").lower()
                    if "/v1" not in low_url and "/api/" not in low_url:
                        raise NonRetryableHTTP(
                            "接口返回了网页 (HTML) 而非 JSON，请检查 API Base URL 是否缺少 /v1 路径（例如 https://你的域名/v1）"
                        ) from je
                    raise NonRetryableHTTP(
                        "接口返回了网页 (HTML) 而非 JSON，请检查 API Base URL、代理或服务商状态"
                    ) from je
                raise NonRetryableHTTP(
                    "接口返回内容不是有效的 JSON，请检查 API Base URL 与接口协议是否正确"
                ) from je
        except NonRetryableHTTP:
            raise
        except urllib.error.HTTPError as e:
            detail_raw = e.read().decode("utf-8", "replace")[:300]
            detail_low = detail_raw.lstrip().lower()
            is_html_err = detail_low.startswith(("<!doctype", "<html"))
            detail_clean = "" if is_html_err else detail_raw.strip()
            low_url = (url or "").lower()
            if e.code == 401:
                last_err = f"HTTP 401 认证失败，请检查 API Key 是否正确或已过期{f'（{detail_clean}）' if detail_clean else ''}"
            elif e.code == 403:
                last_err = f"HTTP 403 拒绝访问，请检查 API Key 权限、额度或地区限制{f'（{detail_clean}）' if detail_clean else ''}"
            elif e.code == 404:
                hint = "，请检查 API Base URL 是否缺少 /v1 路径或模型名称是否正确" if ("/v1" not in low_url and "/api/" not in low_url) else "，请检查 API Base URL 或模型名称是否正确"
                last_err = f"HTTP 404 接口地址不存在{hint}{f'（{detail_clean}）' if detail_clean else ''}"
            else:
                last_err = f"HTTP {e.code}: {detail_clean or '服务端返回了异常网页响应'}"
            if e.code in (400, 401, 403, 404):
                raise NonRetryableHTTP(last_err) from e
            ra = e.headers.get("Retry-After") if e.headers else None
            if ra and ra.isdigit():
                wait = max(wait, int(ra))
        except TimeoutError:
            last_err = f"请求超时（超过 {timeout} 秒），若模型响应较慢请稍后重试或调大超时时间"
        except urllib.error.URLError as e:
            reason = getattr(e, "reason", e)
            if isinstance(reason, TimeoutError) or "timed out" in str(reason).lower():
                last_err = f"请求超时（超过 {timeout} 秒），若模型响应较慢请稍后重试或调大超时时间"
            else:
                last_err = f"网络连接失败（{reason}），请检查 API Base URL、网络或代理设置"
        except Exception as e:
            last_err = f"{type(e).__name__}: {e}"
        if attempt < retries - 1:
            time.sleep(wait)
    raise RuntimeError(f"接口请求失败（已重试 {retries} 次）：{last_err}")


class LLMAdapter:
    def __init__(self, cfg):
        self.cfg = cfg
        self.api_base = (cfg.get("api_base") or "").strip().rstrip("/")
        self.raw_api_key = (cfg.get("api_key") or "").strip()
        self.api_key = pick_api_key(self.raw_api_key, pool_id=f"{cfg.get('protocol','openai')}:{self.api_base}")
        self.model = (cfg.get("model") or "").strip()
        self.temperature = float(cfg.get("temperature", 0.3))
        self.timeout = int(cfg.get("timeout", 90))
        self.retries = int(cfg.get("http_retries", 5))

    def chat_with_usage(self, messages):
        return self.chat(messages), {"prompt_tokens": 0, "completion_tokens": 0, "cached_tokens": 0}

    def chat(self, messages):
        raise NotImplementedError

    def list_models(self):
        return []


class OpenAIAdapter(LLMAdapter):
    def _base(self):
        b = (self.api_base or "https://api.openai.com/v1").rstrip("/")
        for suf in ("/chat/completions", "/models"):
            if b.endswith(suf):
                b = b[:-len(suf)]
        return b

    def _headers(self):
        return {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}

    def chat_with_usage(self, messages):
        base = self._base()
        body = {"model": self.model, "messages": messages, "temperature": self.temperature}
        search_patched = False
        if self.cfg.get("enable_web_search"):
            low_base = base.lower()
            if "openrouter.ai" in low_base and not self.model.endswith(":online"):
                body["model"] = f"{self.model}:online"
                search_patched = True
            elif "dashscope" in low_base or "aliyuncs.com" in low_base:
                body["enable_search"] = True
                search_patched = True
        try:
            data = _http_json(
                base + "/chat/completions",
                method="POST",
                body=body,
                headers=self._headers(),
                timeout=self.timeout,
                retries=self.retries,
            )
        except NonRetryableHTTP as e:
            if search_patched and "HTTP 400" in str(e):
                plain_body = {"model": self.model, "messages": messages, "temperature": self.temperature}
                data = _http_json(
                    base + "/chat/completions",
                    method="POST",
                    body=plain_body,
                    headers=self._headers(),
                    timeout=self.timeout,
                    retries=self.retries,
                )
            else:
                raise
        text = data["choices"][0]["message"].get("content") or ""
        u = data.get("usage") or {}
        cached = int(u.get("prompt_cache_hit_tokens") or (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
        usage = {
            "prompt_tokens": int(u.get("prompt_tokens") or 0),
            "completion_tokens": int(u.get("completion_tokens") or 0),
            "cached_tokens": cached,
        }
        return text, usage

    def chat(self, messages):
        return self.chat_with_usage(messages)[0]

    def list_models(self):
        data = _http_json(self._base() + "/models", method="GET", headers=self._headers(), timeout=20, retries=1)
        arr = data.get("data") if isinstance(data, dict) else []
        return sorted({str(x.get("id")) for x in (arr or []) if isinstance(x, dict) and x.get("id")})


class AnthropicAdapter(LLMAdapter):
    def _endpoint(self, suffix):
        base = (self.api_base or "https://api.anthropic.com").rstrip("/")
        for suf in ("/messages", "/models"):
            if base.endswith(suf):
                base = base[:-len(suf)]
        if base.endswith("/v1"):
            return f"{base}/{suffix.lstrip('/')}"
        return f"{base}/v1/{suffix.lstrip('/')}"

    def _headers(self):
        return {"x-api-key": self.api_key, "anthropic-version": "2023-06-01"}

    def chat_with_usage(self, messages):
        sys_parts, conv = [], []
        for m in messages:
            role, content = m.get("role", "user"), m.get("content", "")
            if role == "system":
                sys_parts.append(content)
            else:
                conv.append({"role": "assistant" if role == "assistant" else "user", "content": content})
        payload = {
            "model": self.model,
            "max_tokens": int(self.cfg.get("max_tokens") or 4096),
            "temperature": self.temperature,
            "messages": conv or [{"role": "user", "content": "Hello"}],
        }
        if sys_parts:
            payload["system"] = "\n\n".join(sys_parts)
        data = _http_json(self._endpoint("messages"), method="POST", body=payload, headers=self._headers(), timeout=self.timeout, retries=self.retries)
        parts = [c.get("text", "") for c in data.get("content", []) if isinstance(c, dict) and c.get("type") == "text"]
        u = data.get("usage") or {}
        usage = {
            "prompt_tokens": int(u.get("input_tokens") or 0),
            "completion_tokens": int(u.get("output_tokens") or 0),
            "cached_tokens": int(u.get("cache_read_input_tokens") or 0),
        }
        return "".join(parts), usage

    def chat(self, messages):
        return self.chat_with_usage(messages)[0]

    def list_models(self):
        try:
            data = _http_json(self._endpoint("models"), method="GET", headers=self._headers(), timeout=20, retries=1)
            arr = data.get("data") if isinstance(data, dict) else []
            got = sorted({str(x.get("id")) for x in (arr or []) if isinstance(x, dict) and x.get("id")})
            if got:
                return got
        except Exception:
            pass
        return ["claude-3-5-sonnet-20241022", "claude-3-5-haiku-20241022", "claude-3-7-sonnet-20250219"]


class GeminiAdapter(LLMAdapter):
    def _base(self):
        b = (self.api_base or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
        if b.endswith("/models"):
            b = b[:-len("/models")]
        if not b.endswith("/v1beta") and not b.endswith("/v1"):
            b = b + "/v1beta"
        return b

    def _headers(self):
        return {"x-goog-api-key": self.api_key} if self.api_key else {}

    def chat_with_usage(self, messages):
        model = self.model or "gemini-2.0-flash"
        if model.startswith("models/"):
            model = model[len("models/"):]
        url = f"{self._base()}/models/{urllib.parse.quote(model)}:generateContent?key={urllib.parse.quote(self.api_key)}"
        sys_parts, contents = [], []
        for m in messages:
            role, text = m.get("role", "user"), m.get("content", "")
            if role == "system":
                sys_parts.append(text)
            else:
                contents.append({"role": "model" if role == "assistant" else "user", "parts": [{"text": text}]})
        payload = {
            "contents": contents or [{"role": "user", "parts": [{"text": "Hello"}]}],
            "generationConfig": {"temperature": self.temperature},
            "safetySettings": [
                {"category": c, "threshold": "BLOCK_NONE"}
                for c in (
                    "HARM_CATEGORY_HARASSMENT",
                    "HARM_CATEGORY_HATE_SPEECH",
                    "HARM_CATEGORY_SEXUALLY_EXPLICIT",
                    "HARM_CATEGORY_DANGEROUS_CONTENT",
                )
            ],
        }
        if sys_parts:
            payload["systemInstruction"] = {"parts": [{"text": "\n\n".join(sys_parts)}]}
        use_search = bool(self.cfg.get("enable_web_search"))
        if use_search:
            payload["tools"] = [{"google_search": {}}]
        try:
            data = _http_json(url, method="POST", body=payload, headers=self._headers(), timeout=self.timeout, retries=self.retries)
        except NonRetryableHTTP as e:
            if use_search and "HTTP 400" in str(e):
                payload.pop("tools", None)
                data = _http_json(url, method="POST", body=payload, headers=self._headers(), timeout=self.timeout, retries=self.retries)
            else:
                raise
        cands = data.get("candidates") or []
        text = ""
        if cands:
            parts = cands[0].get("content", {}).get("parts", [])
            text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
        um = data.get("usageMetadata") or {}
        usage = {
            "prompt_tokens": int(um.get("promptTokenCount") or 0),
            "completion_tokens": int(um.get("candidatesTokenCount") or 0),
            "cached_tokens": int(um.get("cachedContentTokenCount") or 0),
        }
        return text, usage

    def chat(self, messages):
        return self.chat_with_usage(messages)[0]

    def list_models(self):
        url = f"{self._base()}/models?key={urllib.parse.quote(self.api_key)}"
        data = _http_json(url, method="GET", headers=self._headers(), timeout=20, retries=1)
        out = []
        raw_list = data.get("models") if isinstance(data, dict) else []
        if not raw_list and isinstance(data, dict) and isinstance(data.get("data"), list):
            raw_list = data["data"]
        for m in raw_list or []:
            if not isinstance(m, dict):
                continue
            methods = m.get("supportedGenerationMethods") or []
            if methods and "generateContent" not in methods:
                continue
            name = str(m.get("name") or m.get("id") or "")
            if name.startswith("models/"):
                name = name[len("models/"):]
            if name:
                out.append(name)
        return sorted(set(out))


class OllamaAdapter(LLMAdapter):
    def _base(self):
        b = (self.api_base or "http://127.0.0.1:11434").rstrip("/")
        return b[:-3] if b.endswith("/v1") else b

    def chat_with_usage(self, messages):
        payload = {"model": self.model, "messages": messages, "stream": False, "options": {"temperature": self.temperature}}
        data = _http_json(f"{self._base()}/api/chat", method="POST", body=payload, timeout=self.timeout, retries=self.retries)
        text = (data.get("message") or {}).get("content") or ""
        usage = {
            "prompt_tokens": int(data.get("prompt_eval_count") or 0),
            "completion_tokens": int(data.get("eval_count") or 0),
            "cached_tokens": 0,
        }
        return text, usage

    def chat(self, messages):
        return self.chat_with_usage(messages)[0]

    def list_models(self):
        data = _http_json(f"{self._base()}/api/tags", method="GET", timeout=15, retries=1)
        return sorted({str(x.get("name")) for x in (data.get("models") or []) if isinstance(x, dict) and x.get("name")})


ADAPTER_MAP = {
    "openai": OpenAIAdapter,
    "anthropic": AnthropicAdapter,
    "gemini": GeminiAdapter,
    "ollama": OllamaAdapter,
}


def get_llm_adapter(cfg):
    proto = (cfg.get("protocol") or "openai").strip().lower()
    cls = ADAPTER_MAP.get(proto)
    if not cls:
        raise ValueError(f"不支持的大模型协议：{proto}（支持：{', '.join(ADAPTER_MAP)}）")
    return cls(cfg)


def call_llm_with_usage(cfg, messages):
    return get_llm_adapter(cfg).chat_with_usage(messages)


def call_llm(cfg, messages):
    return get_llm_adapter(cfg).chat(messages)


def list_models(cfg):
    return get_llm_adapter(cfg).list_models()


def test_connection(cfg):
    proto = (cfg.get("protocol") or "openai").strip().lower()
    if proto != "ollama" and not (cfg.get("api_key") or "").strip():
        raise ValueError("请先填写 API Key")
    t0 = time.time()
    req_timeout = max(15, min(120, int(cfg.get("timeout") or 60)))
    test_cfg = {**cfg, "http_retries": 1, "timeout": req_timeout, "temperature": 0}
    reply = call_llm(test_cfg, [{"role": "user", "content": "Reply OK"}])
    elapsed_ms = int((time.time() - t0) * 1000)
    return {"ok": True, "ms": elapsed_ms, "latency_ms": elapsed_ms, "reply": (reply or "")[:80]}
