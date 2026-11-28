import logging

import pytest
from fastapi.testclient import TestClient

import api
from api import app
from finsight import metrics, security

client = TestClient(app)
BODY = {"ticker": "TEST", "question": "What are the risks?", "as_of": "2025-06-30"}


@pytest.fixture(autouse=True)
def fresh_limiter(monkeypatch):
    monkeypatch.delenv("FINSIGHT_API_KEYS", raising=False)
    monkeypatch.delenv("FINSIGHT_RATE_LIMIT_PER_MIN", raising=False)
    security.limiter.reset()
    yield
    security.limiter.reset()


def test_open_mode_without_keys():
    assert client.post("/analyze", json=BODY).status_code == 200
    assert client.get("/").json()["auth"] == "disabled"


def test_keys_required_when_configured(monkeypatch):
    monkeypatch.setenv("FINSIGHT_API_KEYS", "alpha-key, beta-key")
    assert client.get("/").json()["auth"] == "api_key"
    missing = client.post("/analyze", json=BODY)
    assert missing.status_code == 401
    assert missing.headers["WWW-Authenticate"] == "ApiKey"
    assert client.post("/analyze", json=BODY, headers={"X-API-Key": "wrong"}).status_code == 401
    assert client.post("/analyze", json=BODY, headers={"X-API-Key": "beta-key"}).status_code == 200
    assert client.get("/companies", headers={"X-API-Key": "alpha-key"}).status_code == 200
    # Health and metrics stay open for load balancers and scrapers.
    assert client.get("/").status_code == 200
    assert client.get("/metrics").status_code == 200


def test_rate_limit_returns_429_with_retry_after(monkeypatch):
    monkeypatch.setenv("FINSIGHT_RATE_LIMIT_PER_MIN", "2")
    assert client.get("/companies").status_code == 200
    assert client.get("/companies").status_code == 200
    limited = client.get("/companies")
    assert limited.status_code == 429
    assert int(limited.headers["Retry-After"]) >= 1


def test_rate_limit_is_per_key(monkeypatch):
    monkeypatch.setenv("FINSIGHT_API_KEYS", "alpha-key,beta-key")
    monkeypatch.setenv("FINSIGHT_RATE_LIMIT_PER_MIN", "1")
    assert client.get("/companies", headers={"X-API-Key": "alpha-key"}).status_code == 200
    assert client.get("/companies", headers={"X-API-Key": "alpha-key"}).status_code == 429
    assert client.get("/companies", headers={"X-API-Key": "beta-key"}).status_code == 200


def test_token_bucket_refills():
    limiter = security.RateLimiter()
    assert limiter.allow("c", 60, now=0.0)[0]
    for _ in range(59):
        limiter.allow("c", 60, now=0.0)
    allowed, wait = limiter.allow("c", 60, now=0.0)
    assert not allowed and wait == pytest.approx(1.0)
    assert limiter.allow("c", 60, now=1.0)[0]


def test_metrics_count_requests_and_analyses():
    client.post("/analyze", json=BODY)
    text = client.get("/metrics").text
    assert 'finsight_http_requests_total{method="POST",route="/analyze",status="200"}' in text
    assert "finsight_analyses_total{" in text
    assert 'confidence_method="heuristic"' in text
    assert "finsight_http_request_duration_seconds_bucket" in text


def test_request_id_is_echoed_or_generated():
    given = client.get("/", headers={"X-Request-ID": "abc-123"})
    assert given.headers["X-Request-ID"] == "abc-123"
    assert len(client.get("/").headers["X-Request-ID"]) == 32


def test_key_id_does_not_leak_the_key():
    label = security.key_id("super-secret")
    assert "secret" not in label and len(label) == 8


@pytest.mark.parametrize("given", ["a" * 65, "has space", "id;status=200"])
def test_unsafe_request_id_is_replaced(given):
    returned = client.get("/", headers={"X-Request-ID": given}).headers["X-Request-ID"]
    assert returned != given and len(returned) == 32


def test_limiter_prunes_idle_clients(monkeypatch):
    limiter = security.RateLimiter()
    monkeypatch.setattr(security.RateLimiter, "MAX_CLIENTS", 3)
    for name in ("a", "b", "c"):
        limiter.allow(name, 60, now=0.0)
    limiter.allow("d", 60, now=61.0)
    assert set(limiter._buckets) == {"d"}


def test_non_ascii_key_is_rejected_not_crashing(monkeypatch):
    monkeypatch.setenv("FINSIGHT_API_KEYS", "alpha-key")
    response = client.get("/companies", headers={"X-API-Key": "clé".encode()})
    assert response.status_code == 401


def test_unknown_methods_share_one_metric_label():
    assert metrics.method_label("GET") == "GET"
    assert metrics.method_label("PROBE1") == metrics.method_label("PROBE2") == "OTHER"


def test_unhandled_error_still_returns_request_id(monkeypatch):
    def boom():
        raise RuntimeError("database down")

    monkeypatch.setattr(api, "list_companies", boom)
    response = client.get("/companies", headers={"X-Request-ID": "trace-1"})
    assert response.status_code == 500
    assert response.headers["X-Request-ID"] == "trace-1"
    assert response.json() == {"detail": "Internal server error"}


def test_access_log_is_emitted_without_logging_setup():
    assert api.log.handlers and api.log.level == logging.INFO
