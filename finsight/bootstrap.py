"""Startup: fill an empty database and fetch market data that is missing or stale.

The committed snapshot only holds public-domain SEC data. Prices and news come
from Yahoo Finance (or Finnhub), whose terms do not allow redistribution, so the
app fetches them once per process at startup instead of shipping them.
"""

import logging
import os
from datetime import date, datetime, time, timedelta

from sqlalchemy import func, select
from sqlalchemy.engine import Engine

from finsight import db, snapshot
from finsight.ingest import pipeline

log = logging.getLogger(__name__)

# Weekends and market holidays can leave the newest close a few days old.
MAX_PRICE_AGE_DAYS = 4
# News is refetched when the newest stored story is older than this.
MAX_NEWS_AGE_DAYS = 2


def fetch_enabled() -> bool:
    return os.getenv("FINSIGHT_FETCH_MARKET_DATA", "1").strip().lower() not in {"0", "false", "no", "off"}


def stale_tickers(engine: Engine, today: date | None = None) -> list[str]:
    """Companies whose newest stored price is missing or older than MAX_PRICE_AGE_DAYS."""
    cutoff = (today or date.today()) - timedelta(days=MAX_PRICE_AGE_DAYS)
    return _stale(engine, db.prices_daily.c.ticker, func.max(db.prices_daily.c.date), cutoff)


def stale_news_tickers(engine: Engine, today: date | None = None) -> list[str]:
    """Companies whose newest stored story is missing or older than MAX_NEWS_AGE_DAYS.

    Tracked apart from prices, so a news fetch that failed while prices succeeded
    is retried on the next start."""
    cutoff = datetime.combine((today or date.today()) - timedelta(days=MAX_NEWS_AGE_DAYS), time.min)
    return _stale(engine, db.news.c.ticker, func.max(db.news.c.published_at), cutoff)


def _stale(engine: Engine, ticker_column, newest_expr, cutoff) -> list[str]:
    latest = select(ticker_column.label("ticker"), newest_expr.label("latest")).group_by(ticker_column).subquery()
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
    errors: list[str] = []
    for sources, tickers in (
        (("prices",), stale_tickers(engine)),
        (("news",), stale_news_tickers(engine)),
    ):
        if not tickers:
            continue
        log.info("Fetching %s for %s", sources[0], ", ".join(tickers))
        try:
            report = pipeline.run(engine, tickers, sources)
        except Exception as exc:  # noqa: BLE001 - startup must not crash on a network failure
            log.exception("Market data fetch failed")
            errors.append(str(exc))
            continue
        for error in report.errors:
            log.warning("Market data: %s", error)
        errors.extend(report.errors)
    return errors


def prepare(engine: Engine) -> Engine:
    snapshot.ensure_loaded(engine)
    ensure_market_data(engine)
    return engine
