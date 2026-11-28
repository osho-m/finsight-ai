"""Committed text snapshot of the SEC-derived tables.

`python -m finsight.ingest --export-snapshot` writes companies, facts and
filing_chunks into data/snapshot/. On startup, an empty database is filled from
those files. SEC EDGAR data is public domain, so it can be redistributed; Yahoo
prices and news headlines are not, so they are never committed and are fetched
at startup instead (see finsight.bootstrap).
"""

import logging
from pathlib import Path

import pandas as pd
from sqlalchemy import Date, DateTime, func, select
from sqlalchemy.engine import Engine

from finsight import config, db

log = logging.getLogger(__name__)

# Only public-domain SEC data goes into the committed snapshot.
ORDER = {
    "companies": ["ticker"],
    "facts": ["ticker", "concept", "unit", "end", "start", "accession"],
    "filing_chunks": ["ticker", "accession", "section", "chunk_index"],
}


def export_snapshot(engine: Engine, directory: Path = config.SNAPSHOT_DIR) -> dict[str, int]:
    directory.mkdir(parents=True, exist_ok=True)
    counts = {}
    with engine.connect() as conn:
        for name in ORDER:
            table = db.TABLES[name]
            frame = pd.read_sql(select(table), conn)
            if "id" in frame.columns:
                frame = frame.drop(columns=["id"])
            if "updated_at" in frame.columns:
                frame = frame.drop(columns=["updated_at"])
            frame = frame.sort_values(ORDER[name]).reset_index(drop=True)
            frame.to_csv(directory / f"{name}.csv", index=False, lineterminator="\n")
            counts[name] = len(frame)
    return counts


# Tables that hold a complete set per ticker: loading replaces that ticker's rows.
REPLACE_PER_TICKER = {"facts", "filing_chunks"}


def load_snapshot(engine: Engine, directory: Path = config.SNAPSHOT_DIR) -> dict[str, int]:
    """Load every snapshot table in one transaction.

    Either all tables load or none do, so a company row always means the SEC data
    for it is present, and an interrupted load is retried on the next start."""
    with engine.begin() as conn:
        return _load_tables(conn, directory)


def _load_tables(conn, directory: Path) -> dict[str, int]:
    counts = {}
    for name in ORDER:
        table = db.TABLES[name]
        path = directory / f"{name}.csv"
        if not path.exists():
            continue
        frame = pd.read_csv(path, keep_default_na=False, na_values={"start": [""], "fiscal_year": [""]})
        for column in table.columns:
            if column.name not in frame.columns:
                continue
            if isinstance(column.type, DateTime):
                frame[column.name] = pd.to_datetime(frame[column.name])
            elif isinstance(column.type, Date):
                frame[column.name] = pd.to_datetime(frame[column.name]).dt.date
        if name == "companies":
            frame["updated_at"] = pd.Timestamp.now(tz="UTC").tz_localize(None)
        rows = [
            {key: (None if _is_missing(value) else _native(value)) for key, value in row.items()}
            for row in frame.to_dict(orient="records")
        ]
        if name in REPLACE_PER_TICKER:
            counts[name] = db.replace_ticker_rows(conn, table, {row["ticker"] for row in rows}, rows)
        else:
            counts[name] = db.upsert(conn, table, rows)
    return counts


def _is_missing(value) -> bool:
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _native(value):
    if isinstance(value, pd.Timestamp):
        return value.to_pydatetime()
    if hasattr(value, "item"):
        return value.item()
    return value


def ensure_loaded(engine: Engine) -> bool:
    """Fill an empty database from the snapshot. Returns True when it loaded."""
    with engine.connect() as conn:
        has_companies = conn.execute(select(func.count()).select_from(db.companies)).scalar_one()
    if has_companies:
        return False
    counts = load_snapshot(engine)
    log.info("Loaded snapshot: %s", counts)
    return bool(counts)
