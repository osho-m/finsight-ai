"""LLM access with the failure handling of a production client.

Works with any OpenAI-compatible endpoint: OpenAI itself, or the self-healing LLM
gateway (https://github.com/osho-m/self-healing-llm-gateway), which adds
multi-provider failover, circuit breakers and budgets in front of the models.

It can also call the gateway's Hugging Face Space directly (``FINSIGHT_LLM_SPACE``),
through the Space's ``/chat`` API. That is how the public demo gets real model answers
without a paid API key.

Every call has a timeout. A small in-process circuit breaker stops calling an
endpoint that keeps failing, so a dead LLM costs one timeout, not one per request.
Callers always get a result or an LLMUnavailable with a reason, and fall back to
deterministic output that is labelled as such in the API response.
"""

import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass, field

import requests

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
    space: str | None = None
    hf_token: str | None = None

    @property
    def enabled(self) -> bool:
        # A custom endpoint (the gateway, Ollama, vLLM) may not need a key;
        # the public OpenAI endpoint does.
        return bool(self.space or self.base_url or self.api_key)


def settings() -> LLMSettings:
    return LLMSettings(
        base_url=os.getenv("FINSIGHT_LLM_BASE_URL") or None,
        api_key=os.getenv("FINSIGHT_LLM_API_KEY") or os.getenv("OPENAI_API_KEY") or None,
        model=os.getenv("FINSIGHT_LLM_MODEL") or "gpt-4o-mini",
        timeout_s=float(os.getenv("FINSIGHT_LLM_TIMEOUT_S", "20")),
        space=os.getenv("FINSIGHT_LLM_SPACE") or None,
        hf_token=os.getenv("HF_TOKEN") or None,
    )


def space_url(space: str) -> str:
    """``owner/name`` -> the Space's own host, e.g. ``https://owner-name.hf.space``."""
    if space.startswith(("http://", "https://")):
        return space.rstrip("/")
    return "https://" + re.sub(r"[^a-z0-9-]", "-", space.lower().replace("/", "-")) + ".hf.space"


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

    if cfg.space:
        return _chat_space(cfg, messages, max_tokens)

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


GATEWAY_TIERS = {"economy", "balanced", "premium"}


def _chat_space(cfg: LLMSettings, messages: list[dict], max_tokens: int) -> LLMResult:
    """Call the gateway Space's Gradio ``/chat`` API: submit, then read the result event."""
    base = space_url(cfg.space)
    tier = cfg.model if cfg.model in GATEWAY_TIERS else "balanced"
    headers = {"Authorization": f"Bearer {cfg.hf_token}"} if cfg.hf_token else {}
    started = time.perf_counter()
    try:
        submit = requests.post(
            f"{base}/gradio_api/call/chat",
            json={"data": [messages, tier, max_tokens]},
            headers=headers,
            timeout=cfg.timeout_s,
        )
        submit.raise_for_status()
        event_id = submit.json()["event_id"]
        stream = requests.get(f"{base}/gradio_api/call/chat/{event_id}", headers=headers, timeout=cfg.timeout_s)
        stream.raise_for_status()
        result = _read_event(stream.text)
    except LLMUnavailable:
        breaker.record(False)
        raise
    except Exception as exc:  # noqa: BLE001 - any network or protocol error degrades to deterministic output
        breaker.record(False)
        log.warning("gateway Space call failed: %s", exc)
        raise LLMUnavailable(f"LLM call failed: {type(exc).__name__}") from exc

    if result.get("error"):
        breaker.record(False)
        raise LLMUnavailable(f"gateway refused the request: {result['error']}")
    if result.get("mock"):
        # Every model failed (usually the Space's free GPU quota), so the gateway answered
        # with its mock. Count it as unavailable rather than show mock text as analysis.
        breaker.record(True)
        raise LLMUnavailable("gateway models unavailable; the gateway served its mock")
    text = (result.get("content") or "").strip()
    if not text:
        breaker.record(False)
        raise LLMUnavailable("LLM returned an empty answer")

    breaker.record(True)
    return LLMResult(
        text=text,
        model=result.get("served_model") or tier,
        provider=result.get("provider") or "gateway",
        via_gateway=True,
        fallback_used=bool(result.get("fallback_used", False)),
        attempts=list(result.get("attempts") or []),
        latency_ms=round((time.perf_counter() - started) * 1000, 1),
    )


def _read_event(body: str) -> dict:
    """Return the payload of the ``complete`` event from a Gradio server-sent event stream."""
    event = None
    for line in body.splitlines():
        if line.startswith("event:"):
            event = line.partition(":")[2].strip()
        elif line.startswith("data:") and event in ("complete", "error"):
            if event == "error":
                raise LLMUnavailable("gateway Space returned an error event")
            data = json.loads(line.partition(":")[2].strip())
            return data[0] if isinstance(data, list) and data else {}
    raise LLMUnavailable("gateway Space returned no result")
