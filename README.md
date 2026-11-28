---
title: FinSight AI
emoji: chart_with_upwards_trend
colorFrom: blue
colorTo: green
sdk: docker
app_file: app.py
app_port: 8501
pinned: false
---

# FinSight AI

Multi-agent financial intelligence platform that analyzes SEC fundamentals, market prices, news headlines, and 10-K filings to generate explainable BUY / HOLD / SELL signals.

It has a Streamlit app, a FastAPI serving layer, retrieval over real 10-K text with citations, and a point-in-time data layer: every analysis can be run "as of" a past date and only sees the filings, prices and news that were public on that date.

## Data

| Agent input | Source | Stored as |
|---|---|---|
| Fundamentals | SEC EDGAR XBRL `companyfacts` API | raw annual-report facts (`facts`) |
| Company profile | SEC EDGAR `submissions` API | `companies` |
| Filing text for RAG | Latest 10-K from EDGAR, Item 1A (Risk Factors) and Item 7 (MD&A) | ~1,200-character chunks (`filing_chunks`) |
| Daily prices | Yahoo Finance via `yfinance` (2 years, split- and dividend-adjusted) | `prices_daily` |
| News | Finnhub company news when `FINNHUB_API_KEY` is set, otherwise Yahoo Finance | `news` |

The default watchlist is AAPL, MSFT, NVDA, AMZN, JPM, JNJ, CVX, WMT, CAT and TSLA.

**Point-in-time reads.** The analysis date defaults to the latest trading day in the database. Fundamentals are computed at request time from facts filed on or before the analysis date. If a figure was restated, the restatement only counts from its filing date. Prices, news and filing passages are filtered the same way, so a past-date analysis has no lookahead.

**Missing data is not guessed.** If a company does not report a metric (banks have no gross margin, and free cash flow is not meaningful for lenders), the agent scores it neutral and says so in the reasoning.

**Snapshot and startup.** `data/snapshot/*.csv` is a committed text export of the SEC tables (companies, facts and filing passages), described in [DATASET_CARD.md](DATASET_CARD.md). SEC data is public domain. Prices and news are not committed, because Yahoo and Finnhub do not allow redistribution. On startup the app:

1. fills an empty database from the snapshot;
2. fetches prices and news for any company whose newest price is missing or more than 4 days old (about 6 seconds for the watchlist).

This happens once per process. Requests only read the database and never call SEC or Yahoo. If the fetch fails, the app keeps any older data and reports a ticker without enough prices as a 422. Set `FINSIGHT_FETCH_MARKET_DATA=0` to turn the fetch off.

## Agent System

1. **Research Agent** scores revenue growth, gross margin, EPS growth, free-cash-flow margin and debt to equity from the latest annual report. For banks and insurers it skips free cash flow and debt to equity, which do not read the same way for lenders.
2. **News Agent** scores headlines from the 30 days before the analysis date.
3. **Quant Agent** computes momentum, realized volatility, RSI, SMA 20/50 trend and max drawdown over the last 180 trading days.
4. **RAG Agent** retrieves the 10-K passages most relevant to the question (TF-IDF) and returns them as cited sources. With `OPENAI_API_KEY` set, it writes an answer grounded in those passages.
5. **Orchestrator** combines the four scores into a signal, a confidence score, risk flags, and an explanation with data-freshness dates.

## Tech Stack

Python, FastAPI, Streamlit, SQLAlchemy (SQLite by default; Postgres via `DATABASE_URL` is supported in code but not yet tested in CI), Pandas, NumPy, Pydantic, Plotly, `requests`, `yfinance`, and the optional OpenAI API.

## Run Locally

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
streamlit run app.py
```

On first start the app loads the committed snapshot and fetches prices and news. Open http://localhost:8501.

### Refresh the data

```bash
set SEC_USER_AGENT=Your Name your@email.com
python -m finsight.ingest -v
```

Options:

- `--tickers AAPL,MSFT` ingests specific tickers (default: `FINSIGHT_WATCHLIST` or the list above).
- `--sources prices,news` runs only some sources (`sec`, `filings`, `prices`, `news`).
- `--export-snapshot` rewrites the SEC tables in `data/snapshot/` after ingesting.

SEC asks automated clients to send a `User-Agent` with a name and contact email and to stay under 10 requests a second. The client throttles itself and retries 429 and 5xx responses with backoff. A failure for one ticker or source does not stop the others; failures are listed at the end and the command exits non-zero.

### API

```bash
uvicorn api:app --reload
```

API docs: http://localhost:8000/docs

```bash
curl -X POST http://localhost:8000/analyze \
  -H "Content-Type: application/json" \
  -d "{\"ticker\":\"AAPL\",\"question\":\"What are the main supply chain risks?\",\"as_of\":\"2026-06-30\"}"
```

The response includes:

- `sources`: form, filing date, section, EDGAR URL and excerpt.
- `data_as_of`: fiscal year end, latest price date, filing date and headline count.

Unknown tickers return 404. A date with too little price history, or a future date, returns 422.

### Tests

```bash
pytest -q
```

The tests use a small hand-built database and never touch the network. CI runs them on Python 3.11.

## Deploy

### Hugging Face Spaces

Create a Docker Space and push the repo. The app starts from the committed SEC snapshot and fetches prices and news on startup, so it needs network access but no secrets. For generated RAG answers, add `OPENAI_API_KEY` as a Space secret.

### Render / Railway API

```bash
uvicorn api:app --host 0.0.0.0 --port $PORT
```

## Limitations

- Only the latest 10-K is stored, so an analysis dated before that filing has no RAG passages.
- Yahoo Finance returns about 10 recent stories per ticker, so news history only builds up across ingestion runs. Use Finnhub for a 30-day window.
- `yfinance` scrapes Yahoo and is not licensed for commercial use. Swap in a licensed price feed (Polygon, Tiingo) for anything beyond a demo.
- Prices use Yahoo's adjusted close as of the last ingest, so a split or dividend after the analysis date can still change past price inputs. Point-in-time corporate-action factors are a planned upgrade.
- Scoring weights and thresholds are hand-set and have not been backtested yet.

## Disclaimer

This project is for education and portfolio demonstration only. It is not financial advice.
