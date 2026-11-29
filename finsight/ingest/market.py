"""Daily prices (yfinance) and news headlines (Finnhub when keyed, else yfinance)."""

import logging
from datetime import UTC, date, datetime, timedelta

import pandas as pd

from finsight.ingest.http import HttpClient

log = logging.getLogger(__name__)

FINNHUB_NEWS_URL = "https://finnhub.io/api/v1/company-news"
YAHOO_NEWS_COUNT = 50


def price_rows(ticker: str, frame: pd.DataFrame) -> list[dict]:
    """Rows for prices_daily from a yfinance download (auto_adjust=False)."""
    rows = []
    for index, row in frame.dropna(subset=["Close"]).iterrows():
        adj = row.get("Adj Close")
        rows.append(
            {
                "ticker": ticker,
                "date": pd.Timestamp(index).date(),
                "open": _float(row.get("Open")),
                "high": _float(row.get("High")),
                "low": _float(row.get("Low")),
                "close": float(row["Close"]),
                "adj_close": float(adj) if pd.notna(adj) else float(row["Close"]),
                "volume": _float(row.get("Volume")),
            }
        )
    return rows


def _float(value) -> float | None:
    return None if value is None or pd.isna(value) else float(value)


def fetch_prices(ticker: str, period: str = "max") -> list[dict]:
    """Full daily history by default. Ingest replaces a ticker's prices wholesale so
    every stored close shares one split basis, so the download must cover all the
    history that past as_of reads need."""
    import yfinance as yf

    frame = yf.download(
        ticker,
        period=period,
        auto_adjust=False,
        progress=False,
        multi_level_index=False,
        threads=False,
    )
    if frame is None or frame.empty:
        raise RuntimeError(f"yfinance returned no prices for {ticker}")
    return price_rows(ticker, frame)


def action_rows(ticker: str, frame: pd.DataFrame) -> list[dict]:
    """Rows for corporate_actions from yfinance ``Ticker.actions`` (Dividends, Stock Splits)."""
    rows = []
    for index, row in frame.iterrows():
        dividend = _float(row.get("Dividends")) or 0.0
        split = _float(row.get("Stock Splits")) or 1.0
        if dividend == 0.0 and split == 1.0:
            continue
        rows.append({"ticker": ticker, "date": pd.Timestamp(index).date(), "dividend": dividend, "split_ratio": split})
    return rows


def fetch_actions(ticker: str) -> list[dict]:
    import yfinance as yf

    frame = yf.Ticker(ticker).actions
    if frame is None or frame.empty:
        return []
    return action_rows(ticker, frame)


def yfinance_news_rows(ticker: str, items: list[dict]) -> list[dict]:
    rows = []
    for item in items:
        content = item.get("content") or item
        title = (content.get("title") or "").strip()
        published = content.get("pubDate") or content.get("displayTime")
        if not title or not published:
            continue
        provider = content.get("provider") or {}
        link = (content.get("canonicalUrl") or {}).get("url") or (content.get("clickThroughUrl") or {}).get("url") or ""
        rows.append(
            {
                "ticker": ticker,
                "published_at": _parse_time(published),
                "headline": title,
                "source": provider.get("displayName", "") if isinstance(provider, dict) else "",
                "url": link,
                "provider": "yfinance",
            }
        )
    return rows


def yahoo_search_news_rows(ticker: str, items: list[dict]) -> list[dict]:
    """Rows from Yahoo's search endpoint, which reaches further back than Ticker.news.

    Search matches text, so stories tagged with other tickers only are dropped."""
    rows = []
    for item in items:
        title = (item.get("title") or "").strip()
        published = item.get("providerPublishTime")
        related = item.get("relatedTickers")
        if not title or not published or (related and ticker.upper() not in related):
            continue
        rows.append(
            {
                "ticker": ticker,
                "published_at": datetime.fromtimestamp(published, tz=UTC).replace(tzinfo=None),
                "headline": title,
                "source": item.get("publisher", ""),
                "url": item.get("link", ""),
                "provider": "yfinance",
            }
        )
    return rows


def finnhub_news_rows(ticker: str, items: list[dict]) -> list[dict]:
    rows = []
    for item in items:
        title = (item.get("headline") or "").strip()
        if not title or not item.get("datetime"):
            continue
        rows.append(
            {
                "ticker": ticker,
                "published_at": datetime.fromtimestamp(item["datetime"], tz=UTC).replace(tzinfo=None),
                "headline": title,
                "source": item.get("source", ""),
                "url": item.get("url", ""),
                "provider": "finnhub",
            }
        )
    return rows


def _parse_time(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(UTC).replace(tzinfo=None)
    return parsed


def fetch_news(ticker: str, finnhub_key: str | None, client: HttpClient | None = None, days: int = 30) -> list[dict]:
    if finnhub_key:
        client = client or HttpClient("finsight-ai", min_interval=1.1)
        today = date.today()
        items = client.get_json(
            FINNHUB_NEWS_URL,
            params={
                "symbol": ticker,
                "from": (today - timedelta(days=days)).isoformat(),
                "to": today.isoformat(),
            },
            # Header, not query string, so the key never lands in logged URLs.
            headers={"X-Finnhub-Token": finnhub_key},
        )
        return finnhub_news_rows(ticker, items)

    import yfinance as yf

    # Ticker.news returns only the ~10 newest stories, often all after the last close, which
    # point-in-time reads then filter out. Search returns up to 50, reaching back a few days.
    try:
        rows = yahoo_search_news_rows(ticker, yf.Search(ticker, max_results=1, news_count=YAHOO_NEWS_COUNT).news or [])
    except Exception:  # noqa: BLE001 - fall back to the shorter feed
        log.warning("Yahoo news search failed for %s; using Ticker.news", ticker, exc_info=True)
        rows = []
    return rows or yfinance_news_rows(ticker, yf.Ticker(ticker).news or [])
