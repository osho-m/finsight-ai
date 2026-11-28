"""Ingestion jobs. Each source is ingested per ticker; one failure does not stop the rest."""

import logging
from dataclasses import dataclass, field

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
    wants_sec = bool({"sec", "filings"} & set(sources))
    cik_by_ticker: dict[str, int] = {}
    if wants_sec:
        try:
            cik_by_ticker = sec.ticker_map(client)
        except Exception as exc:  # noqa: BLE001 - SEC being down must not stop price and news jobs
            report.errors.append(f"SEC ticker list failed: {exc}")
            wants_sec = False

    for ticker in [t.upper() for t in tickers]:
        # A failed SEC lookup skips only the SEC jobs; prices and news still run.
        submissions = _load_submissions(engine, client, report, ticker, cik_by_ticker) if wants_sec else None
        cik = cik_by_ticker.get(ticker)
        if submissions is not None and "sec" in sources:
            _step(report, ticker, "facts", _ingest_facts, engine, client, ticker, cik)
        if submissions is not None and "filings" in sources:
            _step(report, ticker, "filing_chunks", _ingest_filing, engine, client, ticker, cik, submissions)
        if "prices" in sources:
            _step(report, ticker, "prices_daily", _ingest_prices, engine, ticker)
        if "news" in sources:
            _step(report, ticker, "news", _ingest_news, engine, ticker)
    return report


def _load_submissions(
    engine: Engine, client: HttpClient, report: IngestReport, ticker: str, cik_by_ticker: dict[str, int]
) -> dict | None:
    cik = cik_by_ticker.get(ticker)
    if cik is None:
        report.errors.append(f"{ticker}: not found in SEC ticker list")
        return None
    try:
        submissions = client.get_json(sec.SUBMISSIONS_URL.format(cik=cik))
        report.add("companies", db.upsert(engine, db.companies, [sec.company_row(ticker, cik, submissions)]))
    except Exception as exc:  # noqa: BLE001 - keep going with this ticker's other sources
        report.errors.append(f"{ticker}: submissions failed: {exc}")
        return None
    return submissions


def _step(report: IngestReport, ticker: str, key: str, job, *args) -> None:
    try:
        count = job(*args)
        report.add(key, count)
        log.info("%s %s: %s rows", ticker, key, count)
    except Exception as exc:  # noqa: BLE001 - one source failing must not stop the others
        log.exception("%s %s failed", ticker, key)
        report.errors.append(f"{ticker}: {key} failed: {exc}")


def _ingest_prices(engine: Engine, ticker: str) -> int:
    """Replace this ticker's prices and corporate actions together.

    yfinance closes are split-adjusted to the download date, and get_prices undoes
    later splits using corporate_actions. Both sets must share one split basis, so
    both are fetched before anything is written and then replaced wholesale in one
    transaction. If either fetch fails, the exception reaches _step as an ingest
    error and the previous consistent data stays."""
    prices = market.fetch_prices(ticker)
    if not prices:
        # A download of only missing closes normalizes to nothing; replacing with
        # that would wipe the stored history.
        raise RuntimeError(f"no usable closes for {ticker}; stored prices kept")
    actions = market.fetch_actions(ticker)
    with engine.begin() as conn:
        count = db.replace_ticker_rows(conn, db.prices_daily, {ticker}, prices)
        db.replace_ticker_rows(conn, db.corporate_actions, {ticker}, actions)
    return count


def _ingest_news(engine: Engine, ticker: str) -> int:
    return db.upsert(engine, db.news, market.fetch_news(ticker, config.finnhub_api_key()))


def _ingest_facts(engine: Engine, client: HttpClient, ticker: str, cik: int) -> int:
    rows = sec.fact_rows(ticker, client.get_json(sec.FACTS_URL.format(cik=cik)))
    if not rows:
        raise RuntimeError("no us-gaap annual facts")
    # companyfacts returns full history, so replace this ticker's facts wholesale.
    return db.replace_ticker_rows(engine, db.facts, {ticker}, rows)


def _ingest_filing(engine: Engine, client: HttpClient, ticker: str, cik: int, submissions: dict) -> int:
    filing = sec.latest_annual_filing(submissions)
    if filing is None:
        raise RuntimeError("no 10-K or 20-F in recent filings")
    url = sec.filing_url(cik, filing["accession"], filing["document"])
    text = sec.html_to_text(client.get(url).text)
    rows = sec.chunk_rows(ticker, filing, url, text)
    if not rows:
        raise RuntimeError(f"could not find Item 1A or Item 7 in {url}")
    # Only the latest annual filing is kept per ticker.
    return db.replace_ticker_rows(engine, db.filing_chunks, {ticker}, rows)
