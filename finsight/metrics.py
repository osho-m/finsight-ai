"""Prometheus metrics for the API, served at ``GET /metrics``.

Request counts and latency are labelled by route template (``/analyze``), not the
raw path, so label cardinality stays bounded.
"""

from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest

REQUESTS = Counter("finsight_http_requests_total", "HTTP requests", ["method", "route", "status"])
LATENCY = Histogram(
    "finsight_http_request_duration_seconds",
    "HTTP request latency",
    ["method", "route"],
    buckets=(0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30),
)
ANALYSES = Counter("finsight_analyses_total", "Completed analyses", ["signal", "confidence_method", "degraded"])
GENERATIONS = Counter("finsight_generation_total", "How each text output was produced", ["output", "mode"])
CONFIDENCE = Histogram(
    "finsight_confidence_percent", "Confidence returned by /analyze", buckets=(40, 50, 55, 60, 65, 70, 80, 90, 100)
)


def observe_request(method: str, route: str, status: int, seconds: float) -> None:
    REQUESTS.labels(method, route, str(status)).inc()
    LATENCY.labels(method, route).observe(seconds)


def observe_analysis(result) -> None:
    ANALYSES.labels(result.signal, result.confidence_method, str(result.degraded).lower()).inc()
    CONFIDENCE.observe(result.confidence)
    for output, generation in result.generation.items():
        GENERATIONS.labels(output, generation.mode).inc()


def render() -> tuple[bytes, str]:
    return generate_latest(), CONTENT_TYPE_LATEST
