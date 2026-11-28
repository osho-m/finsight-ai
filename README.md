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
2. **News Agent** labels each headline from the 30 days before the analysis date as positive, negative or neutral, then takes a recency-weighted average (one-week half-life). Labels come from the LLM when one is configured, otherwise from a finance word list with negation handling.
3. **Quant Agent** computes momentum, realized volatility, RSI, SMA 20/50 trend and max drawdown over the last 180 trading days.
4. **RAG Agent** ranks 10-K passages against the question with BM25 and returns the top three as numbered sources. Its score is how much of the question the passages cover, not a fixed number. With an LLM configured, it writes an answer that cites the passages as [1], [2], [3].
5. **Orchestrator** combines the four scores into a signal, a confidence score, risk flags, and an explanation with data-freshness dates. Confidence is calibrated on the backtest when one covers the analysis date (see below).

## Backtest and Calibrated Confidence

```bash
python -m finsight.backtest --start 2012-01-01
```

At every month-end since 2012, the Research and Quant agents score each watchlist company using only data available that day. Fundamentals come from filings already published, and prices are adjusted only for splits and dividends already known. Each call is then checked against the stock's return over the next 21 trading days, minus the equal-weight watchlist average over the same window:

- BUY is right when the stock beats the average.
- SELL is right when it lags.
- HOLD is right when it stays within ±5%.

News and filing-evidence scores are held at a neutral 50, because there is no historical news and the filing score depends on the question.

The run writes `data/calibration.json`. It holds signal hit rates, the BUY-minus-SELL excess return, the mean rank IC, and an isotonic curve of P(beats the average | composite score). Each block of that curve is shrunk toward 50%.

The API returns that curve's estimate as `confidence`, with `confidence_method: "calibrated"`. This only happens when the analysis date falls on or after the last outcome the fit used. Earlier dates get the hand-set heuristic and `"heuristic"`, so a past-dated analysis never sees outcomes from its own future.

The report also checks itself out of sample. It fits on the first 70% of dates, using only outcomes known before the split, then compares Brier scores and reliability bins for the calibrated and heuristic confidence on the remaining 30%. See `GET /backtest` or the Backtest tab.

## LLM and Failure Handling

The LLM is optional, and every LLM output has a deterministic fallback. FinSight talks to any OpenAI-compatible endpoint. The intended setup is the [self-healing LLM gateway](https://github.com/osho-m/self-healing-llm-gateway), which adds multi-provider failover, retries, circuit breakers, rate limits and budgets in front of the models.

| Failure | What FinSight does |
|---|---|
| No LLM configured | Quotes the passages and uses the word list. `degraded` stays `false`, because this is by design. |
| Timeout or connection error | 20-second timeout and one retry, then the deterministic fallback. `degraded: true`, with the reason in `generation`. |
| Endpoint keeps failing | After 3 failures in a row an in-process circuit breaker stops calling it for 60 seconds, then lets one probe through. |
| Answer is unusable | Answers that are too short, have no citations, or cite a passage that was not provided are rejected and replaced with the quoted passages. |
| Sentiment reply cannot be parsed | Falls back to the word list for that request. |

Each response has a `generation` block for the answer and for news sentiment. It shows whether an LLM was used, which model and provider answered, whether the gateway failed over, the latency, and the reason when the fallback was used.

Run it locally with the gateway and Ollama:

```bash
ollama pull qwen2.5:0.5b
# in the self-healing-llm-gateway checkout:
GATEWAY_POLICY_PATH=/path/to/finsight-ai/deploy/gateway-policy.yml python -m uvicorn app.main:app_factory --factory --port 8800
# in finsight-ai:
set FINSIGHT_LLM_BASE_URL=http://127.0.0.1:8800/v1
set FINSIGHT_LLM_API_KEY=finsight-local-key
set FINSIGHT_LLM_MODEL=balanced
streamlit run app.py
```

## Tech Stack

Python, FastAPI, Streamlit, OpenAI-compatible LLM client, SQLAlchemy (SQLite by default; Postgres via `DATABASE_URL` is supported in code but not yet tested in CI), Pandas, NumPy, Pydantic, Plotly, `requests`, `yfinance`, and the optional OpenAI API.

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

- `sources`: citation number, form, filing date, section, EDGAR URL, excerpt and BM25 relevance.
- `data_as_of`: fiscal year end, latest price date, filing date and headline count.
- `generation` and `degraded`: how the answer and the sentiment were produced (see above).
- `confidence_method`: `calibrated` or `heuristic` (see Backtest).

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
- Scoring weights and signal thresholds are still hand-set. The backtest measures them and calibrates confidence, but it does not tune them.
- The backtest covers 10 large-cap stocks and holds news and filing scores neutral. The live composite includes both, so calibrated confidence assumes they do not change how well the score ranks stocks.
- The watchlist is today's list of companies, so the backtest has survivorship bias.
- Retrieval is BM25 over keywords, so a question phrased differently from the filing can miss relevant passages. Embedding search is a planned upgrade.
- The word-list sentiment misses context such as sarcasm or "less bad than expected". The LLM classifier handles more cases, but small local models make mistakes.

## Disclaimer

This project is for education and portfolio demonstration only. It is not financial advice.
