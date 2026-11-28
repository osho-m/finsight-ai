"""Shared HTTP client: timeouts, polite throttling and retries with backoff."""

import logging
import random
import threading
import time

import requests

log = logging.getLogger(__name__)

RETRY_STATUS = {429, 500, 502, 503, 504}


class HttpClient:
    def __init__(
        self,
        user_agent: str,
        min_interval: float = 0.15,
        timeout: float = 30.0,
        retries: int = 4,
        session: requests.Session | None = None,
    ):
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": user_agent, "Accept-Encoding": "gzip, deflate"})
        self.min_interval = min_interval
        self.timeout = timeout
        self.retries = retries
        self._lock = threading.Lock()
        self._last = 0.0

    def _throttle(self) -> None:
        with self._lock:
            wait = self.min_interval - (time.monotonic() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()

    def get(self, url: str, **kwargs) -> requests.Response:
        for attempt in range(self.retries + 1):
            self._throttle()
            try:
                response = self.session.get(url, timeout=self.timeout, **kwargs)
            except (requests.ConnectionError, requests.Timeout) as exc:
                if attempt == self.retries:
                    raise
                log.warning("GET %s failed (%s); retrying", url, exc)
            else:
                if response.status_code not in RETRY_STATUS or attempt == self.retries:
                    response.raise_for_status()
                    return response
                log.warning("GET %s returned %s; retrying", url, response.status_code)
            time.sleep(min(2**attempt, 30) + random.uniform(0, 0.5))
        raise RuntimeError("unreachable")  # pragma: no cover

    def get_json(self, url: str, **kwargs):
        return self.get(url, **kwargs).json()
