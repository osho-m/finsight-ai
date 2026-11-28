# FinSight AI SEC Fundamentals and 10-K Text Dataset

Annual-report financial facts and 10-K section text for ten large US companies, taken from SEC EDGAR. It is the committed snapshot that the FinSight AI app loads on startup.

Companies: AAPL, AMZN, CAT, CVX, JNJ, JPM, MSFT, NVDA, TSLA, WMT.

## Files

All files are in `data/snapshot/`.

### `companies.csv`

One row per company.

| Column | Meaning |
|---|---|
| `ticker` | Exchange ticker |
| `cik` | SEC Central Index Key |
| `name` | Registrant name as filed with the SEC |
| `sector` | SEC Standard Industrial Classification description |
| `description` | Short generated profile (name, SIC code, exchange) |

### `facts.csv`

XBRL facts from annual reports (10-K, 10-K/A, 20-F, 40-F), filed from 2009 onward. Only the 18 US-GAAP concepts that FinSight uses are kept: revenue, gross profit, cost of revenue, diluted and basic EPS, stockholders' equity, long-term debt, operating cash flow and capital expenditure.

| Column | Meaning |
|---|---|
| `concept` | US-GAAP XBRL concept name, such as `GrossProfit` |
| `unit` | `USD` or `USD/shares` |
| `start`, `end` | Reporting period. `start` is empty for balance-sheet (point-in-time) values |
| `value` | Reported value |
| `form` | Filing form |
| `fiscal_year`, `fiscal_period` | Fiscal labels from the filing |
| `filed` | Date the filing was made public |
| `accession` | EDGAR accession number of the filing |

The same period appears once per filing that reported it. Each 10-K repeats prior years, and an amendment can restate them. To get the figures as they were known on a past date, keep rows with `filed` on or before that date and take the latest `filed` for each period. That is what `finsight/fundamentals.py` does.

### `filing_chunks.csv`

Text of Item 1A (Risk Factors) and Item 7 (Management's Discussion and Analysis) from each company's latest 10-K, split into passages of about 1,200 characters. At most 25 passages are kept per section.

| Column | Meaning |
|---|---|
| `accession`, `form`, `filed`, `url` | Source filing and its EDGAR URL |
| `section` | `Item 1A. Risk Factors` or `Item 7. MD&A` |
| `chunk_index` | Position of the passage within the section |
| `text` | Passage text |

## Source and License

All data comes from SEC EDGAR (the `companyfacts` and `submissions` APIs and the filing archive). EDGAR filings are public records of the US government. This compilation is released under CC0-1.0.

The dataset does not include market prices or news headlines. Their sources (Yahoo Finance, Finnhub) do not allow redistribution. FinSight fetches them at runtime instead.

## Rebuild

```bash
set SEC_USER_AGENT=Your Name your@email.com
python -m finsight.ingest --export-snapshot
```

## Limitations

- XBRL tagging varies between companies and over time. A company can switch concepts, as Apple did when it stopped using `Revenues` in 2018. Some metrics are missing for some companies, such as gross margin for banks.
- Section text is pulled from HTML with pattern matching. Headings that are formatted unusually can be missed: JPMorgan's MD&A, for example, sits mostly in an exhibit.
- Only the latest 10-K's text is included.

## Important Note

This dataset is for education and research. It is not investment advice.
