"""运行时翻译保护与增强模块（借鉴 XUnity.AutoTranslator 队列保护与缓存标准化设计）。

提供：
1. 按项目隔离的连续失败熔断器（Circuit Breaker）与自动冷却恢复
2. 并发上限信号量与过载丢弃保护
3. 空白标准化缓存查找（保留前后空白）与可选数字模板化（You have {{N}} items.）
4. 运行时命中率、去重率、P95 延迟与熔断统计
"""
from collections import deque
import re
import threading
import time


RE_WS_INNER = re.compile(r"[ \t]+")
RE_NUMBER = re.compile(r"(?<![A-Za-z0-9_])(\d+(?:\.\d+)?)(?![A-Za-z0-9_])")
RE_HAS_TEXT = re.compile(r"[A-Za-z\u3040-\u30ff\uac00-\ud7a3]")


def normalize_ws_key(text: str) -> str:
    """将首尾空白去除、内部连续空格/制表符压缩为单空格，用于宽松缓存匹配。"""
    if not isinstance(text, str):
        return ""
    return RE_WS_INNER.sub(" ", text.strip())


def _split_outer_ws(text: str):
    lead_len = len(text) - len(text.lstrip(" \t\r\n"))
    trail_len = len(text) - len(text.rstrip(" \t\r\n"))
    lead = text[:lead_len] if lead_len else ""
    trail = text[len(text) - trail_len:] if trail_len else ""
    core = text[lead_len: len(text) - trail_len if trail_len else len(text)]
    return lead, core, trail


def lookup_with_ws_normalization(cache: dict, src: str):
    """按精确 -> 去除首尾空白 -> 内部空白压缩顺序查找译文，命中时恢复原始首尾空白。

    Returns:
        tuple[str | None, str]: (译文或 None, 命中类型 'exact' | 'ws' | 'miss')
    """
    if not isinstance(src, str) or not src:
        return None, "miss"
    exact = cache.get(src)
    if exact is not None:
        return exact, "exact"

    lead, core, trail = _split_outer_ws(src)
    if core and core != src and core in cache:
        return f"{lead}{cache[core]}{trail}", "ws"

    norm = normalize_ws_key(src)
    if not norm:
        return None, "miss"
    if norm in cache:
        return f"{lead}{cache[norm]}{trail}", "ws"

    # 若缓存规模适中，扫描规范化匹配（避免在超大词库上全表 O(N) 扫描）
    if len(cache) <= 20000:
        for k, v in cache.items():
            if len(k) <= len(src) + 16 and normalize_ws_key(k) == norm:
                return f"{lead}{v}{trail}", "ws"
    return None, "miss"


def extract_numeric_template(src: str):
    """将短 UI/状态文本中的独立数字提取为 {{N0}}/{{N1}} 模板。

    仅对长度 <= 120、单行、含文字且包含 1~3 个独立数字的文本生效，避免误伤剧情长句。
    Returns:
        tuple[str, list[str]] | None
    """
    if not isinstance(src, str) or not src or len(src) > 120 or "\n" in src:
        return None
    if not RE_HAS_TEXT.search(src):
        return None
    nums = RE_NUMBER.findall(src)
    if not nums or len(nums) > 3:
        return None
    idx = 0

    def _repl(m):
        nonlocal idx
        token = "{{N}}" if len(nums) == 1 else f"{{{{N{idx}}}}}"
        idx += 1
        return token

    tpl = RE_NUMBER.sub(_repl, src)
    if tpl == src:
        return None
    return tpl, nums


def apply_numeric_template(tpl_dst: str, nums: list[str]) -> str | None:
    """将提取的数字按序回填到模板译文中。"""
    if not isinstance(tpl_dst, str) or not nums:
        return None
    out = tpl_dst
    if len(nums) == 1:
        if "{{N}}" in out:
            return out.replace("{{N}}", nums[0])
        if "{{N0}}" in out:
            return out.replace("{{N0}}", nums[0])
        return None
    for i, num in enumerate(nums):
        tok = f"{{{{N{i}}}}}"
        if tok not in out:
            return None
        out = out.replace(tok, num)
    return out


def lookup_numeric_template(cache: dict, src: str):
    """尝试用数字模板在缓存中命中译文并还原数字。"""
    lead, core, trail = _split_outer_ws(src)
    extracted = extract_numeric_template(core)
    if not extracted:
        return None
    tpl, nums = extracted
    hit = cache.get(tpl)
    if not hit and len(nums) == 1:
        alt_tpl = tpl.replace("{{N}}", "{{N0}}")
        hit = cache.get(alt_tpl)
    if not hit:
        return None
    restored = apply_numeric_template(hit, nums)
    if not restored:
        return None
    return f"{lead}{restored}{trail}"


def build_numeric_template_pair(src: str, dst: str):
    """当原文与译文包含完全一致的数字序列时，构造可复用的模板缓存键值对。"""
    _, core_s, _ = _split_outer_ws(src)
    extracted = extract_numeric_template(core_s)
    if not extracted:
        return None
    tpl_s, nums = extracted
    dst_nums = RE_NUMBER.findall(dst or "")
    if dst_nums != nums:
        return None
    idx = 0

    def _repl(m):
        nonlocal idx
        token = "{{N}}" if len(nums) == 1 else f"{{{{N{idx}}}}}"
        idx += 1
        return token

    tpl_d = RE_NUMBER.sub(_repl, dst.strip())
    if tpl_d == dst.strip():
        return None
    return tpl_s, tpl_d


class RuntimeCircuitBreaker:
    """按项目隔离的运行时连续失败熔断器。"""

    def __init__(self, fail_threshold: int = 5, cooldown_sec: float = 30.0):
        self.fail_threshold = max(1, int(fail_threshold))
        self.cooldown_sec = float(cooldown_sec)
        self._lock = threading.Lock()
        self._state = {}  # project_id -> {"fails": int, "open_until": float}

    def allow(self, project_id: str) -> bool:
        now = time.monotonic()
        with self._lock:
            st = self._state.get(project_id)
            if not st:
                return True
            open_until = st.get("open_until", 0.0)
            if open_until > now:
                return False
            # 冷却期已过，允许半开探测
            return True

    def record_success(self, project_id: str):
        with self._lock:
            self._state[project_id] = {"fails": 0, "open_until": 0.0}

    def record_failure(self, project_id: str):
        now = time.monotonic()
        with self._lock:
            st = self._state.setdefault(project_id, {"fails": 0, "open_until": 0.0})
            st["fails"] += 1
            if st["fails"] >= self.fail_threshold:
                st["open_until"] = now + self.cooldown_sec

    def is_open(self, project_id: str) -> bool:
        return not self.allow(project_id)

    def reset(self, project_id: str = None):
        with self._lock:
            if project_id is None:
                self._state.clear()
            else:
                self._state.pop(project_id, None)


class RuntimeConcurrencyGuard:
    """运行时并发上限保护（全局 + 单项目隔离）。"""

    def __init__(self, max_global: int = 8, max_per_project: int = 4):
        self.max_global = max(1, int(max_global))
        self.max_per_project = max(1, int(max_per_project))
        self._lock = threading.Lock()
        self._global_inflight = 0
        self._proj_inflight = {}

    def try_acquire(self, project_id: str) -> bool:
        with self._lock:
            cur_p = self._proj_inflight.get(project_id, 0)
            if self._global_inflight >= self.max_global or cur_p >= self.max_per_project:
                return False
            self._global_inflight += 1
            self._proj_inflight[project_id] = cur_p + 1
            return True

    def release(self, project_id: str):
        with self._lock:
            self._global_inflight = max(0, self._global_inflight - 1)
            cur_p = self._proj_inflight.get(project_id, 0)
            if cur_p <= 1:
                self._proj_inflight.pop(project_id, None)
            else:
                self._proj_inflight[project_id] = cur_p - 1

    def inflight_count(self, project_id: str = None) -> int:
        with self._lock:
            if project_id is None:
                return self._global_inflight
            return self._proj_inflight.get(project_id, 0)


class RuntimeMetrics:
    """运行时翻译指标统计（命中率、去重、丢弃、熔断与 P95 延迟）。"""

    def __init__(self, max_samples: int = 200):
        self._lock = threading.Lock()
        self._max_samples = max_samples
        self._counters = {}
        self._latencies = deque(maxlen=max_samples)

    def inc(self, key: str, delta: int = 1):
        with self._lock:
            self._counters[key] = self._counters.get(key, 0) + int(delta)

    def observe_latency_ms(self, ms: float):
        with self._lock:
            self._latencies.append(float(ms))

    def snapshot(self) -> dict:
        with self._lock:
            c = dict(self._counters)
            lats = sorted(self._latencies)
        total_lookups = c.get("cache_hits", 0) + c.get("ws_hits", 0) + c.get("template_hits", 0) + c.get("cache_misses", 0)
        hit_total = c.get("cache_hits", 0) + c.get("ws_hits", 0) + c.get("template_hits", 0)
        hit_rate = round(hit_total / total_lookups, 4) if total_lookups else 0.0
        p50 = round(lats[len(lats) // 2], 1) if lats else 0.0
        p95 = round(lats[min(len(lats) - 1, int(len(lats) * 0.95))], 1) if lats else 0.0
        return {
            "requests": c.get("requests", 0),
            "cache_hits": c.get("cache_hits", 0),
            "ws_hits": c.get("ws_hits", 0),
            "template_hits": c.get("template_hits", 0),
            "cache_misses": c.get("cache_misses", 0),
            "hit_rate": hit_rate,
            "deduped": c.get("deduped", 0),
            "llm_calls": c.get("llm_calls", 0),
            "failures": c.get("failures", 0),
            "dropped": c.get("dropped", 0),
            "circuit_open_blocked": c.get("circuit_open_blocked", 0),
            "inflight": RUNTIME_CONCURRENCY.inflight_count(),
            "latency_p50_ms": p50,
            "latency_p95_ms": p95,
        }

    def reset(self):
        with self._lock:
            self._counters.clear()
            self._latencies.clear()


# 模块级默认实例（可在测试中 reset 或替换参数）
RUNTIME_CIRCUIT = RuntimeCircuitBreaker(fail_threshold=5, cooldown_sec=30.0)
RUNTIME_CONCURRENCY = RuntimeConcurrencyGuard(max_global=8, max_per_project=4)
RUNTIME_METRICS = RuntimeMetrics(max_samples=200)
