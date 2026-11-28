"""Startup: fill an empty database and fetch market data that is missing or stale.

The committed snapshot only holds public-domain SEC data. Prices and news come
from Yahoo Finance (or Finnhub), whose terms do not allow redistribution, so the
app fetches them once per process at startup instead of shipping them.
"""

import logging
import os
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.engine import Engine

from finsight import db, snapshot
from finsight.ingest import pipeline

log = logging.getLogger(__name__)

# Weekends and market holidays can leave the newest close a few days old.
MAX_PRICE_AGE_DAYS = 4


def fetch_enabled() -> bool:
    return os.getenv("FINSIGHT_FETCH_MARKET_DATA", "1").strip().lower() not in {"0", "false", "no", "off"}


def stale_tickers(engine: Engine, today: date | None = None) -> list[str]:
    """Companies whose newest stored price is missing or older than MAX_PRICE_AGE_DAYS."""
    cutoff = (today or date.today()) - timedelta(days=MAX_PRICE_AGE_DAYS)
    latest = (
        select(db.prices_daily.c.ticker, func.max(db.prices_daily.c.date).label("latest"))
        .group_by(db.prices_daily.c.ticker)
        .subquery()
    )
    query = (
        select(db.companies.c.ticker, latest.c.latest)
        .select_from(db.companies.outerjoin(latest, db.companies.c.ticker == latest.c.ticker))
        .order_by(db.companies.c.ticker)
    )
    with engine.connect() as conn:
        rows = conn.execute(query).all()
    return [ticker for ticker, newest in rows if newest is None or newest < cutoff]


def ensure_market_data(engine: Engine) -> list[str]:
    """Fetch prices and news for stale tickers. Returns the errors, never raises:
    a failed fetch leaves older data in place, and the API reports what is missing."""
    if not fetch_enabled():
        return []
    tickers = stale_tickers(engine)
    if not tickers:
        return []
    log.info("Fetching prices and news for %s", ", ".join(tickers))
    try:
        report = pipeline.run(engine, tickers, ("prices", "news"))
    except Exception as exc:  # noqa: BLE001 - startup must not crash on a network failure
        log.exception("Market data fetch failed")
        return [str(exc)]
    for error in report.errors:
        log.warning("Market data: %s", error)
    return report.errors


def prepare(engine: Engine) -> Engine:
    snapshot.ensure_loaded(engine)
    ensure_market_data(engine)
    return engine
