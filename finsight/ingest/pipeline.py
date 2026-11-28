"""Ingestion jobs. Each source is ingested per ticker; one failure does not stop the rest."""

import logging
from dataclasses import dataclass, field

from sqlalchemy import delete
from sqlalchemy.engine import Engine

from finsight import config, db
from finsight.ingest import market, sec
from finsight.ingest.http import HttpClient

log = logging.getLogger(__name__)

SOURCES = ("sec", "filings", "prices", "news")


@dataclass
class IngestReport:
    rows: dict[str, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)

    def add(self, key: str, count: int) -> None:
        self.rows[key] = self.rows.get(key, 0) + count


def run(engine: Engine, tickers: list[str], sources: tuple[str, ...] = SOURCES) -> IngestReport:
    report = IngestReport()
    client = HttpClient(config.sec_user_agent())
    cik_by_ticker = sec.ticker_map(client) if {"sec", "filings"} & set(sources) else {}

    for ticker in [t.upper() for t in tickers]:
        submissions = None
        cik = cik_by_ticker.get(ticker)
        if {"sec", "filings"} & set(sources):
            if cik is None:
                report.errors.append(f"{ticker}: not found in SEC ticker list")
                continue
            try:
                submissions = client.get_json(sec.SUBMISSIONS_URL.format(cik=cik))
                report.add("companies", db.upsert(engine, db.companies, [sec.company_row(ticker, cik, submissions)]))
            except Exception as exc:  # noqa: BLE001 - keep going with other tickers
                report.errors.append(f"{ticker}: submissions failed: {exc}")
                continue

        if "sec" in sources:
            _step(report, ticker, "facts", _ingest_facts, engine, client, ticker, cik)
        if "filings" in sources:
            _step(report, ticker, "filing_chunks", _ingest_filing, engine, client, ticker, cik, submissions)
        if "prices" in sources:
            _step(report, ticker, "prices_daily", _ingest_prices, engine, ticker)
        if "news" in sources:
            _step(report, ticker, "news", _ingest_news, engine, ticker)
    return report


def _step(report: IngestReport, ticker: str, key: str, job, *args) -> None:
    try:
        count = job(*args)
        report.add(key, count)
        log.info("%s %s: %s rows", ticker, key, count)
    except Exception as exc:  # noqa: BLE001 - one source failing must not stop the others
        log.exception("%s %s failed", ticker, key)
        report.errors.append(f"{ticker}: {key} failed: {exc}")


def _ingest_prices(engine: Engine, ticker: str) -> int:
    return db.upsert(engine, db.prices_daily, market.fetch_prices(ticker))


def _ingest_news(engine: Engine, ticker: str) -> int:
    return db.upsert(engine, db.news, market.fetch_news(ticker, config.finnhub_api_key()))


def _ingest_facts(engine: Engine, client: HttpClient, ticker: str, cik: int) -> int:
    rows = sec.fact_rows(ticker, client.get_json(sec.FACTS_URL.format(cik=cik)))
    if not rows:
        raise RuntimeError("no us-gaap annual facts")
    # companyfacts returns full history, so replace this ticker's facts wholesale.
    with engine.begin() as conn:
        conn.execute(delete(db.facts).where(db.facts.c.ticker == ticker))
    return db.upsert(engine, db.facts, rows)


def _ingest_filing(engine: Engine, client: HttpClient, ticker: str, cik: int, submissions: dict) -> int:
    filing = sec.latest_annual_filing(submissions)
    if filing is None:
        raise RuntimeError("no 10-K or 20-F in recent filings")
    url = sec.filing_url(cik, filing["accession"], filing["document"])
    text = sec.html_to_text(client.get(url).text)
    rows = sec.chunk_rows(ticker, filing, url, text)
    if not rows:
        raise RuntimeError(f"could not find Item 1A or Item 7 in {url}")
    with engine.begin() as conn:
        conn.execute(delete(db.filing_chunks).where(db.filing_chunks.c.ticker == ticker))
    return db.upsert(engine, db.filing_chunks, rows)
