from datetime import UTC, date, datetime
from unittest.mock import MagicMock

import pandas as pd
import pytest
import requests

from finsight.ingest import market, sec
from finsight.ingest.http import HttpClient

TEN_K = """
<html><body>
<p>Table of Contents</p>
<p>Item 1A.</p><p>Risk Factors</p><p>12</p>
<p>Item 1B.</p><p>Unresolved Staff Comments</p>
<p>Item 7.</p><p>Management's Discussion and Analysis</p><p>30</p>
<p>Item 7A.</p><p>Quantitative and Qualitative Disclosures</p>
<ix:header><p>hidden xbrl header that must not appear</p></ix:header>
<p>Item 1A. Risk Factors</p>
<p>Our business depends on a small number of suppliers and any disruption could hurt results.</p>
<p>12</p>
<p>Competition in our markets is intense and could reduce our margins&nbsp;over time.</p>
<p>Item 1B. Unresolved Staff Comments</p>
<p>None.</p>
<p>Item 7. Management&#8217;s Discussion and Analysis of Financial Condition</p>
<p>Net sales increased 8% driven by higher services revenue across all geographic segments.</p>
<p>Item 7A. Quantitative and Qualitative Disclosures About Market Risk</p>
</body></html>
"""


def test_html_to_text_drops_hidden_xbrl_header_and_entities():
    text = sec.html_to_text(TEN_K)
    assert "hidden xbrl header" not in text
    assert "margins over time" in text
    assert "Management’s Discussion" in text


def test_extract_section_skips_table_of_contents():
    text = sec.html_to_text(TEN_K)
    start, end = sec.SECTIONS["Item 1A. Risk Factors"]
    body = sec.extract_section(text, start, end)
    assert body.startswith("Our business depends")
    assert "Competition in our markets" in body
    assert "Unresolved" not in body


def test_chunk_rows_cover_both_sections_and_drop_page_numbers():
    filing = {"accession": "0000000001-25-000001", "form": "10-K", "filed": date(2025, 2, 1), "document": "x.htm"}
    rows = sec.chunk_rows("TEST", filing, "https://example.test/x.htm", sec.html_to_text(TEN_K))
    sections = {row["section"] for row in rows}
    assert sections == {"Item 1A. Risk Factors", "Item 7. MD&A"}
    assert all("12" != row["text"] for row in rows)


def test_chunk_text_respects_size_and_limit():
    text = "\n".join(f"Paragraph number {i} has enough words to count as real content." for i in range(100))
    chunks = sec.chunk_text(text, size=200, limit=5)
    assert len(chunks) == 5
    assert all(len(chunk) <= 260 for chunk in chunks)


def test_fact_rows_keep_annual_forms_only():
    payload = {
        "facts": {
            "us-gaap": {
                "GrossProfit": {
                    "units": {
                        "USD": [
                            {
                                "start": "2024-01-01",
                                "end": "2024-12-31",
                                "val": 5,
                                "accn": "a",
                                "fy": 2024,
                                "fp": "FY",
                                "form": "10-K",
                                "filed": "2025-02-01",
                            },
                            {
                                "start": "2025-01-01",
                                "end": "2025-03-31",
                                "val": 1,
                                "accn": "b",
                                "fy": 2025,
                                "fp": "Q1",
                                "form": "10-Q",
                                "filed": "2025-04-30",
                            },
                        ]
                    }
                },
                "SomethingElse": {
                    "units": {
                        "USD": [{"end": "2024-12-31", "val": 1, "accn": "c", "form": "10-K", "filed": "2025-02-01"}]
                    }
                },
            }
        }
    }
    rows = sec.fact_rows("TEST", payload)
    assert len(rows) == 1
    assert rows[0]["concept"] == "GrossProfit"
    assert rows[0]["filed"] == date(2025, 2, 1)


def test_latest_annual_filing_and_url():
    submissions = {
        "filings": {
            "recent": {
                "form": ["10-Q", "8-K", "10-K"],
                "accessionNumber": ["1", "2", "0000320193-25-000079"],
                "filingDate": ["2025-08-01", "2025-07-01", "2024-11-01"],
                "primaryDocument": ["q.htm", "k8.htm", "aapl-20240928.htm"],
            }
        }
    }
    filing = sec.latest_annual_filing(submissions)
    assert filing["filed"] == date(2024, 11, 1)
    assert sec.filing_url(320193, filing["accession"], filing["document"]) == (
        "https://www.sec.gov/Archives/edgar/data/320193/000032019325000079/aapl-20240928.htm"
    )


def test_price_rows_use_adjusted_close_and_skip_gaps():
    frame = pd.DataFrame(
        {
            "Open": [1.0, 2.0],
            "High": [1.0, 2.0],
            "Low": [1.0, 2.0],
            "Close": [10.0, None],
            "Adj Close": [9.5, None],
            "Volume": [100, 200],
        },
        index=pd.to_datetime(["2025-01-02", "2025-01-03"]),
    )
    rows = market.price_rows("TEST", frame)
    assert len(rows) == 1
    assert rows[0]["date"] == date(2025, 1, 2)
    assert rows[0]["adj_close"] == 9.5


def test_yfinance_news_rows_parse_utc_and_skip_untitled():
    items = [
        {
            "content": {
                "title": "Big news",
                "pubDate": "2025-06-01T13:41:24Z",
                "provider": {"displayName": "Reuters"},
                "canonicalUrl": {"url": "https://x"},
            }
        },
        {"content": {"title": "", "pubDate": "2025-06-01T13:41:24Z"}},
    ]
    rows = market.yfinance_news_rows("TEST", items)
    assert rows == [
        {
            "ticker": "TEST",
            "published_at": datetime(2025, 6, 1, 13, 41, 24),
            "headline": "Big news",
            "source": "Reuters",
            "url": "https://x",
            "provider": "yfinance",
        }
    ]


def test_finnhub_news_rows():
    rows = market.finnhub_news_rows("TEST", [{"headline": "H", "datetime": 1748785284, "source": "S", "url": "u"}])
    assert rows[0]["published_at"] == datetime(2025, 6, 1, 13, 41, 24)
    assert rows[0]["provider"] == "finnhub"


def _response(status: int, body=None) -> requests.Response:
    response = requests.Response()
    response.status_code = status
    response._content = b"{}" if body is None else body
    return response


def test_http_client_retries_then_succeeds(monkeypatch):
    monkeypatch.setattr("finsight.ingest.http.time.sleep", lambda _: None)
    session = MagicMock()
    session.headers = {}
    session.get.side_effect = [_response(503), requests.ConnectionError("reset"), _response(200, b'{"ok": true}')]
    client = HttpClient("test-agent", min_interval=0, session=session)
    assert client.get_json("https://example.test") == {"ok": True}
    assert session.get.call_count == 3
    assert session.headers["User-Agent"] == "test-agent"


def test_http_client_does_not_retry_client_errors(monkeypatch):
    monkeypatch.setattr("finsight.ingest.http.time.sleep", lambda _: None)
    session = MagicMock()
    session.headers = {}
    session.get.return_value = _response(404)
    client = HttpClient("test-agent", min_interval=0, session=session)
    with pytest.raises(requests.HTTPError):
        client.get("https://example.test")
    assert session.get.call_count == 1


def test_yahoo_search_news_rows_keep_tagged_stories_only():
    epoch = int(datetime(2026, 11, 27, 11, 0, 9, tzinfo=UTC).timestamp())
    items = [
        {
            "title": "Apple record",
            "publisher": "Reuters",
            "link": "https://a",
            "providerPublishTime": epoch,
            "relatedTickers": ["AAPL"],
        },
        {"title": "Other company", "providerPublishTime": epoch, "relatedTickers": ["MSFT"]},
        {"title": "Untagged", "providerPublishTime": epoch},
        {"title": "", "providerPublishTime": epoch},
        {"title": "No time"},
    ]
    rows = market.yahoo_search_news_rows("AAPL", items)
    assert [r["headline"] for r in rows] == ["Apple record", "Untagged"]
    assert rows[0] == {
        "ticker": "AAPL",
        "published_at": datetime(2026, 11, 27, 11, 0, 9),
        "headline": "Apple record",
        "source": "Reuters",
        "url": "https://a",
        "provider": "yfinance",
    }
