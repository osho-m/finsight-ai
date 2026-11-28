import logging
import re
import time
import uuid
from datetime import date

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import func, select

from finsight import calibration, db, metrics, security, store
from finsight.agents import run_investment_committee
from finsight.quant import InsufficientDataError
from finsight.schemas import AnalysisRequest, AnalysisResponse, CompanyListResponse
from finsight.store import UnknownTickerError, list_companies

log = logging.getLogger("finsight.api")
# Uvicorn configures only its own loggers, so without this the access lines
# below would be dropped under every launch command (Procfile, compose, Render).
if not log.handlers:
    _handler = logging.StreamHandler()
    _handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s"))
    log.addHandler(_handler)
    log.setLevel(logging.INFO)
    log.propagate = False
REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")

app = FastAPI(
    title="FinSight AI API",
    description="Multi-agent financial intelligence API for explainable company analysis on SEC and market data.",
    version="1.2.0",
)

protected = [Depends(security.require_api_key)]


@app.middleware("http")
async def observe(request: Request, call_next):
    """Request ID, access log line and Prometheus metrics for every request."""
    # A client-supplied ID is echoed only when it is short and plain, so it cannot
    # forge extra log lines or bloat headers; anything else gets a fresh ID.
    given = request.headers.get("X-Request-ID", "")
    request_id = given if REQUEST_ID.fullmatch(given) else uuid.uuid4().hex
    started = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        # Answer here rather than letting Starlette build the 500, so the failed
        # request still carries an ID that matches the logged traceback.
        log.exception("request_id=%s unhandled error", request_id)
        response = JSONResponse({"detail": "Internal server error"}, status_code=500)
    elapsed = time.perf_counter() - started
    route = request.scope.get("route")
    # Unmatched paths share one label so random URLs cannot grow the metric.
    template = route.path if route is not None else "unmatched"
    metrics.observe_request(request.method, template, response.status_code, elapsed)
    log.info(
        "request_id=%s method=%s route=%s status=%s ms=%.1f client=%s",
        request_id,
        metrics.method_label(request.method),
        template,
        response.status_code,
        elapsed * 1000,
        getattr(request.state, "client", "-"),
    )
    response.headers["X-Request-ID"] = request_id
    return response


@app.get("/", tags=["health"])
def health_check() -> dict:
    with store.engine().connect() as conn:
        companies = conn.execute(select(func.count()).select_from(db.companies)).scalar_one()
        latest_price = conn.execute(select(func.max(db.prices_daily.c.date))).scalar_one()
    return {
        "status": "ok" if companies else "no_data",
        "service": "FinSight AI",
        "companies": companies,
        "latest_price_date": latest_price,
        "auth": "api_key" if security.auth_enabled() else "disabled",
        "calibration": "loaded" if calibration.load() is not None else "missing",
    }


@app.get("/metrics", tags=["health"], include_in_schema=False)
def prometheus_metrics() -> Response:
    body, content_type = metrics.render()
    return Response(content=body, media_type=content_type)


@app.get("/companies", response_model=CompanyListResponse, tags=["companies"], dependencies=protected)
def companies() -> CompanyListResponse:
    return CompanyListResponse(companies=list_companies())


@app.get("/backtest", tags=["analysis"], dependencies=protected)
def backtest_report() -> dict:
    """The latest backtest: signal hit rates, out-of-sample Brier scores and the
    calibration curve behind ``confidence_method="calibrated"``."""
    report = calibration.load()
    if report is None:
        raise HTTPException(status_code=404, detail="No backtest yet. Run: python -m finsight.backtest")
    return report


@app.post("/analyze", response_model=AnalysisResponse, tags=["analysis"], dependencies=protected)
def analyze(request: AnalysisRequest) -> AnalysisResponse:
    if request.as_of and request.as_of > date.today():
        raise HTTPException(status_code=422, detail="as_of cannot be in the future")
    try:
        result = run_investment_committee(request.ticker, request.question, request.as_of)
    except UnknownTickerError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InsufficientDataError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    metrics.observe_analysis(result)
    return result
