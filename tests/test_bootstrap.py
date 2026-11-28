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


def test_ensure_market_data_fetches_prices_and_news_separately(tmp_path, monkeypatch):
    engine = _engine(tmp_path, date.today())
    db.upsert(
        engine,
        db.news,
        [{"ticker": "AAA", "published_at": datetime.now(), "headline": "h", "source": "", "url": "", "provider": "x"}],
    )
    calls = []

    def fake_run(eng, tickers, sources):
        calls.append((tickers, sources))
        return IngestReport(errors=[f"{tickers[0]}: {sources[0]} failed: blocked"])

    monkeypatch.setenv("FINSIGHT_FETCH_MARKET_DATA", "1")
    monkeypatch.setattr(bootstrap.pipeline, "run", fake_run)
    assert bootstrap.ensure_market_data(engine) == ["BBB: prices failed: blocked", "BBB: news failed: blocked"]
    # AAA has a fresh price and fresh news, so it is fetched for neither.
    assert calls == [(["BBB"], ("prices",)), (["BBB"], ("news",))]


def test_news_is_retried_when_prices_are_fresh(tmp_path):
    engine = _engine(tmp_path, date.today())
    assert bootstrap.stale_tickers(engine) == ["BBB"]
    assert bootstrap.stale_news_tickers(engine) == ["AAA", "BBB"]


def test_ensure_market_data_never_raises(tmp_path, monkeypatch):
    engine = _engine(tmp_path, None)

    def boom(*args):
        raise ConnectionError("no network")

    monkeypatch.setenv("FINSIGHT_FETCH_MARKET_DATA", "1")
    monkeypatch.setattr(bootstrap.pipeline, "run", boom)
    assert bootstrap.ensure_market_data(engine) == ["no network", "no network"]


def test_fetch_can_be_disabled(tmp_path, monkeypatch):
    engine = _engine(tmp_path, None)
    monkeypatch.setenv("FINSIGHT_FETCH_MARKET_DATA", "0")
    monkeypatch.setattr(bootstrap.pipeline, "run", lambda *a: (_ for _ in ()).throw(AssertionError("fetched")))
    assert bootstrap.ensure_market_data(engine) == []
