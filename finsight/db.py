"""Database schema (SQLAlchemy Core). SQLite by default, Postgres via DATABASE_URL."""

from functools import lru_cache

from sqlalchemy import (
    Column,
    Date,
    DateTime,
    Float,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
    create_engine,
    delete,
    insert,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Connection, Engine

from finsight import config

metadata = MetaData()

companies = Table(
    "companies",
    metadata,
    Column("ticker", String(16), primary_key=True),
    Column("cik", Integer, nullable=False),
    Column("name", String(256), nullable=False),
    Column("sector", String(256), nullable=False, default=""),
    Column("description", Text, nullable=False, default=""),
    Column("updated_at", DateTime, nullable=False),
)

# Raw XBRL facts from SEC companyfacts. Metrics are computed at read time from the
# facts that were filed on or before the analysis date (point-in-time).
facts = Table(
    "facts",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("ticker", String(16), nullable=False, index=True),
    Column("concept", String(128), nullable=False),
    Column("unit", String(32), nullable=False),
    Column("start", Date, nullable=True),
    Column("end", Date, nullable=False),
    Column("value", Float, nullable=False),
    Column("form", String(16), nullable=False),
    Column("fiscal_year", Integer, nullable=True),
    Column("fiscal_period", String(8), nullable=True),
    Column("filed", Date, nullable=False),
    Column("accession", String(32), nullable=False),
    UniqueConstraint("ticker", "concept", "unit", "start", "end", "accession", name="uq_fact"),
)

prices_daily = Table(
    "prices_daily",
    metadata,
    Column("ticker", String(16), primary_key=True),
    Column("date", Date, primary_key=True),
    Column("open", Float),
    Column("high", Float),
    Column("low", Float),
    Column("close", Float, nullable=False),
    Column("adj_close", Float, nullable=False),
    Column("volume", Float),
)

# Dividends and splits by ex-date. get_prices adjusts closes at read time using only
# the actions known on the analysis date, so a backtest never sees a future split
# or dividend baked into an earlier price.
corporate_actions = Table(
    "corporate_actions",
    metadata,
    Column("ticker", String(16), primary_key=True),
    Column("date", Date, primary_key=True),
    Column("dividend", Float, nullable=False, default=0.0),
    Column("split_ratio", Float, nullable=False, default=1.0),
)

news = Table(
    "news",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("ticker", String(16), nullable=False, index=True),
    Column("published_at", DateTime, nullable=False),
    Column("headline", Text, nullable=False),
    Column("source", String(128), nullable=False, default=""),
    Column("url", Text, nullable=False, default=""),
    Column("provider", String(32), nullable=False),
    UniqueConstraint("ticker", "headline", name="uq_news"),
)

filing_chunks = Table(
    "filing_chunks",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("ticker", String(16), nullable=False, index=True),
    Column("accession", String(32), nullable=False),
    Column("form", String(16), nullable=False),
    Column("filed", Date, nullable=False),
    Column("section", String(64), nullable=False),
    Column("chunk_index", Integer, nullable=False),
    Column("text", Text, nullable=False),
    Column("url", Text, nullable=False, default=""),
    UniqueConstraint("ticker", "accession", "section", "chunk_index", name="uq_chunk"),
)

TABLES = {t.name: t for t in (companies, facts, prices_daily, corporate_actions, news, filing_chunks)}


@lru_cache(maxsize=4)
def get_engine(url: str | None = None) -> Engine:
    url = url or config.database_url()
    if url.startswith("sqlite:///"):
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    engine = create_engine(url, future=True)
    metadata.create_all(engine)
    return engine


def upsert(target: Engine | Connection, table: Table, rows: list[dict]) -> int:
    """Insert rows, skipping or refreshing ones that already exist.

    ``target`` is an Engine (one transaction of its own) or a Connection inside
    the caller's transaction."""
    if not rows:
        return 0
    dialect = target.dialect.name
    if dialect == "sqlite":
        stmt = sqlite_insert(table)
    elif dialect == "postgresql":
        stmt = pg_insert(table)
    else:  # pragma: no cover - other databases are not supported
        stmt = insert(table)
    if dialect in ("sqlite", "postgresql"):
        keys = _conflict_keys(table)
        updatable = [c.name for c in table.columns if c.name not in keys and c.name != "id"]
        if updatable and table.primary_key.columns.keys() == keys:
            stmt = stmt.on_conflict_do_update(
                index_elements=keys, set_={name: stmt.excluded[name] for name in updatable}
            )
        else:
            stmt = stmt.on_conflict_do_nothing(index_elements=keys)
    if isinstance(target, Connection):
        _execute_batches(target, stmt, rows)
    else:
        with target.begin() as conn:
            _execute_batches(conn, stmt, rows)
    return len(rows)


def _execute_batches(conn: Connection, stmt, rows: list[dict]) -> None:
    for start in range(0, len(rows), 500):
        conn.execute(stmt, rows[start : start + 500])


def replace_ticker_rows(target: Engine | Connection, table: Table, tickers: set[str], rows: list[dict]) -> int:
    """Delete the given tickers' rows and insert ``rows`` in one transaction.

    Used for tables that hold a complete set per ticker (facts, filing passages):
    a failed insert rolls the delete back, and a nullable column in the unique key
    can never produce duplicates because nothing old survives."""
    if isinstance(target, Connection):
        return _replace(target, table, tickers, rows)
    with target.begin() as conn:
        return _replace(conn, table, tickers, rows)


def _replace(conn: Connection, table: Table, tickers: set[str], rows: list[dict]) -> int:
    conn.execute(delete(table).where(table.c.ticker.in_(sorted(tickers))))
    return upsert(conn, table, rows)


def _conflict_keys(table: Table) -> list[str]:
    for constraint in table.constraints:
        if isinstance(constraint, UniqueConstraint):
            return [c.name for c in constraint.columns]
    return table.primary_key.columns.keys()
