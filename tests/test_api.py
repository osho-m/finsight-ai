from datetime import date, timedelta

from fastapi.testclient import TestClient

from api import app
from finsight import db, snapshot

client = TestClient(app)


def test_health_reports_data():
    body = client.get("/").json()
    assert body["status"] == "ok"
    assert body["companies"] == 1


def test_companies():
    assert client.get("/companies").json()["companies"][0]["ticker"] == "TEST"


def test_analyze_returns_point_in_time_metadata_and_sources():
    response = client.post(
        "/analyze", json={"ticker": "test", "question": "What are the supply chain risks?", "as_of": "2025-06-30"}
    )
    assert response.status_code == 200
    body = response.json()
    assert body["ticker"] == "TEST"
    assert body["signal"] in {"BUY", "HOLD", "SELL"}
    assert body["data_as_of"] == {
        "analysis_date": "2025-06-30",
        "fundamentals_period_end": "2024-12-31",
        "latest_price_date": "2025-06-30",
        "latest_filing_date": "2025-02-15",
        "news_count": 1,  # the July headline is after as_of
    }
    assert body["sources"][0]["section"] == "Item 1A. Risk Factors"
    assert body["sources"][0]["url"] == "https://example.test/10k"


def test_analysis_before_filing_sees_no_filing_or_current_fundamentals():
    body = client.post("/analyze", json={"ticker": "TEST", "as_of": "2025-01-31"}).json()
    assert body["sources"] == []
    assert body["data_as_of"]["fundamentals_period_end"] == "2023-12-31"
    assert body["data_as_of"]["latest_filing_date"] is None


def test_unknown_ticker_is_404():
    response = client.post("/analyze", json={"ticker": "NOPE"})
    assert response.status_code == 404
    assert "NOPE" in response.json()["detail"]


def test_not_enough_prices_is_422():
    response = client.post("/analyze", json={"ticker": "TEST", "as_of": "2020-01-01"})
    assert response.status_code == 422


def test_future_as_of_is_422():
    future = (date.today() + timedelta(days=2)).isoformat()
    assert client.post("/analyze", json={"ticker": "TEST", "as_of": future}).status_code == 422


def test_question_length_is_capped():
    assert client.post("/analyze", json={"ticker": "TEST", "question": "x" * 501}).status_code == 422


def test_snapshot_round_trip(database, tmp_path):
    exported = snapshot.export_snapshot(database, tmp_path)
    fresh = db.get_engine(f"sqlite:///{(tmp_path / 'fresh.db').as_posix()}")
    loaded = snapshot.load_snapshot(fresh, tmp_path)
    assert loaded == exported
    with fresh.connect() as conn:
        start = (
            conn.execute(db.facts.select().where(db.facts.c.concept == "StockholdersEquity"))
            .mappings()
            .first()["start"]
        )
    assert start is None


def test_default_analysis_date_is_latest_trading_day_in_data():
    body = client.post("/analyze", json={"ticker": "TEST"}).json()
    assert body["data_as_of"]["analysis_date"] == "2025-06-30"
    assert body["data_as_of"]["news_count"] == 1
