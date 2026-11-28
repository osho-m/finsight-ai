from datetime import date, datetime

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from finsight import db, snapshot
from finsight.ingest import pipeline


def _engine(tmp_path, name="t.db"):
    return db.get_engine(f"sqlite:///{(tmp_path / name).as_posix()}")


def _chunk(ticker, accession, index=0):
    return {
        "ticker": ticker,
        "accession": accession,
        "form": "10-K",
        "filed": date(2025, 2, 1),
        "section": "Item 1A. Risk Factors",
        "chunk_index": index,
        "text": f"{ticker} {accession}",
        "url": "",
    }


def _count(engine, table, **where):
    query = select(func.count()).select_from(table)
    for column, value in where.items():
        query = query.where(table.c[column] == value)
    with engine.connect() as conn:
        return conn.execute(query).scalar_one()


def test_sec_ticker_list_failure_still_runs_prices_and_news(tmp_path, monkeypatch):
    engine = _engine(tmp_path)
    ran = []

    def down(client):
        raise ConnectionError("sec down")

    monkeypatch.setattr(pipeline.sec, "ticker_map", down)
    monkeypatch.setattr(pipeline, "_ingest_prices", lambda eng, t: ran.append(("prices", t)) or 1)
    monkeypatch.setattr(pipeline, "_ingest_news", lambda eng, t: ran.append(("news", t)) or 1)
    report = pipeline.run(engine, ["AAA"])
    assert report.errors == ["SEC ticker list failed: sec down"]
    assert ran == [("prices", "AAA"), ("news", "AAA")]


def test_unknown_sec_ticker_still_runs_prices_and_news(tmp_path, monkeypatch):
    engine = _engine(tmp_path)
    ran = []
    monkeypatch.setattr(pipeline.sec, "ticker_map", lambda client: {})
    monkeypatch.setattr(pipeline, "_ingest_prices", lambda eng, t: ran.append("prices") or 1)
    monkeypatch.setattr(pipeline, "_ingest_news", lambda eng, t: ran.append("news") or 1)
    report = pipeline.run(engine, ["AAA"])
    assert report.errors == ["AAA: not found in SEC ticker list"]
    assert ran == ["prices", "news"]


def test_failed_replacement_keeps_the_old_rows(tmp_path):
    engine = _engine(tmp_path)
    db.upsert(engine, db.filing_chunks, [_chunk("AAA", "old")])
    bad = [_chunk("AAA", "new"), {**_chunk("AAA", "new", 1), "text": None}]  # NOT NULL violation
    with pytest.raises(IntegrityError):
        db.replace_ticker_rows(engine, db.filing_chunks, {"AAA"}, bad)
    assert _count(engine, db.filing_chunks, accession="old") == 1
    assert _count(engine, db.filing_chunks, accession="new") == 0


def test_two_tickers_can_share_a_filing(tmp_path):
    engine = _engine(tmp_path)
    db.upsert(engine, db.filing_chunks, [_chunk("GOOG", "same"), _chunk("GOOGL", "same")])
    assert _count(engine, db.filing_chunks) == 2


def _write_snapshot(engine, directory, accession):
    db.upsert(
        engine,
        db.companies,
        [{"ticker": "AAA", "cik": 1, "name": "A", "sector": "", "description": "", "updated_at": datetime(2025, 1, 1)}],
    )
    db.replace_ticker_rows(
        engine,
        db.facts,
        {"AAA"},
        [
            {
                "ticker": "AAA",
                "concept": "StockholdersEquity",
                "unit": "USD",
                "start": None,
                "end": date(2024, 12, 31),
                "value": 1.0,
                "form": "10-K",
                "fiscal_year": 2024,
                "fiscal_period": "FY",
                "filed": date(2025, 2, 1),
                "accession": accession,
            }
        ],
    )
    db.replace_ticker_rows(engine, db.filing_chunks, {"AAA"}, [_chunk("AAA", accession)])
    snapshot.export_snapshot(engine, directory)


def test_reloading_the_snapshot_replaces_instead_of_duplicating(tmp_path):
    source = _engine(tmp_path, "source.db")
    _write_snapshot(source, tmp_path / "snap", "older")
    target = _engine(tmp_path, "target.db")
    db.replace_ticker_rows(target, db.filing_chunks, {"AAA"}, [_chunk("AAA", "newer-live")])

    snapshot.load_snapshot(target, tmp_path / "snap")
    snapshot.load_snapshot(target, tmp_path / "snap")

    # One filing per ticker, and an instant fact (start=None) is not duplicated.
    assert _count(target, db.filing_chunks) == 1
    assert _count(target, db.facts) == 1


def test_interrupted_snapshot_load_leaves_nothing_and_is_retried(tmp_path, monkeypatch):
    source = _engine(tmp_path, "source.db")
    _write_snapshot(source, tmp_path / "snap", "acc")
    target = _engine(tmp_path, "target.db")
    real_replace = db.replace_ticker_rows

    def fail_on_chunks(conn, table, tickers, rows):
        if table is db.filing_chunks:
            raise OSError("disk full")
        return real_replace(conn, table, tickers, rows)

    monkeypatch.setattr(db, "replace_ticker_rows", fail_on_chunks)
    with pytest.raises(OSError):
        snapshot.load_snapshot(target, tmp_path / "snap")
    assert _count(target, db.companies) == 0

    monkeypatch.setattr(db, "replace_ticker_rows", real_replace)
    monkeypatch.setattr(snapshot.config, "SNAPSHOT_DIR", tmp_path / "snap")
    snapshot.load_snapshot(target, tmp_path / "snap")
    assert _count(target, db.companies) == 1 and _count(target, db.filing_chunks) == 1
