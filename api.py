from datetime import date

from fastapi import FastAPI, HTTPException
from sqlalchemy import func, select

from finsight import calibration, db, store
from finsight.agents import run_investment_committee
from finsight.quant import InsufficientDataError
from finsight.schemas import AnalysisRequest, AnalysisResponse, CompanyListResponse
from finsight.store import UnknownTickerError, list_companies

app = FastAPI(
    title="FinSight AI API",
    description="Multi-agent financial intelligence API for explainable company analysis on SEC and market data.",
    version="1.1.0",
)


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
    }


@app.get("/companies", response_model=CompanyListResponse, tags=["companies"])
def companies() -> CompanyListResponse:
    return CompanyListResponse(companies=list_companies())


@app.get("/backtest", tags=["analysis"])
def backtest_report() -> dict:
    """The latest backtest: signal hit rates, out-of-sample Brier scores and the
    calibration curve behind ``confidence_method="calibrated"``."""
    report = calibration.load()
    if report is None:
        raise HTTPException(status_code=404, detail="No backtest yet. Run: python -m finsight.backtest")
    return report


@app.post("/analyze", response_model=AnalysisResponse, tags=["analysis"])
def analyze(request: AnalysisRequest) -> AnalysisResponse:
    if request.as_of and request.as_of > date.today():
        raise HTTPException(status_code=422, detail="as_of cannot be in the future")
    try:
        return run_investment_committee(request.ticker, request.question, request.as_of)
    except UnknownTickerError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except InsufficientDataError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
