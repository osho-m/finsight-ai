from datetime import date, datetime

from finsight import bootstrap, db
from finsight.ingest.pipeline import IngestReport


def _engine(tmp_path, latest_price: date | None):
    engine = db.get_engine(f"sqlite:///{(tmp_path / 'boot.db').as_posix()}")
    db.upsert(
        engine,
        db.companies,
        [
            {"ticker": t, "cik": i, "name": t, "sector": "", "description": "", "updated_at": datetime(2025, 1, 1)}
            for i, t in enumerate(["AAA", "BBB"], start=1)
        ],
    )
    if latest_price:
        db.upsert(engine, db.prices_daily, [{"ticker": "AAA", "date": latest_price, "close": 1.0, "adj_close": 1.0}])
    return engine


def test_stale_tickers_flags_missing_and_old_prices(tmp_path):
    engine = _engine(tmp_path, date(2025, 6, 27))
    assert bootstrap.stale_tickers(engine, today=date(2025, 6, 30)) == ["BBB"]
    assert bootstrap.stale_tickers(engine, today=date(2025, 7, 10)) == ["AAA", "BBB"]


def test_ensure_market_data_fetches_only_stale_tickers(tmp_path, monkeypatch):
    engine = _engine(tmp_path, date.today())
    calls = []

    def fake_run(eng, tickers, sources):
        calls.append((tickers, sources))
        return IngestReport(errors=["BBB: prices_daily failed: blocked"])

    monkeypatch.setenv("FINSIGHT_FETCH_MARKET_DATA", "1")
    monkeypatch.setattr(bootstrap.pipeline, "run", fake_run)
    assert bootstrap.ensure_market_data(engine) == ["BBB: prices_daily failed: blocked"]
    assert calls == [(["BBB"], ("prices", "news"))]


def test_ensure_market_data_never_raises(tmp_path, monkeypatch):
    engine = _engine(tmp_path, None)

    def boom(*args):
        raise ConnectionError("no network")

    monkeypatch.setenv("FINSIGHT_FETCH_MARKET_DATA", "1")
    monkeypatch.setattr(bootstrap.pipeline, "run", boom)
    assert bootstrap.ensure_market_data(engine) == ["no network"]


def test_fetch_can_be_disabled(tmp_path, monkeypatch):
    engine = _engine(tmp_path, None)
    monkeypatch.setenv("FINSIGHT_FETCH_MARKET_DATA", "0")
    monkeypatch.setattr(bootstrap.pipeline, "run", lambda *a: (_ for _ in ()).throw(AssertionError("fetched")))
    assert bootstrap.ensure_market_data(engine) == []
