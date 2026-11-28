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

FinSight AI rates a company BUY, HOLD or SELL from four agents. They read its SEC filings, daily prices, recent headlines and 10-K text. Each rating comes with the reasoning, cited filing passages, and a confidence figure calibrated on 14 years of backtested calls.

You can run any analysis as of a past date. It then sees only the filings, prices and news that were public on that day. There is a Streamlit app for people and a FastAPI service for programs.

## What the backtest found

At every month-end from January 2012 to September 2026, the backtest scored the 10 watchlist companies using only data from that day. That gives 1,770 calls. Each call was then judged on the stock's return over the next 21 trading days against the watchlist average.

| Signal | Calls | Right | Mean excess return |
|---|---|---|---|
| BUY | 118 | 46.6% | −0.91% |
| HOLD | 1,367 | 59.0% | −0.01% |
| SELL | 285 | 51.2% | +0.42% |

The composite score has no edge on this universe. Its rank correlation with next-month excess return is 0.009, and BUY calls trailed SELL calls by 1.3% a month.

The old confidence figure claimed 65 to 72% for calls that came true about half the time. Calibrated confidence now reports 50 to 59% for the same calls. On held-out dates from April 2022 its Brier score is 0.259, against 0.280 for the old heuristic (lower is better).

## Data

| Input | Source | Table |
|---|---|---|
| Fundamentals | SEC EDGAR XBRL `companyfacts` API | `facts` (raw annual-report facts) |
| Company profile | SEC EDGAR `submissions` API | `companies` |
| Filing text | Latest 10-K, Item 1A (Risk Factors) and Item 7 (MD&A) | `filing_chunks` (about 1,200 characters each) |
| Daily prices | Yahoo Finance via `yfinance`, full history | `prices_daily` |
| Splits and dividends | Yahoo Finance via `yfinance` | `corporate_actions` |
| News | Finnhub when `FINNHUB_API_KEY` is set, otherwise Yahoo Finance | `news` |

The default watchlist is AAPL, MSFT, NVDA, AMZN, JPM, JNJ, CVX, WMT, CAT and TSLA.

The analysis date defaults to the latest trading day in the database. Fundamentals are computed at request time from facts filed on or before that date, and a restated figure only counts from the date of the restatement. Stored closes carry Yahoo's split adjustment as of the download. The read undoes any split after the analysis date and back-adjusts only for dividends already paid, so a later split or dividend cannot change a past analysis. News and filing passages are filtered by date the same way.

When a company does not report a metric, the agent scores it neutral and says so in the reasoning. Banks, for example, report no gross margin, and free cash flow does not mean the same thing for a lender.

`data/snapshot/*.csv` holds the SEC tables (companies, facts and filing passages), described in [DATASET_CARD.md](DATASET_CARD.md). SEC data is public domain. Prices and news stay out of the repo because Yahoo and Finnhub do not allow redistribution. On startup the app:

1. fills an empty database from the snapshot;
2. fetches prices and news for any company whose newest price is missing or more than 4 days old.

This runs once per process, and requests only read the database. If the fetch fails, the app keeps the older data, and a ticker without enough prices returns 422. Set `FINSIGHT_FETCH_MARKET_DATA=0` to skip the fetch.

## Agents

1. The Research agent scores revenue growth, gross margin, EPS growth, free-cash-flow margin and debt to equity from the latest annual report. For banks and insurers it skips the last two.
2. The News agent labels each headline from the 30 days before the analysis date as positive, negative or neutral, then takes a recency-weighted average with a one-week half-life. Labels come from the LLM when one is configured, and otherwise from a finance word list that handles negation.
3. The Quant agent computes momentum, realized volatility, RSI, the SMA 20/50 trend and maximum drawdown over the last 180 trading days.
4. The RAG agent ranks 10-K passages against the question with BM25 and returns the top three as numbered sources. Its score is the share of the question's terms the passages cover. With an LLM configured, it writes an answer that cites the passages as [1], [2] and [3].
5. The orchestrator weights the four scores 35/20/30/15 into a composite, maps it to a signal, and adds confidence, risk flags and the data dates behind the answer.

## Calibrated confidence

```bash
python -m finsight.backtest --start 2012-01-01
```

The backtest holds the news and filing scores at a neutral 50. The database has no historical news, and the filing score depends on the question. A call is right when:

- BUY: the stock beats the watchlist average over the next 21 trading days;
- SELL: it lags the average;
- HOLD: it stays within ±5% of the average.

The run writes `data/calibration.json`. The file holds the hit rates, the rank correlation, and an isotonic curve of the chance a stock beats the average at each composite score. Each step of the curve is pulled toward 50% by 20 pseudo-observations, so a score seen only a few times cannot claim certainty.

`/analyze` returns that curve's estimate as `confidence` with `confidence_method: "calibrated"`. It does this only when the analysis date falls on or after the last outcome the fit used, and only for a report fitted on the 21-day horizon. Any other date gets the old hand-set formula and `"heuristic"`, so a past-dated analysis never sees outcomes from its own future.

The report also tests itself. It fits on the first 70% of dates, keeping only calls whose outcome, and every peer's outcome, ended before the split. It then compares Brier scores and reliability for both methods on the remaining 30%. `GET /backtest` and the Backtest tab show the results.

## LLM and failure handling

The LLM is optional, and every LLM output has a deterministic fallback. FinSight talks to any OpenAI-compatible endpoint. The intended setup puts the [self-healing LLM gateway](https://github.com/osho-m/self-healing-llm-gateway) in front of the models, for multi-provider failover, retries, circuit breakers, rate limits and budgets.

| Failure | What FinSight does |
|---|---|
| No LLM configured | Quotes the passages and uses the word list. `degraded` stays `false`, because this is by design. |
| Timeout or connection error | Waits 20 seconds, retries once, then falls back. `degraded` is `true`, and `generation` gives the reason. |
| Endpoint keeps failing | After 3 failures in a row, an in-process circuit breaker stops calling it for 60 seconds, then lets one probe through. |
| Answer is unusable | Rejects answers that are too short, cite nothing, or cite a passage it was not given, and quotes the passages instead. |
| Sentiment reply cannot be parsed | Uses the word list for that request. |

Each response has a `generation` block for the answer and for news sentiment. It records whether an LLM ran, which model and provider answered, whether the gateway failed over, the latency, and why the fallback was used.

To run it locally with the gateway and Ollama:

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

## Run locally

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
streamlit run app.py
```

The first start loads the snapshot and fetches prices and news. Open http://localhost:8501.

### Full stack with Docker Compose

```bash
docker compose up --build
```

This starts Postgres, the API on http://localhost:8000 and the UI on http://localhost:8501. The API loads the snapshot into Postgres on its first start, and the UI waits for the API's health check before it starts. Environment variables pass through from your shell, including `FINSIGHT_API_KEYS`, the LLM settings and `FINSIGHT_FETCH_MARKET_DATA`.

### Refresh the data

```bash
set SEC_USER_AGENT=Your Name your@email.com
python -m finsight.ingest -v
```

- `--tickers AAPL,MSFT` ingests only those tickers. The default is `FINSIGHT_WATCHLIST`, or the list above.
- `--sources prices,news` runs only some sources: `sec`, `filings`, `prices`, `news`.
- `--export-snapshot` rewrites the SEC tables in `data/snapshot/` afterwards.

SEC asks automated clients to send a `User-Agent` with a name and contact email and to stay under 10 requests a second. The client throttles itself and retries 429 and 5xx responses with backoff. One failed ticker or source does not stop the rest; the command lists the failures and exits non-zero.

A price refresh replaces a ticker's prices and corporate actions together in one transaction, so every stored close shares one split basis. If either download fails or comes back empty, the stored data stays as it was.

## API

```bash
uvicorn api:app --reload
```

Interactive docs are at http://localhost:8000/docs.

```bash
curl -X POST http://localhost:8000/analyze \
  -H "Content-Type: application/json" \
  -H "X-API-Key: $FINSIGHT_API_KEY" \
  -d "{\"ticker\":\"AAPL\",\"question\":\"What are the main supply chain risks?\",\"as_of\":\"2026-06-30\"}"
```

| Endpoint | Auth | Returns |
|---|---|---|
| `GET /` | open | Health: company count, latest price date, auth mode, calibration status |
| `GET /metrics` | open | Prometheus metrics |
| `GET /companies` | key | The watchlist |
| `POST /analyze` | key | Signal, confidence, agent scores, reasoning, cited sources |
| `GET /backtest` | key | The latest backtest report, or 404 before the first run |

An analysis response includes:

- `sources`: citation number, form, filing date, section, EDGAR URL, excerpt and BM25 relevance;
- `data_as_of`: fiscal year end, latest price date, filing date and headline count;
- `generation` and `degraded`: how the answer and the sentiment were produced;
- `confidence_method`: `calibrated` or `heuristic`.

An unknown ticker returns 404. A future date, or a date with too little price history, returns 422.

### Auth, rate limits and metrics

Set `FINSIGHT_API_KEYS` to a comma-separated list of keys, and clients must send one as `X-API-Key`. Without it the API runs open, which suits the public demo; `GET /` reports which mode is on. Keys are compared in constant time and never logged. Logs and metrics use the first 8 hex characters of the key's SHA-256 instead.

Each key, or each client IP when auth is off, gets `FINSIGHT_RATE_LIMIT_PER_MIN` requests a minute (default 60) from a token bucket. Requests over the limit get 429 with `Retry-After`.

Every response carries an `X-Request-ID`, taken from the request or generated, and the access log line uses the same ID. `/metrics` exports request counts and latency by route template, analyses by signal and confidence method, confidence values, and how often each output fell back from the LLM.

### Tests

```bash
pytest -q
```

The tests use a small hand-built database and never touch the network. CI runs them on Python 3.11 against SQLite and again against Postgres 16. It also builds the Docker image, starts the compose stack with an API key set, and smoke-tests health, auth and metrics.

## Deploy

Hugging Face Spaces: create a Docker Space and push the repo. The app starts from the SEC snapshot and fetches prices and news on startup, so it needs network access but no secrets. Add `OPENAI_API_KEY` as a Space secret for generated RAG answers.

Render or Railway, API only:

```bash
uvicorn api:app --host 0.0.0.0 --port $PORT
```

Set `DATABASE_URL` to a Postgres URL (`postgresql+psycopg://...`) to keep data across restarts, and `FINSIGHT_API_KEYS` before exposing the API.

## Limitations

- Only the latest 10-K is stored, so an analysis dated before that filing has no RAG passages.
- Yahoo returns about 10 recent stories per ticker, so news history builds up only across ingestion runs. Finnhub gives a full 30-day window.
- `yfinance` scrapes Yahoo and is not licensed for commercial use. Anything past a demo needs a licensed feed such as Polygon or Tiingo.
- Scoring weights and signal thresholds are hand-set. The backtest measures them and calibrates confidence but does not tune them, and it shows they have no edge.
- The backtest covers 10 large caps that exist today, so it has survivorship bias. It also holds news and filing scores neutral, while the live composite includes them.
- Retrieval is BM25 over keywords, so a question worded differently from the filing can miss relevant passages.
- The word-list sentiment misses context such as sarcasm or "less bad than expected". The LLM classifier catches more, but small local models still make mistakes.
- The rate limiter lives in process memory, so each API replica counts separately.

## Disclaimer

This project is for education and portfolio demonstration only. It is not financial advice.
