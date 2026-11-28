from datetime import date

import pandas as pd
import pytest

from finsight import db, store
from finsight.ingest import market, pipeline

DATES = [date(2024, 1, d) for d in (2, 3, 4, 5, 8, 9)]


def _seed(database, ticker: str, closes: list[float], actions: list[dict] = ()) -> None:
    db.upsert(
        database,
        db.prices_daily,
        [{"ticker": ticker, "date": d, "close": c, "adj_close": c} for d, c in zip(DATES, closes, strict=True)],
    )
    db.upsert(database, db.corporate_actions, [{"ticker": ticker, **a} for a in actions])


def test_no_actions_leaves_prices_unchanged(database):
    _seed(database, "PIT1", [100, 101, 102, 103, 104, 105])
    frame = store.get_prices("PIT1", DATES[-1])
    assert list(frame["close"]) == [100, 101, 102, 103, 104, 105]
    assert list(frame["adj_close"]) == list(frame["close"])


def test_future_split_is_undone(database):
    # Stored closes are split-adjusted: a 2:1 split on Jan 8 halved everything before it.
    _seed(database, "PIT2", [50, 50, 50, 50, 100, 100], [{"date": DATES[4], "dividend": 0.0, "split_ratio": 2.0}])
    before = store.get_prices("PIT2", DATES[3])
    assert list(before["close"]) == [100, 100, 100, 100]
    after = store.get_prices("PIT2", DATES[-1])
    assert list(after["close"]) == [50, 50, 50, 50, 100, 100]


def test_future_dividend_does_not_leak(database):
    _seed(database, "PIT3", [100] * 6, [{"date": DATES[4], "dividend": 2.0, "split_ratio": 1.0}])
    frame = store.get_prices("PIT3", DATES[3])
    assert list(frame["adj_close"]) == list(frame["close"])


def test_past_dividend_back_adjusts_earlier_rows(database):
    _seed(database, "PIT4", [100] * 6, [{"date": DATES[4], "dividend": 2.0, "split_ratio": 1.0}])
    frame = store.get_prices("PIT4", DATES[-1])
    assert list(frame["adj_close"][:4]) == pytest.approx([98.0] * 4)
    assert list(frame["adj_close"][4:]) == [100, 100]
    assert list(frame["close"]) == [100] * 6


def test_unknown_ticker_returns_empty_frame(database):
    frame = store.get_prices("PIT_NONE", DATES[-1])
    assert frame.empty
    assert list(frame.columns) == ["date", "close", "adj_close"]


def test_action_rows_skips_empty_rows():
    frame = pd.DataFrame(
        {"Dividends": [0.0, 0.5, 0.0], "Stock Splits": [0.0, 0.0, 4.0]},
        index=pd.to_datetime(["2024-01-02", "2024-02-01", "2024-03-01"]),
    )
    # yfinance reports "no split" as 0.0; treat it as ratio 1.
    rows = market.action_rows("ABC", frame)
    assert rows == [
        {"ticker": "ABC", "date": date(2024, 2, 1), "dividend": 0.5, "split_ratio": 1.0},
        {"ticker": "ABC", "date": date(2024, 3, 1), "dividend": 0.0, "split_ratio": 4.0},
    ]


def test_ingest_prices_survives_actions_failure(database, monkeypatch):
    rows = [{"ticker": "PIT5", "date": DATES[0], "close": 10.0, "adj_close": 10.0}]
    monkeypatch.setattr(market, "fetch_prices", lambda ticker: rows)

    def boom(ticker):
        raise RuntimeError("actions down")

    monkeypatch.setattr(market, "fetch_actions", boom)
    assert pipeline._ingest_prices(database, "PIT5") == 1
