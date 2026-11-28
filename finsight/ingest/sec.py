"""SEC EDGAR: company metadata, XBRL facts and 10-K section text."""

import re
from datetime import UTC, date, datetime
from html.parser import HTMLParser

from finsight.fundamentals import CONCEPTS
from finsight.ingest.http import HttpClient

TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
SUBMISSIONS_URL = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
FACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
ARCHIVE_URL = "https://www.sec.gov/Archives/edgar/data/{cik}/{accession}/{document}"

FACT_FORMS = {"10-K", "10-K/A", "20-F", "20-F/A", "40-F"}

# Section headings in a 10-K. The end pattern is the next item after the section.
SECTIONS = {
    "Item 1A. Risk Factors": (r"item\s*1a\.?\s*[\-–—:]?\s*risk\s+factors", r"item\s*1b\.?|item\s*1c\.?|item\s*2\.?"),
    "Item 7. MD&A": (r"item\s*7\.?\s*[\-–—:]?\s*management", r"item\s*7a\.?|item\s*8\.?"),
}

CHUNK_CHARS = 1200
MAX_CHUNKS_PER_SECTION = 25


def ticker_map(client: HttpClient) -> dict[str, int]:
    data = client.get_json(TICKERS_URL)
    return {row["ticker"].upper(): int(row["cik_str"]) for row in data.values()}


def company_row(ticker: str, cik: int, submissions: dict) -> dict:
    sector = submissions.get("sicDescription") or ""
    name = submissions.get("name") or ticker
    exchanges = ", ".join(e for e in submissions.get("exchanges") or [] if e)
    description = (
        f"{name} files with the SEC under SIC code {submissions.get('sic', 'n/a')} ({sector or 'unclassified'})."
    )
    if exchanges:
        description += f" Listed on {exchanges}."
    return {
        "ticker": ticker,
        "cik": cik,
        "name": name,
        "sector": sector,
        "description": description,
        "updated_at": datetime.now(UTC).replace(tzinfo=None),
    }


def _date(value: str | None) -> date | None:
    return date.fromisoformat(value) if value else None


def fact_rows(ticker: str, companyfacts: dict) -> list[dict]:
    """Annual-report facts for the concepts the research agent needs."""
    rows = []
    gaap = companyfacts.get("facts", {}).get("us-gaap", {})
    for concept in CONCEPTS:
        for unit, items in gaap.get(concept, {}).get("units", {}).items():
            for item in items:
                if item.get("form") not in FACT_FORMS:
                    continue
                rows.append(
                    {
                        "ticker": ticker,
                        "concept": concept,
                        "unit": unit,
                        "start": _date(item.get("start")),
                        "end": _date(item["end"]),
                        "value": float(item["val"]),
                        "form": item["form"],
                        "fiscal_year": item.get("fy"),
                        "fiscal_period": item.get("fp"),
                        "filed": _date(item["filed"]),
                        "accession": item["accn"],
                    }
                )
    return rows


def latest_annual_filing(submissions: dict) -> dict | None:
    recent = submissions.get("filings", {}).get("recent", {})
    for index, form in enumerate(recent.get("form", [])):
        if form in ("10-K", "20-F"):
            return {
                "accession": recent["accessionNumber"][index],
                "form": form,
                "filed": date.fromisoformat(recent["filingDate"][index]),
                "document": recent["primaryDocument"][index],
            }
    return None


def filing_url(cik: int, accession: str, document: str) -> str:
    return ARCHIVE_URL.format(cik=cik, accession=accession.replace("-", ""), document=document)


class _TextExtractor(HTMLParser):
    BLOCK_TAGS = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "h5", "table"}
    SKIP_TAGS = {"script", "style", "ix:header"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP_TAGS:
            self.skip += 1
        if tag in self.BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in self.SKIP_TAGS and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _TextExtractor()
    parser.feed(html)
    text = "".join(parser.parts).replace("\xa0", " ")
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n", text).strip()


def extract_section(text: str, start_pattern: str, end_pattern: str) -> str:
    """Body text of a section. The table of contents also matches the heading,
    so keep the match followed by the longest span before the next item."""
    best = ""
    for match in re.finditer(rf"(?im)^\s*{start_pattern}", text):
        rest = text[match.end() :]
        end = re.search(rf"(?im)^\s*(?:{end_pattern})", rest)
        body = rest[: end.start()] if end else rest[:200_000]
        if len(body) > len(best):
            best = body
    return best.strip()


def chunk_text(text: str, size: int = CHUNK_CHARS, limit: int = MAX_CHUNKS_PER_SECTION) -> list[str]:
    """Split on paragraph boundaries into chunks of about ``size`` characters.
    Very short lines (page numbers, headers) are dropped."""
    chunks: list[str] = []
    current = ""
    for paragraph in text.split("\n"):
        paragraph = paragraph.strip()
        if len(paragraph) < 40:
            continue
        if current and len(current) + len(paragraph) > size:
            chunks.append(current)
            if len(chunks) >= limit:
                return chunks
            current = ""
        current = f"{current} {paragraph}".strip()
    if current and len(chunks) < limit:
        chunks.append(current)
    return chunks


def chunk_rows(ticker: str, filing: dict, url: str, text: str) -> list[dict]:
    rows = []
    for section, (start, end) in SECTIONS.items():
        for index, chunk in enumerate(chunk_text(extract_section(text, start, end))):
            rows.append(
                {
                    "ticker": ticker,
                    "accession": filing["accession"],
                    "form": filing["form"],
                    "filed": filing["filed"],
                    "section": section,
                    "chunk_index": index,
                    "text": chunk,
                    "url": url,
                }
            )
    return rows
