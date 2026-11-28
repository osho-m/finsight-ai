"""Read side: every agent input comes from the database, as known on ``as_of``."""

from datetime import date, datetime, time, timedelta
from functools import lru_cache

import pandas as pd
from sqlalchemy import and_, func, select
from sqlalchemy.engine import Engine

from finsight import bootstrap, db
from finsight.fundamentals import Fact, compute_metrics
from finsight.schemas import Company

NEWS_WINDOW_DAYS = 30
NEWS_LIMIT = 15


class UnknownTickerError(LookupError):
    def __init__(self, ticker: str):
        super().__init__(f"Unknown ticker: {ticker}")
        self.ticker = ticker


@lru_cache(maxsize=1)
def engine() -> Engine:
    return bootstrap.prepare(db.get_engine())


def _end_of(as_of: date) -> datetime:
    return datetime.combine(as_of, time.max)


def list_companies() -> list[Company]:
    with engine().connect() as conn:
        rows = conn.execute(select(db.companies).order_by(db.companies.c.ticker)).mappings().all()
    return [Company(ticker=r["ticker"], name=r["name"], sector=r["sector"], description=r["description"]) for r in rows]


def get_company(ticker: str) -> Company:
    ticker = ticker.upper()
    with engine().connect() as conn:
        row = conn.execute(select(db.companies).where(db.companies.c.ticker == ticker)).mappings().first()
    if row is None:
        raise UnknownTickerError(ticker)
    return Company(ticker=row["ticker"], name=row["name"], sector=row["sector"], description=row["description"])


def get_facts(ticker: str) -> list[Fact]:
    with engine().connect() as conn:
        rows = conn.execute(select(db.facts).where(db.facts.c.ticker == ticker.upper())).mappings().all()
    return [
        Fact(concept=r["concept"], start=r["start"], end=r["end"], value=r["value"], form=r["form"], filed=r["filed"])
        for r in rows
    ]


def get_fundamentals(ticker: str, as_of: date | None = None) -> dict:
    get_company(ticker)
    return compute_metrics(get_facts(ticker), as_of or date.today())


def get_news_items(ticker: str, as_of: date | None = None) -> list[dict]:
    as_of = as_of or date.today()
    start = datetime.combine(as_of - timedelta(days=NEWS_WINDOW_DAYS), time.min)
    query = (
        select(db.news)
        .where(
            and_(
                db.news.c.ticker == ticker.upper(),
                db.news.c.published_at >= start,
                db.news.c.published_at <= _end_of(as_of),
            )
        )
        .order_by(db.news.c.published_at.desc())
        .limit(NEWS_LIMIT)
    )
    with engine().connect() as conn:
        return [dict(r) for r in conn.execute(query).mappings().all()]


def get_news(ticker: str, as_of: date | None = None) -> list[str]:
    return [item["headline"] for item in get_news_items(ticker, as_of)]


def get_filings(ticker: str, as_of: date | None = None) -> list[dict]:
    """Filing chunks from filings published on or before as_of."""
    as_of = as_of or date.today()
    query = (
        select(db.filing_chunks)
        .where(and_(db.filing_chunks.c.ticker == ticker.upper(), db.filing_chunks.c.filed <= as_of))
        .order_by(db.filing_chunks.c.filed.desc(), db.filing_chunks.c.section, db.filing_chunks.c.chunk_index)
    )
    with engine().connect() as conn:
        return [dict(r) for r in conn.execute(query).mappings().all()]


def get_prices(ticker: str, as_of: date | None = None, days: int = 180) -> pd.DataFrame:
    """The last ``days`` trading days on or before as_of, oldest first."""
    as_of = as_of or date.today()
    query = (
        select(db.prices_daily.c.date, db.prices_daily.c.close, db.prices_daily.c.adj_close)
        .where(and_(db.prices_daily.c.ticker == ticker.upper(), db.prices_daily.c.date <= as_of))
        .order_by(db.prices_daily.c.date.desc())
        .limit(days)
    )
    with engine().connect() as conn:
        rows = conn.execute(query).mappings().all()
    return pd.DataFrame(rows, columns=["date", "close", "adj_close"]).iloc[::-1].reset_index(drop=True)


def latest_price_date() -> date | None:
    """Most recent trading day in the database: the default analysis date.

    Defaulting to the data's own date (not the calendar date) keeps a frozen
    snapshot honest: its news window and freshness labels do not drift."""
    with engine().connect() as conn:
        return conn.execute(select(func.max(db.prices_daily.c.date))).scalar_one()
