"""LLM access with the failure handling of a production client.

Works with any OpenAI-compatible endpoint: OpenAI itself, or the self-healing LLM
gateway (https://github.com/osho-m/self-healing-llm-gateway), which adds
multi-provider failover, circuit breakers and budgets in front of the models.

Every call has a timeout. A small in-process circuit breaker stops calling an
endpoint that keeps failing, so a dead LLM costs one timeout, not one per request.
Callers always get a result or an LLMUnavailable with a reason, and fall back to
deterministic output that is labelled as such in the API response.
"""

import logging
import os
import threading
import time
from dataclasses import dataclass, field

log = logging.getLogger(__name__)

FAILURE_THRESHOLD = 3
COOLDOWN_S = 60.0


class LLMUnavailable(RuntimeError):
    """The LLM could not answer. ``reason`` is safe to show to API clients."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@dataclass
class LLMResult:
    text: str
    model: str
    provider: str
    via_gateway: bool
    fallback_used: bool = False
    attempts: list[str] = field(default_factory=list)
    latency_ms: float = 0.0


@dataclass(frozen=True)
class LLMSettings:
    base_url: str | None
    api_key: str | None
    model: str
    timeout_s: float

    @property
    def enabled(self) -> bool:
        # A custom endpoint (the gateway, Ollama, vLLM) may not need a key;
        # the public OpenAI endpoint does.
        return bool(self.base_url or self.api_key)


def settings() -> LLMSettings:
    return LLMSettings(
        base_url=os.getenv("FINSIGHT_LLM_BASE_URL") or None,
        api_key=os.getenv("FINSIGHT_LLM_API_KEY") or os.getenv("OPENAI_API_KEY") or None,
        model=os.getenv("FINSIGHT_LLM_MODEL") or "gpt-4o-mini",
        timeout_s=float(os.getenv("FINSIGHT_LLM_TIMEOUT_S", "20")),
    )


class CircuitBreaker:
    def __init__(self, threshold: int = FAILURE_THRESHOLD, cooldown_s: float = COOLDOWN_S, clock=time.monotonic):
        self.threshold = threshold
        self.cooldown_s = cooldown_s
        self.clock = clock
        self.failures = 0
        self.opened_at: float | None = None
        self._lock = threading.Lock()

    def allow(self) -> bool:
        with self._lock:
            if self.opened_at is None:
                return True
            # Half-open: after the cooldown, let one call through to probe.
            return self.clock() - self.opened_at >= self.cooldown_s

    def record(self, ok: bool) -> None:
        with self._lock:
            if ok:
                self.failures = 0
                self.opened_at = None
                return
            self.failures += 1
            if self.failures >= self.threshold:
                self.opened_at = self.clock()

    @property
    def state(self) -> str:
        if self.opened_at is None:
            return "closed"
        return "half_open" if self.allow() else "open"


breaker = CircuitBreaker()


def chat(messages: list[dict], *, max_tokens: int = 400, temperature: float = 0.2) -> LLMResult:
    cfg = settings()
    if not cfg.enabled:
        raise LLMUnavailable("no LLM configured")
    if not breaker.allow():
        raise LLMUnavailable("LLM circuit open after repeated failures")

    started = time.perf_counter()
    try:
        from openai import OpenAI

        client = OpenAI(
            base_url=cfg.base_url,
            api_key=cfg.api_key or "not-needed",
            timeout=cfg.timeout_s,
            max_retries=1,
        )
        response = client.chat.completions.create(
            model=cfg.model, messages=messages, max_tokens=max_tokens, temperature=temperature
        )
        text = (response.choices[0].message.content or "").strip()
        if not text:
            raise LLMUnavailable("LLM returned an empty answer")
    except LLMUnavailable:
        breaker.record(False)
        raise
    except Exception as exc:  # noqa: BLE001 - any client or network error degrades to deterministic output
        breaker.record(False)
        log.warning("LLM call failed: %s", exc)
        raise LLMUnavailable(f"LLM call failed: {type(exc).__name__}") from exc

    breaker.record(True)
    gateway = (response.model_extra or {}).get("x_gateway") or {}
    return LLMResult(
        text=text,
        model=gateway.get("served_model") or response.model or cfg.model,
        provider=gateway.get("provider") or ("openai" if not cfg.base_url else "custom"),
        via_gateway=bool(gateway),
        fallback_used=bool(gateway.get("fallback_used", False)),
        attempts=list(gateway.get("attempts") or []),
        latency_ms=round((time.perf_counter() - started) * 1000, 1),
    )
