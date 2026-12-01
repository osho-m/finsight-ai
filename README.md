# FinSight AI

[![CI](https://github.com/osho-m/finsight-ai/actions/workflows/ci.yml/badge.svg)](https://github.com/osho-m/finsight-ai/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.11-3776AB)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![Live demo](https://img.shields.io/badge/live%20demo-Hugging%20Face-orange)](https://huggingface.co/spaces/oshom/finsight-ai)

FinSight AI rates a US large-cap stock BUY, HOLD or SELL. Four agents read the company's SEC filings, daily prices, recent headlines and 10-K text. The answer comes with the reasoning, cited filing passages, and a confidence figure calibrated on 14 years of backtested calls.

Every analysis can run as of a past date. It then sees only the filings, prices and news that were public on that day.

Live demo: [huggingface.co/spaces/oshom/finsight-ai](https://huggingface.co/spaces/oshom/finsight-ai). The first load after a restart takes a few minutes while it downloads price history.

![The analysis screen: the call written as a headline, the honest backtest note, the price chart, committee scores and cited 10-K passages](docs/images/analysis.png)

## What the backtest found

At each month-end from January 2012 to September 2026, the backtest scored the 10 watchlist companies with only that day's data. Each of the 1,770 calls was then judged on the stock's next 21 trading days against the watchlist average.

| Signal | Calls | Right | Mean excess return |
|---|---|---|---|
| BUY | 118 | 46.6% | −0.91% |
| HOLD | 1,367 | 59.0% | −0.01% |
| SELL | 285 | 51.2% | +0.42% |

The score has no edge on these stocks. Its rank correlation with next-month excess return is 0.009, and BUY calls trailed SELL calls by 1.3%.

![The Backtest tab: hit rate and excess return per signal, and calibrated versus heuristic confidence on held-out dates](docs/images/backtest.png)

The confidence figure used to say 65 to 72% for calls that came true about half the time. It is now fitted to those outcomes and says 50 to 59%. On held-out dates from April 2022 its Brier score is 0.259, against 0.280 for the old formula (lower is better).

## How a rating is made

```mermaid
flowchart LR
    Q[Ticker, question, as-of date] --> R[Research agent<br/>SEC XBRL]
    Q --> N[News agent<br/>headline sentiment]
    Q --> T[Quant agent<br/>price signals]
    Q --> F[Filing agent<br/>BM25 over 10-K]
    R & N & T & F --> C[Weighted composite]
    C --> S[BUY / HOLD / SELL]
    C --> K[Calibrated confidence]
    F -. optional LLM .-> G[Self-healing LLM gateway]
```

| Agent | Reads | Weight |
|---|---|---|
| Research | Revenue growth, gross margin, EPS growth, free-cash-flow margin and debt to equity from SEC XBRL filings | 35% |
| News | Headlines from the previous 30 days, labelled by an LLM or a finance word list, weighted toward the most recent | 20% |
| Quant | Momentum, volatility, RSI, the 20/50-day trend and drawdown over 180 trading days | 30% |
| Filing evidence | The three 10-K passages (Risk Factors, MD&A) that best match the question, ranked by BM25 | 15% |

The weighted composite maps to a signal: 72 and up is BUY, below 48 is SELL. Metrics a company does not report, such as a bank's gross margin, score neutral and are named in the reasoning.

With an LLM configured, the filing agent writes an answer that cites the passages as [1], [2] and [3]. Without one, or when the LLM fails, it quotes them instead. Answers that cite nothing, or cite a passage they were not given, are rejected. The intended setup routes LLM calls through the [self-healing LLM gateway](https://github.com/osho-m/self-healing-llm-gateway).

## Tech stack

Python, FastAPI, Streamlit, Plotly, SQLAlchemy, PostgreSQL, SQLite, BM25 retrieval, isotonic calibration, Prometheus, Docker Compose, GitHub Actions, Hugging Face Spaces.

## Data

- Fundamentals and company profiles come from SEC EDGAR. A restated figure only counts from the day the restatement was filed.
- 10-K text: Item 1A and Item 7 of the latest annual report, in chunks of about 1,200 characters.
- Prices come from Yahoo Finance, with splits and dividends stored separately. A read adjusts prices only for events known on the analysis date, so a later split cannot change a past analysis.
- News comes from Finnhub when `FINNHUB_API_KEY` is set, and from Yahoo Finance otherwise.

The SEC tables ship in `data/snapshot/` (see [DATASET_CARD.md](DATASET_CARD.md)) because SEC data is public domain. Yahoo and Finnhub data may not be redistributed, so the app downloads prices and news on startup for any company whose data is more than 4 days old. Set `FINSIGHT_FETCH_MARKET_DATA=0` to skip that.

The watchlist is AAPL, MSFT, NVDA, AMZN, JPM, JNJ, CVX, WMT, CAT and TSLA.

## Run it

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
streamlit run app.py          # the UI
uvicorn api:app --reload      # the API, with interactive docs at /docs
```

Or run Postgres, the API and the UI together:

```bash
docker compose up --build
```

[DEPLOYMENT.md](DEPLOYMENT.md) covers the Hugging Face Space, Render and settings to change before exposing the API.

Other commands:

```bash
python -m finsight.backtest --start 2012-01-01   # rerun the backtest, rewrite data/calibration.json
python -m finsight.ingest -v                     # refresh SEC data (set SEC_USER_AGENT first)
pytest -q
```

## API

| Endpoint | Key needed | Returns |
|---|---|---|
| `GET /` | no | Health, auth mode, calibration status |
| `GET /metrics` | no | Prometheus metrics |
| `GET /companies` | yes | The watchlist |
| `POST /analyze` | yes | Signal, confidence, agent scores, reasoning, cited sources |
| `GET /backtest` | yes | The backtest report |

With `FINSIGHT_API_URL` set to wherever the API runs:

```bash
curl -X POST "$FINSIGHT_API_URL/analyze" \
  -H "Content-Type: application/json" \
  -H "X-API-Key: $FINSIGHT_API_KEY" \
  -d "{\"ticker\":\"AAPL\",\"question\":\"What are the main supply chain risks?\",\"as_of\":\"2026-06-30\"}"
```

`confidence_method` says whether `confidence` came from the backtest (`calibrated`) or the old formula (`heuristic`). The calibrated figure is only used when the analysis date is after every outcome the fit saw, so a past-dated analysis never learns from its own future. `generation` and `degraded` say whether an LLM wrote the text and why it fell back if it did not.

Keys are off by default. Set `FINSIGHT_API_KEYS` to a comma-separated list to require `X-API-Key`. Each key, or each IP when keys are off, gets `FINSIGHT_RATE_LIMIT_PER_MIN` requests a minute (default 60), and requests over the limit get 429 with `Retry-After`. Every response carries an `X-Request-ID` that also appears in the access log.

## Settings

| Variable | Effect |
|---|---|
| `DATABASE_URL` | Postgres URL (`postgresql+psycopg://...`). Defaults to SQLite in `data/`. |
| `FINSIGHT_API_KEYS` | Comma-separated API keys. Unset means the API is open. |
| `FINSIGHT_RATE_LIMIT_PER_MIN` | Requests per minute per key or IP. Default 60. |
| `FINSIGHT_LLM_BASE_URL`, `FINSIGHT_LLM_API_KEY`, `FINSIGHT_LLM_MODEL` | Any OpenAI-compatible endpoint. `OPENAI_API_KEY` alone also works. |
| `FINSIGHT_LLM_SPACE`, `HF_TOKEN` | Use the [self-healing gateway's Space](https://huggingface.co/spaces/oshom/self-healing-llm-gateway) as the LLM: real open-source models, no API key. The live demo runs this way. |
| `FINSIGHT_FETCH_MARKET_DATA` | `0` skips the startup price and news download. |
| `FINNHUB_API_KEY` | Use Finnhub for news. |
| `SEC_USER_AGENT` | Name and email that SEC asks automated clients to send. |

## Tests and CI

The tests use a small hand-built database and never touch the network. CI runs them on SQLite and on Postgres 16. It also builds the Docker image, starts the compose stack with an API key, and checks health, auth and metrics.

## Limitations

- The backtest covers 10 large caps that exist today, so it has survivorship bias. It also holds the news and filing scores at neutral, because there is no historical news.
- Weights and thresholds are hand-set. The backtest measures them but does not tune them.
- Only the latest 10-K is stored, so an analysis dated before it has no filing passages.
- Without Finnhub, Yahoo search returns up to 50 stories per ticker, reaching back only a few days, so longer news history builds up across runs.
- `yfinance` scrapes Yahoo and is not licensed for commercial use.
- Retrieval matches keywords, so a question worded differently from the filing can miss the right passage.
- The rate limiter counts per process, so each API replica has its own limit.

This project is for education and portfolio demonstration only. It is not financial advice.

## License

Code is [MIT](LICENSE). SEC data in `data/snapshot/` is public domain; see [DATASET_CARD.md](DATASET_CARD.md).
