from datetime import date

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from finsight import calibration
from finsight.agents import run_investment_committee
from finsight.quant import InsufficientDataError, get_price_frame
from finsight.store import get_company, latest_price_date, list_companies

st.set_page_config(
    page_title="FinSight AI",
    page_icon=":chart_with_upwards_trend:",
    layout="wide",
)


def signal_color(signal: str) -> str:
    return {"BUY": "#15803d", "HOLD": "#a16207", "SELL": "#b91c1c"}.get(signal, "#334155")


def price_chart(ticker: str, as_of: date) -> go.Figure:
    prices = get_price_frame(ticker, as_of)
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=prices["date"],
            y=prices["close"],
            mode="lines",
            name="Close",
            line={"color": "#2563eb", "width": 2},
        )
    )
    fig.add_trace(
        go.Scatter(
            x=prices["date"],
            y=prices["sma_20"],
            mode="lines",
            name="SMA 20",
            line={"color": "#f97316", "width": 1.5},
        )
    )
    fig.add_trace(
        go.Scatter(
            x=prices["date"],
            y=prices["sma_50"],
            mode="lines",
            name="SMA 50",
            line={"color": "#64748b", "width": 1.5},
        )
    )
    fig.update_layout(
        height=360,
        margin={"l": 20, "r": 20, "t": 20, "b": 20},
        legend={"orientation": "h", "y": 1.05},
        xaxis_title="Date",
        yaxis_title="Adjusted close (USD)",
    )
    return fig


st.title("FinSight AI")
st.caption("Multi-agent financial intelligence on SEC EDGAR filings, daily market prices and news.")

companies = list_companies()
tickers = [company.ticker for company in companies]

with st.sidebar:
    st.header("Analysis")
    ticker = st.selectbox("Company", tickers, index=0)
    question = st.text_area(
        "Research question",
        value="What are the main upside and downside risks for this company?",
        height=120,
        max_chars=500,
    )
    as_of = st.date_input(
        "Analysis date",
        value=latest_price_date() or date.today(),
        max_value=date.today(),
        help="Point-in-time: only filings, prices and news available on this date are used.",
    )
    run_button = st.button("Run Agent Committee", type="primary", use_container_width=True)

company = get_company(ticker)

run_key = (ticker, as_of)
if run_button or "last_result" not in st.session_state or st.session_state.get("last_key") != run_key:
    try:
        st.session_state["last_result"] = run_investment_committee(ticker, question, as_of)
    except InsufficientDataError as exc:
        st.error(str(exc))
        st.stop()
    st.session_state["last_key"] = run_key

result = st.session_state["last_result"]

left, right = st.columns([1, 2])

with left:
    st.subheader(f"{company.name} ({company.ticker})")
    st.write(company.description)
    st.metric("Final Signal", result.signal)
    st.metric(
        "Confidence",
        f"{result.confidence}%",
        help="Calibrated on the backtest"
        if result.confidence_method == "calibrated"
        else "Heuristic: no backtest calibration covers this date",
    )
    st.caption(f"Confidence method: {result.confidence_method}")
    st.metric("Composite Score", f"{result.composite_score}/100")
    st.markdown(
        f"<div style='height:8px;background:{signal_color(result.signal)};border-radius:4px'></div>",
        unsafe_allow_html=True,
    )

with right:
    st.plotly_chart(price_chart(ticker, as_of), use_container_width=True)

st.subheader("Agent Committee Output")
cols = st.columns(4)
cols[0].metric("Research", f"{result.agent_scores.research}/100")
cols[1].metric("News", f"{result.agent_scores.news}/100")
cols[2].metric("Quant", f"{result.agent_scores.quant}/100")
cols[3].metric("Filing Evidence", f"{result.agent_scores.rag}/100")

st.write(result.executive_summary)
freshness = result.data_as_of
st.caption(
    f"Data as of {freshness.analysis_date}: fiscal year ending {freshness.fundamentals_period_end or 'n/a'}, "
    f"prices to {freshness.latest_price_date}, filing of {freshness.latest_filing_date or 'n/a'}, "
    f"{freshness.news_count} headlines."
)
if result.degraded:
    st.warning(
        "The configured LLM was unavailable, so text was produced without it: "
        + "; ".join(f"{name.replace('_', ' ')}: {g.reason}" for name, g in result.generation.items() if g.reason)
    )

tab1, tab2, tab3, tab5, tab4 = st.tabs(["Reasoning", "Risk Flags", "Grounded Answer", "Backtest", "API Payload"])

with tab5:
    report = calibration.load()
    if report is None:
        st.info("No backtest yet. Run `python -m finsight.backtest` to fit calibrated confidence.")
    else:
        evaluation = report["evaluation"]
        st.markdown(
            f"{report['n']} month-end calls on {len(report['tickers'])} companies, {report['start']} to "
            f"{report['end']}. Each call is scored on its stock's return over the next {report['horizon_days']} "
            "trading days against the watchlist average. News and filing scores are held neutral."
        )
        rows = [
            {"Signal": s, "Calls": v["count"], "Hit rate": v.get("hit_rate"), "Mean excess %": v.get("mean_excess_pct")}
            for s, v in report["signals"].items()
        ]
        st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)
        cols = st.columns(3)
        cols[0].metric("BUY - SELL excess", f"{report['buy_minus_sell_excess_pct']}%")
        cols[1].metric("Out-of-sample Brier (calibrated)", evaluation.get("brier_calibrated"))
        cols[2].metric("Out-of-sample Brier (heuristic)", evaluation.get("brier_heuristic"))
        reliability = evaluation.get("reliability_calibrated", [])
        if reliability:
            fig = go.Figure()
            fig.add_trace(go.Scatter(x=[0, 1], y=[0, 1], mode="lines", name="Perfect", line={"dash": "dash"}))
            fig.add_trace(
                go.Scatter(
                    x=[r["mean_predicted"] for r in reliability],
                    y=[r["observed"] for r in reliability],
                    mode="markers+lines",
                    name="Calibrated",
                    text=[f"{r['count']} calls" for r in reliability],
                )
            )
            heuristic = evaluation.get("reliability_heuristic", [])
            fig.add_trace(
                go.Scatter(
                    x=[r["mean_predicted"] for r in heuristic],
                    y=[r["observed"] for r in heuristic],
                    mode="markers+lines",
                    name="Heuristic",
                    text=[f"{r['count']} calls" for r in heuristic],
                )
            )
            fig.update_layout(
                title="Reliability on held-out dates",
                xaxis_title="Predicted chance right",
                yaxis_title="Observed share right",
                height=360,
            )
            st.plotly_chart(fig, use_container_width=True)

with tab1:
    for item in result.reasoning:
        st.markdown(f"- {item}")

with tab2:
    if result.risk_flags:
        for risk in result.risk_flags:
            st.warning(risk)
    else:
        st.success("No severe risk flags detected by the committee.")

with tab3:
    st.markdown(result.grounded_answer)
    for source in result.sources:
        st.markdown(
            f"[{source.ref}] [{source.form} filed {source.filed}, {source.section}]({source.url}) "
            f"(relevance {source.relevance:.1f})"
        )
    answer_gen = result.generation["answer"]
    if answer_gen.mode == "llm":
        route = "via the self-healing LLM gateway" if answer_gen.via_gateway else "direct"
        failover = " after failover" if answer_gen.fallback_used else ""
        st.caption(f"Written by {answer_gen.model} ({answer_gen.provider}, {route}{failover}) from the passages above.")
    else:
        st.caption(f"Quoted from the passages above without an LLM ({answer_gen.reason}).")

with tab4:
    st.json(result.model_dump())

st.caption("Educational portfolio project only. Not financial advice.")
