"""刮削器专用 HTTP 传输层：按域名限流、直连 Keep-Alive 连接池与多源故障熔断器。"""
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
import http.client
import os
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

_DEFAULT_HOST_CONCURRENCY = 2
_POOL_IDLE_TTL = 45.0
_MAX_POOL_PER_HOST = 4
_request_counts = ContextVar('scrape_request_counts', default=None)


@contextmanager
def count_host_requests(durations=None):
    """Count network attempts, including retries, only for the owning project."""
    counts = {}
    token = _request_counts.set((counts, durations))
    try:
        yield counts
    finally:
        _request_counts.reset(token)


class SourceCircuitBreaker:
    """多源刮削健康熔断器：连续瞬时失败达阈值后短时短路，避免批量入库重复空等超时。"""

    def __init__(self, failure_threshold: int = 5, default_cooldown: float = 25.0):
        self._lock = threading.Lock()
        self._threshold = max(1, int(failure_threshold))
        self._cooldown = float(default_cooldown)
        self._failures: dict[str, int] = {}
        self._open_until: dict[str, float] = {}

    def is_open(self, source: str) -> bool:
        key = str(source or "").strip().lower()
        if not key:
            return False
        with self._lock:
            until = self._open_until.get(key, 0.0)
            if until <= 0.0:
                return False
            if time.monotonic() < until:
                return True
            self._open_until.pop(key, None)
            self._failures.pop(key, None)
            return False

    def record_success(self, source: str) -> None:
        key = str(source or "").strip().lower()
        if not key:
            return
        with self._lock:
            self._failures.pop(key, None)
            self._open_until.pop(key, None)

    def record_failure(self, source: str, *, cooldown: float | None = None) -> bool:
        key = str(source or "").strip().lower()
        if not key:
            return False
        with self._lock:
            cnt = self._failures.get(key, 0) + 1
            self._failures[key] = cnt
            if cnt >= self._threshold:
                dur = self._cooldown if cooldown is None else float(cooldown)
                self._open_until[key] = time.monotonic() + dur
                return True
            return False

    def trip(self, source: str, duration: float = 300.0) -> None:
        key = str(source or "").strip().lower()
        if not key:
            return
        with self._lock:
            self._failures[key] = self._threshold
            self._open_until[key] = time.monotonic() + float(duration)

    def reset(self, source: str | None = None) -> None:
        with self._lock:
            if source is None:
                self._failures.clear()
                self._open_until.clear()
            else:
                key = str(source).strip().lower()
                self._failures.pop(key, None)
                self._open_until.pop(key, None)


source_circuit = SourceCircuitBreaker()

_host_sem_lock = threading.Lock()
_host_sems: dict[str, threading.BoundedSemaphore] = {}

_pool_lock = threading.Lock()
_conn_pool: dict[tuple[str, str, int], list[tuple[http.client.HTTPConnection, float]]] = {}
_ssl_ctx = ssl.create_default_context()


@contextmanager
def host_concurrency_slot(url: str, limit: int = _DEFAULT_HOST_CONCURRENCY):
    """按目标域名限制并发连接数，避免批量刮削触发瞬时 TLS 握手风暴或站点限流。"""
    host = (urllib.parse.urlparse(str(url or "")).hostname or "").lower()
    if not host:
        yield
        return
    with _host_sem_lock:
        counts, durations = _request_counts.get() or (None, None)
        if counts is not None:
            counts[host] = counts.get(host, 0) + 1
        sem = _host_sems.get(host)
        if sem is None:
            sem = threading.BoundedSemaphore(max(1, int(limit)))
            _host_sems[host] = sem
    sem.acquire()
    started = time.perf_counter()
    try:
        yield
    finally:
        if durations is not None:
            durations.append(round((time.perf_counter() - started) * 1000, 2))
        sem.release()


def _pop_pooled_conn(key: tuple[str, str, int]) -> http.client.HTTPConnection | None:
    now = time.monotonic()
    with _pool_lock:
        bucket = _conn_pool.get(key)
        while bucket:
            conn, ts = bucket.pop()
            if now - ts <= _POOL_IDLE_TTL:
                return conn
            try:
                conn.close()
            except Exception:
                pass
    return None


def _push_pooled_conn(key: tuple[str, str, int], conn: http.client.HTTPConnection) -> None:
    with _pool_lock:
        bucket = _conn_pool.setdefault(key, [])
        if len(bucket) < _MAX_POOL_PER_HOST:
            bucket.append((conn, time.monotonic()))
            return
    try:
        conn.close()
    except Exception:
        pass


def pooled_direct_request(
    req: urllib.request.Request,
    *,
    timeout: float = 8.0,
    max_bytes: int | None = None,
) -> tuple[bytes, str, str] | None:
    """无系统代理时尝试通过 Keep-Alive 连接池直连请求；遇重定向、代理或单测 mock 时返回 None 回退 urllib。"""
    if getattr(urllib.request.urlopen, "__module__", "") != "urllib.request":
        return None
    if urllib.request.getproxies():
        return None
    parsed = urllib.parse.urlparse(req.full_url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    key = (parsed.scheme, parsed.hostname.lower(), port)
    path = parsed.path or "/"
    if parsed.query:
        path = f"{path}?{parsed.query}"
    headers = dict(req.header_items())
    headers.setdefault("Connection", "keep-alive")
    method = req.get_method()
    body = req.data

    for attempt in range(2):
        conn = _pop_pooled_conn(key) if attempt == 0 else None
        reused = conn is not None
        if conn is None:
            conn = (
                http.client.HTTPSConnection(parsed.hostname, port, timeout=timeout, context=_ssl_ctx)
                if parsed.scheme == "https"
                else http.client.HTTPConnection(parsed.hostname, port, timeout=timeout)
            )
        else:
            conn.timeout = timeout
            if conn.sock is not None:
                try:
                    conn.sock.settimeout(timeout)
                except OSError:
                    pass

        try:
            conn.request(method, path, body=body, headers=headers)
            resp = conn.getresponse()
        except Exception:
            try:
                conn.close()
            except Exception:
                pass
            if reused:
                # 复用连接若被对端空闲期关闭，立即新建连接重试并回填连接池
                continue
            raise
        break

    status = resp.status
    ctype = resp.getheader("Content-Type", "") or ""
    if status in (301, 302, 303, 307, 308):
        try:
            resp.read(4096)
        except Exception:
            pass
        try:
            conn.close()
        except Exception:
            pass
        return None
    if status >= 400:
        try:
            resp.read(4096)
        except Exception:
            pass
        try:
            conn.close()
        except Exception:
            pass
        raise urllib.error.HTTPError(req.full_url, status, resp.reason, resp.headers, None)

    try:
        raw = resp.read(max_bytes) if max_bytes is not None else resp.read()
    except Exception:
        try:
            conn.close()
        except Exception:
            pass
        raise
    close_hdr = (resp.getheader("Connection") or "").lower()
    truncated = max_bytes is not None and len(raw) >= max_bytes and not resp.isclosed()
    if "close" in close_hdr or getattr(resp, "will_close", False) or conn.sock is None or truncated:
        try:
            conn.close()
        except Exception:
            pass
    else:
        _push_pooled_conn(key, conn)
    return raw, ctype, req.full_url


def run_source_tasks(tasks: dict, results: list, errors: dict) -> None:
    """并发执行多源刮削任务，自动跳过已熔断数据源并更新熔断器健康状态。"""
    active = {}
    for name, fn in tasks.items():
        if source_circuit.is_open(name):
            errors[name] = "circuit_open"
        else:
            active[name] = fn
    if not active:
        return
    with ThreadPoolExecutor(max_workers=len(active)) as pool:
        futs = {pool.submit(copy_context().run, fn): name for name, fn in active.items()}
        for fut in as_completed(futs):
            name = futs[fut]
            try:
                results.extend(fut.result() or [])
                source_circuit.record_success(name)
            except Exception as e:
                source_circuit.record_failure(name)
                errors[name] = str(e) or type(e).__name__


from concurrent.futures import Future
from threading import Lock

_inflight = {}
_inflight_lock = Lock()


def urlopen_read_with_retry(req, *, timeout=8.0, retries=2, max_bytes=None):
    # The request includes region, locale, filters and the POST body. Only raw bytes are shared.
    key = (req.get_method(), req.full_url, req.data, tuple(sorted(req.header_items())), max_bytes, retries)
    with _inflight_lock:
        future = _inflight.get(key)
        if future is None:
            future = _inflight[key] = Future()
            owner = True
        else:
            owner = False
    if not owner:
        return future.result(timeout=timeout * (retries + 1) + 2)
    try:
        data = _request_with_retry(req, timeout=timeout, retries=retries, max_bytes=max_bytes)
        future.set_result(data)
        return data
    except Exception as exc:
        future.set_exception(exc)
        raise
    finally:
        with _inflight_lock:
            _inflight.pop(key, None)


def _request_with_retry(
    req: urllib.request.Request,
    *,
    timeout: float = 8.0,
    retries: int = 2,
    max_bytes: int | None = None,
) -> tuple[bytes, str, str]:
    """带按域名并发限流、直连 Keep-Alive 复用与瞬时重试的安全 HTTP 读取，返回 (bytes, content_type, final_url)。"""
    last_err = None
    for attempt in range(retries + 1):
        try:
            with host_concurrency_slot(req.full_url):
                pooled = pooled_direct_request(req, timeout=timeout, max_bytes=max_bytes)
                if pooled is not None:
                    return pooled
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    hdrs = getattr(resp, "headers", None)
                    ctype = hdrs.get("Content-Type", "") if hdrs else ""
                    final_url = resp.geturl() if hasattr(resp, "geturl") else req.full_url
                    raw = resp.read(max_bytes) if max_bytes is not None else resp.read()
                    return raw, ctype, str(final_url or "")
        except urllib.error.HTTPError as e:
            if 400 <= getattr(e, "code", 0) < 500 and e.code != 429:
                raise
            last_err = e
        except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException) as e:
            last_err = e
        if attempt < retries:
            time.sleep(0.3 * (attempt + 1))
    raise last_err or RuntimeError("HTTP 请求失败")


def detect_image_ext(data: bytes, content_type: str = "", url: str = "") -> str:
    """从图片字节头、Content-Type 与 URL 后缀识别常见封面扩展名。"""
    for sig, ext in ((b"\x89PNG\r\n\x1a\n", ".png"), (b"\xff\xd8\xff", ".jpg"), (b"GIF87a", ".gif"), (b"GIF89a", ".gif")):
        if data.startswith(sig):
            return ext
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return ".webp"
    ct = (content_type or "").lower()
    for kw, ext in (("png", ".png"), ("jpeg", ".jpg"), ("jpg", ".jpg"), ("webp", ".webp")):
        if kw in ct:
            return ext
    ext = os.path.splitext(urllib.parse.urlparse(url).path)[1].lower()
    return ".jpg" if ext == ".jpeg" else (ext if ext in (".png", ".jpg", ".webp", ".gif") else "")
