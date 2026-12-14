"""Low-latency, rate-limit resilient HTTP client for B2B API integrations."""

from __future__ import annotations

import hashlib
import json
import socket
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import requests
from requests.adapters import HTTPAdapter
from urllib3.connection import HTTPConnection

RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}

try:
    import orjson as _fast_json  # type: ignore

    def fast_dumps_bytes(obj: Any) -> bytes:
        """Serialize JSON payload using orjson when available."""
        return _fast_json.dumps(obj)

except ImportError:
    try:
        import ujson as _fast_json  # type: ignore

        def fast_dumps_bytes(obj: Any) -> bytes:
            """Serialize JSON payload using ujson when available."""
            return _fast_json.dumps(obj).encode("utf-8")

    except ImportError:

        def fast_dumps_bytes(obj: Any) -> bytes:
            """Serialize JSON payload using compact standard-library JSON."""
            return json.dumps(obj, separators=(",", ":")).encode("utf-8")


class TCPNoDelayHTTPAdapter(HTTPAdapter):
    """HTTPAdapter enforcing TCP_NODELAY=1 on pooled sockets to cut write latency."""

    def init_poolmanager(self, *args: Any, **kwargs: Any) -> Any:
        sock_opts = list(HTTPConnection.default_socket_options) + [
            (socket.IPPROTO_TCP, socket.TCP_NODELAY, 1),
        ]
        kwargs["socket_options"] = sock_opts
        return super().init_poolmanager(*args, **kwargs)


class ResilientAPIClient:
    """Thread-safe Keep-Alive API client with isolated write channel, 429/5xx backoff, and parallel fetches."""

    def __init__(
        self,
        base_url: str,
        api_token: str = "",
        timeout_s: float = 10.0,
        max_retries: int = 4,
        auto_idempotency: bool = True,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_token = api_token
        self.timeout_s = timeout_s
        self.max_retries = max_retries
        self.auto_idempotency = auto_idempotency
        self._tls = threading.local()
        self._cnt_lock = threading.Lock()
        self.rate_limit_hits: int = 0
        self._write_session: requests.Session = self._build_session()

    def _build_session(self) -> requests.Session:
        sess = requests.Session()
        adapter = TCPNoDelayHTTPAdapter(pool_connections=8, pool_maxsize=8)
        sess.mount("https://", adapter)
        sess.mount("http://", adapter)
        headers = {
            "Content-Type": "application/json",
            "Accept-Encoding": "gzip, deflate",
            "Connection": "keep-alive",
        }
        if self.api_token:
            headers["Authorization"] = f"Bearer {self.api_token}"
        sess.headers.update(headers)
        return sess

    def _read_session(self) -> requests.Session:
        sess = getattr(self._tls, "session", None)
        if sess is None:
            sess = self._build_session()
            self._tls.session = sess
        return sess

    def consume_rate_limit_hits(self) -> int:
        """Return and reset accumulated HTTP 429 hit count."""
        with self._cnt_lock:
            count = self.rate_limit_hits
            self.rate_limit_hits = 0
            return count

    def _resolve_url(self, path_or_url: str) -> str:
        if path_or_url.startswith(("http://", "https://")):
            return path_or_url
        if not path_or_url.startswith("/"):
            path_or_url = "/" + path_or_url
        return self.base_url + path_or_url

    def request(
        self,
        method: str,
        path_or_url: str,
        payload: dict[str, Any] | None = None,
        raw: bool = False,
        idempotency_key: str | None = None,
    ) -> Any:
        """Execute an HTTP request with Retry-After handling on 429, exponential backoff on 5xx, and Idempotency-Key on writes."""
        method_up = method.upper()
        url = self._resolve_url(path_or_url)
        data_bytes = fast_dumps_bytes(payload) if payload is not None else None
        is_write = method_up in {"POST", "PUT", "PATCH", "DELETE"}
        extra_headers: dict[str, str] = {}
        if is_write:
            if idempotency_key is not None:
                extra_headers["Idempotency-Key"] = idempotency_key
            elif self.auto_idempotency:
                digest = hashlib.sha256(
                    method_up.encode("utf-8") + b":" + url.encode("utf-8") + b":" + (data_bytes or b"")
                ).hexdigest()
                extra_headers["Idempotency-Key"] = f"idem-{digest[:24]}"
        last_exc: Exception | None = None

        for attempt in range(self.max_retries + 1):
            sess = self._write_session if is_write else self._read_session()
            try:
                req_kwargs: dict[str, Any] = {
                    "method": method_up,
                    "url": url,
                    "data": data_bytes,
                    "timeout": self.timeout_s,
                }
                if extra_headers:
                    req_kwargs["headers"] = extra_headers
                resp = sess.request(**req_kwargs)
                if resp.status_code == 429:
                    with self._cnt_lock:
                        self.rate_limit_hits += 1
                    retry_after = resp.headers.get("Retry-After")
                    try:
                        wait_s = max(0.25, float(retry_after)) if retry_after else (0.30 * (attempt + 1))
                    except ValueError:
                        wait_s = 0.30 * (attempt + 1)
                    if attempt < self.max_retries:
                        time.sleep(wait_s)
                        continue
                if resp.status_code in RETRYABLE_STATUS_CODES and attempt < self.max_retries:
                    time.sleep(0.20 * (2**attempt))
                    continue
                resp.raise_for_status()
                return resp.text if raw else resp.json()
            except (requests.RequestException, ValueError) as exc:
                last_exc = exc
                if attempt < self.max_retries:
                    time.sleep(0.20 * (2**attempt))
                    continue
                raise
        if last_exc:
            raise last_exc
        raise RuntimeError("HTTP request failed after retries")

    def get_json(self, path_or_url: str) -> Any:
        return self.request("GET", path_or_url, raw=False)

    def get_text(self, path_or_url: str) -> str:
        return str(self.request("GET", path_or_url, raw=True))

    def post_json(
        self,
        path_or_url: str,
        payload: dict[str, Any],
        idempotency_key: str | None = None,
    ) -> Any:
        return self.request("POST", path_or_url, payload=payload, raw=False, idempotency_key=idempotency_key)

    def fetch_many(self, paths_or_urls: list[str], max_workers: int = 6, raw: bool = False) -> dict[str, Any]:
        """Download multiple endpoints concurrently using thread-local Keep-Alive sessions."""
        if not paths_or_urls:
            return {}
        workers = max(1, min(max_workers, len(paths_or_urls)))
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="api_fetch") as pool:
            futures = {target: pool.submit(self.request, "GET", target, None, raw) for target in paths_or_urls}
            return {target: fut.result() for target, fut in futures.items()}
