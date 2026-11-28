"""API key auth and per-key rate limiting for the FastAPI service.

Keys come from ``FINSIGHT_API_KEYS`` (comma-separated). When it is unset the API
runs open, which keeps the public demo and local development simple; the health
endpoint reports which mode is active. Clients send the key as ``X-API-Key``.
"""

import hashlib
import hmac
import os
import threading
import time

from fastapi import HTTPException, Request, Security
from fastapi.security import APIKeyHeader

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


def configured_keys() -> list[str]:
    return [key.strip() for key in os.getenv("FINSIGHT_API_KEYS", "").split(",") if key.strip()]


def auth_enabled() -> bool:
    return bool(configured_keys())


def rate_limit_per_minute() -> int:
    return int(os.getenv("FINSIGHT_RATE_LIMIT_PER_MIN", "60"))


def key_id(key: str) -> str:
    """A short, non-reversible label for a key, safe to put in logs and metrics."""
    return hashlib.sha256(key.encode()).hexdigest()[:8]


class RateLimiter:
    """Token bucket per client: ``limit`` requests per minute, refilled continuously."""

    MAX_CLIENTS = 10_000

    def __init__(self) -> None:
        self._buckets: dict[str, tuple[float, float]] = {}
        self._lock = threading.Lock()

    def allow(self, client: str, limit: int, now: float | None = None) -> tuple[bool, float]:
        """Returns (allowed, seconds until the next token)."""
        if limit <= 0:
            return True, 0.0
        now = time.monotonic() if now is None else now
        rate = limit / 60.0
        with self._lock:
            if len(self._buckets) >= self.MAX_CLIENTS and client not in self._buckets:
                self._prune(now)
            tokens, last = self._buckets.get(client, (float(limit), now))
            tokens = min(float(limit), tokens + (now - last) * rate)
            if tokens >= 1:
                self._buckets[client] = (tokens - 1, now)
                return True, 0.0
            self._buckets[client] = (tokens, now)
            return False, (1 - tokens) / rate

    def _prune(self, now: float) -> None:
        """Forget clients idle for a full minute: their buckets have refilled, so
        dropping them changes nothing, and memory stays bounded under many IPs."""
        idle = [client for client, (_, last) in self._buckets.items() if now - last >= 60]
        for client in idle:
            del self._buckets[client]

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


limiter = RateLimiter()


def require_api_key(request: Request, api_key: str | None = Security(api_key_header)) -> str:
    """FastAPI dependency: checks the key (when auth is on) and the rate limit.
    Returns the client label used for rate limiting and metrics."""
    keys = configured_keys()
    if keys:
        if not api_key or not any(hmac.compare_digest(api_key.encode(), key.encode()) for key in keys):
            raise HTTPException(
                status_code=401, detail="Missing or invalid API key", headers={"WWW-Authenticate": "ApiKey"}
            )
        client = f"key:{key_id(api_key)}"
    else:
        client = f"ip:{request.client.host if request.client else 'unknown'}"
    allowed, retry_after = limiter.allow(client, rate_limit_per_minute())
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail="Rate limit exceeded",
            headers={"Retry-After": str(max(1, int(retry_after + 0.999)))},
        )
    request.state.client = client
    return client
