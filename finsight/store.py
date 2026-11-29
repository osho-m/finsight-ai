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


def get_news_after(ticker: str, as_of: date, limit: int = 3) -> tuple[int, list[dict]]:
    """Stories published after the analysis date: how many, and the earliest few.

    Point-in-time reads exclude them; the UI shows them as sealed so the cut-off is visible."""
    after = and_(db.news.c.ticker == ticker.upper(), db.news.c.published_at > _end_of(as_of))
    with engine().connect() as conn:
        count = conn.execute(select(func.count()).select_from(db.news).where(after)).scalar_one()
        rows = (
            conn.execute(select(db.news).where(after).order_by(db.news.c.published_at.asc()).limit(limit))
            .mappings()
            .all()
        )
    return count, [dict(r) for r in rows]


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
    """The last ``days`` trading days on or before as_of, oldest first, point-in-time.

    ``close`` is the price as quoted on that day, seen from as_of: splits after
    as_of are undone. ``adj_close`` also back-adjusts for dividends with an
    ex-date on or before as_of. Nothing known only after as_of leaks in."""
    as_of = as_of or date.today()
    ticker = ticker.upper()
    prices_query = (
        select(db.prices_daily.c.date, db.prices_daily.c.close)
        .where(and_(db.prices_daily.c.ticker == ticker, db.prices_daily.c.date <= as_of))
        .order_by(db.prices_daily.c.date)
    )
    actions_query = select(db.corporate_actions).where(db.corporate_actions.c.ticker == ticker)
    with engine().connect() as conn:
        rows = conn.execute(prices_query).mappings().all()
        actions = conn.execute(actions_query).mappings().all()
    frame = pd.DataFrame(rows, columns=["date", "close"])
    if frame.empty:
        return pd.DataFrame(columns=["date", "close", "adj_close"])
    frame["close"] = frame["close"].astype(float) * _future_split(actions, as_of)
    frame["adj_close"] = _dividend_adjusted(frame, actions, as_of)
    return frame.tail(days).reset_index(drop=True)


def _future_split(actions, as_of: date) -> float:
    """Product of split ratios after as_of. Stored closes are adjusted for all
    splits, so multiplying by this restores the price as quoted on as_of."""
    factor = 1.0
    for action in actions:
        if action["date"] > as_of and action["split_ratio"]:
            factor *= action["split_ratio"]
    return factor


def _dividend_adjusted(frame: pd.DataFrame, actions, as_of: date) -> pd.Series:
    """Back-adjust closes for dividends with ex-date on or before as_of.

    Stored dividends share the closes' split basis, so both are scaled the same
    way and the ratio is unaffected."""
    future_split = _future_split(actions, as_of)
    adj = frame["close"].copy()
    for action in actions:
        if action["date"] > as_of or not action["dividend"]:
            continue
        before = frame["date"] < action["date"]
        if not before.any():
            continue
        prev_close = frame.loc[before, "close"].iloc[-1]
        if prev_close <= 0:
            continue
        factor = 1 - action["dividend"] * future_split / prev_close
        if factor > 0:
            adj[before] *= factor
    return adj


def latest_price_date() -> date | None:
    """Most recent trading day in the database: the default analysis date.

    Defaulting to the data's own date (not the calendar date) keeps a frozen
    snapshot honest: its news window and freshness labels do not drift."""
    with engine().connect() as conn:
        return conn.execute(select(func.max(db.prices_daily.c.date))).scalar_one()
