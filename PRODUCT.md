# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Recruiters and interviewers who open the live Hugging Face Space from a resume link. They give it under a minute and need to grasp what the system does, that it works on real data, and how carefully it was engineered. Secondary: engineers reviewing the repo who click through to check the evidence.

## Product Purpose

FinSight AI rates a US large-cap stock BUY, HOLD or SELL from SEC filings, daily prices, recent headlines and 10-K text, using four agents whose scores combine into one call. It shows the reasoning, cited filing passages, and a confidence figure calibrated on a 14-year backtest. Success: a visitor leaves knowing it is a point-in-time, evidence-cited, honestly evaluated system, not a stock-tip toy.

## Positioning

Every analysis can run as of a past date and sees only what was public that day, and the project publishes its own negative result: the backtest shows the signal has no edge, and confidence is calibrated to say so.

## Operating Context

- Streamlit app (`app.py`) served on a Hugging Face Docker Space; the same image runs a FastAPI API.
- Watchlist of 10 companies: AAPL, MSFT, NVDA, AMZN, JPM, JNJ, CVX, WMT, CAT, TSLA.
- First load after a Space restart takes minutes while price history downloads.

## Capabilities and Constraints

- UI stays in Streamlit: redesign through theme config, custom CSS and HTML blocks; Streamlit widgets and layout primitives limit composition.
- Sidebar inputs: company, research question, analysis date (point-in-time). Outputs: signal, calibrated confidence, composite score, price chart with SMA 20/50, agent score table, executive summary, data freshness, tabs for reasoning, risk flags, grounded answer, backtest, API payload.
- LLM is optional; without one, the grounded answer quotes passages.

## Brand Commitments

- Name: FinSight AI.
- Must keep: honest backtest framing (the signal has no edge; calibrated confidence prominent), numbered 10-K citations with the grounded answer, the point-in-time date control front and center, and the not-financial-advice note.

## Evidence on Hand

- Backtest: 1,770 month-end calls, Jan 2012 to Sep 2026; rank IC 0.009; BUY minus SELL -1.3%; Brier 0.259 calibrated vs 0.280 heuristic (`data/calibration.json`).
- SEC snapshot in `data/snapshot/`. No users, testimonials or performance claims exist; none may be invented.

## Product Principles

- Show evidence before verdicts: every call traces to filings, prices or headlines.
- Honesty is the feature: never present the signal as predictive.
- Time is a first-class input: the as-of date governs everything on screen.
- A visitor must understand the system in one screen.
