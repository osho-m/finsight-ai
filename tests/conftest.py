"""Test database: a throwaway SQLite file filled with a small, hand-built dataset.
No test touches the network."""

import os
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import create_engine

from finsight import calibration, db, security, store


def _business_days(end: date, count: int) -> list[date]:
    days, current = [], end
    while len(days) < count:
        if current.weekday() < 5:
            days.append(current)
        current -= timedelta(days=1)
    return days[::-1]


def fact(concept, start, end, value, filed, form="10-K", unit="USD", accession=None):
    return {
        "ticker": "TEST",
        "concept": concept,
        "unit": unit,
        "start": date.fromisoformat(start) if start else None,
        "end": date.fromisoformat(end),
        "value": float(value),
        "form": form,
        "fiscal_year": None,
        "fiscal_period": "FY",
        "filed": date.fromisoformat(filed),
        "accession": accession or f"acc-{filed}",
    }


TEST_FACTS = [
    fact("RevenueFromContractWithCustomerExcludingAssessedTax", "2023-01-01", "2023-12-31", 100, "2024-02-15"),
    fact("RevenueFromContractWithCustomerExcludingAssessedTax", "2024-01-01", "2024-12-31", 120, "2025-02-15"),
    fact("GrossProfit", "2024-01-01", "2024-12-31", 60, "2025-02-15"),
    fact("EarningsPerShareDiluted", "2023-01-01", "2023-12-31", 2.0, "2024-02-15", unit="USD/shares"),
    fact("EarningsPerShareDiluted", "2024-01-01", "2024-12-31", 2.5, "2025-02-15", unit="USD/shares"),
    fact("StockholdersEquity", None, "2024-12-31", 200, "2025-02-15"),
    fact("LongTermDebt", None, "2024-12-31", 50, "2025-02-15"),
    fact("NetCashProvidedByUsedInOperatingActivities", "2024-01-01", "2024-12-31", 30, "2025-02-15"),
    fact("PaymentsToAcquirePropertyPlantAndEquipment", "2024-01-01", "2024-12-31", 6, "2025-02-15"),
]

PRICE_END = date(2025, 6, 30)


@pytest.fixture(scope="session")
def database(tmp_path_factory):
    # CI also runs the suite against Postgres by setting FINSIGHT_TEST_DATABASE_URL.
    url = os.getenv("FINSIGHT_TEST_DATABASE_URL")
    if url:
        db.metadata.drop_all(create_engine(url))
    else:
        url = f"sqlite:///{(tmp_path_factory.mktemp('db') / 'test.db').as_posix()}"
    engine = db.get_engine(url)

    db.upsert(
        engine,
        db.companies,
        [
            {
                "ticker": "TEST",
                "cik": 1,
                "name": "Test Corp",
                "sector": "Services-Prepackaged Software",
                "description": "A test company.",
                "updated_at": datetime(2025, 1, 1),
            }
        ],
    )
    db.upsert(engine, db.facts, TEST_FACTS)
    days = _business_days(PRICE_END, 200)
    db.upsert(
        engine,
        db.prices_daily,
        [
            {
                "ticker": "TEST",
                "date": d,
                "open": None,
                "high": None,
                "low": None,
                "close": 100 + i * 0.1,
                "adj_close": 100 + i * 0.1,
                "volume": 1000.0,
            }
            for i, d in enumerate(days)
        ],
    )
    db.upsert(
        engine,
        db.news,
        [
            {
                "ticker": "TEST",
                "published_at": datetime(2025, 6, 20, 12),
                "headline": "Test Corp wins strong contract",
                "source": "Wire",
                "url": "",
                "provider": "yfinance",
            },
            {
                "ticker": "TEST",
                "published_at": datetime(2025, 7, 5, 12),
                "headline": "Test Corp losses raise concern",
                "source": "Wire",
                "url": "",
                "provider": "yfinance",
            },
        ],
    )
    db.upsert(
        engine,
        db.filing_chunks,
        [
            {
                "ticker": "TEST",
                "accession": "acc-2025-02-15",
                "form": "10-K",
                "filed": date(2025, 2, 15),
                "section": "Item 1A. Risk Factors",
                "chunk_index": 0,
                "text": "Competition and supply chain disruption could hurt margins.",
                "url": "https://example.test/10k",
            },
            {
                "ticker": "TEST",
                "accession": "acc-2025-02-15",
                "form": "10-K",
                "filed": date(2025, 2, 15),
                "section": "Item 7. MD&A",
                "chunk_index": 0,
                "text": "Revenue grew on strong subscription demand and pricing.",
                "url": "https://example.test/10k",
            },
        ],
    )
    return engine


@pytest.fixture(autouse=True)
def use_test_database(database, monkeypatch, tmp_path):
    monkeypatch.setattr(store, "engine", lambda: database)
    # Tests never read the committed calibration; the ones that need one write their own.
    monkeypatch.setenv("FINSIGHT_CALIBRATION_PATH", str(tmp_path / "no-calibration.json"))
    calibration.load.cache_clear()
    # Auth off and a fresh rate limiter, so test order never trips the limit.
    monkeypatch.delenv("FINSIGHT_API_KEYS", raising=False)
    security.limiter.reset()
    for name in ("OPENAI_API_KEY", "FINSIGHT_LLM_API_KEY", "FINSIGHT_LLM_BASE_URL"):
        monkeypatch.delenv(name, raising=False)
    yield
