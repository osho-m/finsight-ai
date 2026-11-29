from datetime import date

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from finsight import calibration
from finsight.agents import AGENT_WEIGHTS, run_investment_committee
from finsight.quant import InsufficientDataError, get_price_frame
from finsight.store import get_company, latest_price_date, list_companies

st.set_page_config(
    page_title="FinSight AI",
    page_icon=":material/monitoring:",
    layout="wide",
)

# Palette shared with .streamlit/config.toml: blue primary on slate.
INK, MUTED, RULE, PRIMARY = "#0f172a", "#475569", "#e2e8f0", "#2563eb"
# Text and tint per signal; each text colour passes 4.5:1 on its tint.
SIGNAL_STYLE = {
    "BUY": ("#166534", "#f0fdf4", "#bbf7d0"),
    "HOLD": ("#854d0e", "#fefce8", "#fde68a"),
    "SELL": ("#991b1b", "#fef2f2", "#fecaca"),
}
AGENT_BASIS = {
    "Research": "SEC XBRL fundamentals",
    "News": "Recency-weighted headline sentiment",
    "Quant": "Momentum, volatility, RSI, trend",
    "Filing evidence": "10-K passages covering the question",
}

st.markdown(
    f"""
<style>
  [data-testid="stMetricValue"], .fs-num, table {{ font-variant-numeric: tabular-nums; }}
  ::selection {{ background: #bfdbfe; color: {INK}; }}
  .fs-verdict {{ display: flex; align-items: baseline; gap: 0.75rem; flex-wrap: wrap; margin: 0.25rem 0 0.5rem; }}
  .fs-signal {{
    font-size: 1.75rem; font-weight: 700; letter-spacing: 0.02em; line-height: 1;
    padding: 0.4rem 0.75rem; border-radius: 6px; border: 1px solid;
  }}
  .fs-odds {{ font-size: 1.05rem; color: {INK}; line-height: 1.35; }}
  .fs-odds strong {{ font-size: 1.35rem; }}
  .fs-note {{ color: {MUTED}; font-size: 0.875rem; line-height: 1.5; margin: 0 0 1rem; max-width: 60ch; }}
  [data-testid="stDecoration"] {{ display: none; }}
  h1, h2, h3 {{ text-wrap: balance; }}
  [data-testid="stMainBlockContainer"] {{ padding-top: 2.5rem; }}
  h1 {{ font-size: 2.25rem !important; letter-spacing: -0.02em; padding-bottom: 0 !important; }}
</style>
""",
    unsafe_allow_html=True,
)


def verdict_html(signal: str, confidence: int, method: str, composite: int) -> str:
    text, tint, border = SIGNAL_STYLE.get(signal, (INK, "#f8fafc", RULE))
    if method == "calibrated":
        note = "Calibrated on the backtest: share of similar past calls that came true over 21 trading days."
    else:
        note = "Heuristic estimate: no backtest calibration covers this analysis date."
    return (
        f'<div class="fs-verdict"><span class="fs-signal" style="color:{text};background:{tint};'
        f'border-color:{border}">{signal}</span>'
        f'<span class="fs-odds"><strong class="fs-num">{confidence}%</strong> chance this call is right'
        f'<br><span class="fs-num" style="color:{MUTED}">Composite score {composite}/100</span></span></div>'
        f'<p class="fs-note">{note}</p>'
    )


def price_chart(ticker: str, as_of: date) -> go.Figure:
    prices = get_price_frame(ticker, as_of)
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=prices["date"],
            y=prices["close"],
            mode="lines",
            name="Close",
            line={"color": PRIMARY, "width": 2},
        )
    )
    fig.add_trace(
        go.Scatter(
            x=prices["date"],
            y=prices["sma_20"],
            mode="lines",
            name="SMA 20",
            line={"color": "#d97706", "width": 1.25},
        )
    )
    fig.add_trace(
        go.Scatter(
            x=prices["date"],
            y=prices["sma_50"],
            mode="lines",
            name="SMA 50",
            line={"color": "#94a3b8", "width": 1.25},
        )
    )
    fig.update_layout(
        height=340,
        margin={"l": 8, "r": 8, "t": 36, "b": 8},
        legend={"orientation": "h", "y": 1.08, "x": 0, "font": {"color": MUTED}},
        yaxis_title="Adjusted close (USD)",
        hovermode="x unified",
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        font={"color": MUTED},
    )
    fig.update_xaxes(showgrid=False, linecolor=RULE)
    fig.update_yaxes(gridcolor=RULE, zeroline=False)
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
        format="YYYY-MM-DD",
        help="Point-in-time: only filings, prices and news available on this date are used.",
    )
    run_button = st.button("Run analysis", type="primary", use_container_width=True)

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
    st.markdown(
        verdict_html(result.signal, result.confidence, result.confidence_method, result.composite_score),
        unsafe_allow_html=True,
    )
    st.caption(company.description)

with right:
    st.plotly_chart(price_chart(ticker, as_of), use_container_width=True, config={"displayModeBar": False})

st.subheader("How the committee scored it")
scores = result.agent_scores
st.dataframe(
    pd.DataFrame(
        [
            {"Agent": label, "Score": getattr(scores, key), "Weight": round(AGENT_WEIGHTS[key] * 100)}
            for key, label in (
                ("research", "Research"),
                ("news", "News"),
                ("quant", "Quant"),
                ("rag", "Filing evidence"),
            )
        ]
    ).assign(Basis=lambda frame: frame["Agent"].map(AGENT_BASIS)),
    hide_index=True,
    use_container_width=True,
    column_config={
        "Score": st.column_config.ProgressColumn("Score", min_value=0, max_value=100, format="%d"),
        "Weight": st.column_config.NumberColumn("Weight", format="%d%%", help="Share of the composite score"),
    },
)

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

tab1, tab2, tab3, tab_backtest, tab4 = st.tabs(
    ["Reasoning", "Risk flags", "Grounded answer", "Backtest", "API payload"]
)

with tab_backtest:
    report = calibration.load()
    if report is None:
        st.info("No backtest yet. Run `python -m finsight.backtest` to fit calibrated confidence.")
    else:
        evaluation = report["evaluation"]
        st.markdown(
            f"{report['n']:,} month-end calls on {len(report['tickers'])} companies, {report['start']} to "
            f"{report['end']}. Each call is judged on its stock's return over the next {report['horizon_days']} "
            "trading days against the watchlist average. News and filing scores are held neutral, because "
            "there is no historical news."
        )
        rows = [
            {
                "Signal": signal,
                "Calls": stats["count"],
                "Hit rate": stats.get("hit_rate", 0) * 100,
                "Mean excess return": stats.get("mean_excess_pct"),
            }
            for signal, stats in report["signals"].items()
        ]
        st.dataframe(
            pd.DataFrame(rows),
            hide_index=True,
            use_container_width=True,
            column_config={
                "Hit rate": st.column_config.NumberColumn(format="%.1f%%"),
                "Mean excess return": st.column_config.NumberColumn(format="%+.2f%%"),
            },
        )
        # A short or narrow backtest can lack BUY or SELL calls, peers for a rank
        # correlation, or enough dates for a held-out split; show n/a, never crash.
        spread, rank_ic = report.get("buy_minus_sell_excess_pct"), report.get("mean_rank_ic")
        spread_text = "n/a" if spread is None else f"{spread:+.2f}%"
        rank_ic_text = "n/a" if rank_ic is None else f"{rank_ic:.3f}"
        summary = (
            f"BUY calls beat SELL calls by **{spread_text}** on average, and the mean rank correlation between "
            f"score and excess return is **{rank_ic_text}**."
        )
        if "test" in evaluation and evaluation.get("brier_calibrated") is not None:
            summary += (
                f" On held-out dates from {evaluation['test']['from']}, calibrated confidence scores a Brier of "
                f"**{evaluation['brier_calibrated']:.3f}** against **{evaluation['brier_heuristic']:.3f}** for the "
                "old heuristic (lower is better)."
            )
        else:
            summary += f" No held-out check: {evaluation.get('note', 'not enough dates')}."
        st.markdown(summary)
        reliability = evaluation.get("reliability_calibrated", [])
        if reliability:
            values = [
                v
                for key in ("reliability_calibrated", "reliability_heuristic")
                for r in evaluation.get(key, [])
                for v in (r["mean_predicted"], r["observed"])
            ]
            # Zoom to the data, rounded out to 10-point steps, so small gaps stay visible.
            span = [max(0.0, int(min(values) * 10) / 10), min(1.0, int(max(values) * 10) / 10 + 0.1)]
            fig = go.Figure()
            fig.add_trace(
                go.Scatter(
                    x=span,
                    y=span,
                    mode="lines",
                    name="Perfectly calibrated",
                    line={"dash": "dot", "color": "#94a3b8", "width": 1},
                    hoverinfo="skip",
                )
            )
            for name, key, color in (
                ("Calibrated", "reliability_calibrated", PRIMARY),
                ("Old heuristic", "reliability_heuristic", "#d97706"),
            ):
                points = evaluation.get(key, [])
                fig.add_trace(
                    go.Scatter(
                        x=[r["mean_predicted"] for r in points],
                        y=[r["observed"] for r in points],
                        mode="markers+lines",
                        name=name,
                        line={"color": color, "width": 2},
                        marker={"size": [6 + r["count"] ** 0.5 / 2 for r in points], "color": color},
                        customdata=[r["count"] for r in points],
                        hovertemplate="Predicted %{x:.0%}, observed %{y:.0%} (%{customdata} calls)<extra></extra>",
                    )
                )
            fig.update_layout(
                title={"text": "Predicted vs observed on held-out dates", "font": {"color": INK, "size": 15}},
                xaxis={"title": "Predicted chance right", "tickformat": ".0%", "range": span},
                yaxis={"title": "Share that came true", "tickformat": ".0%", "range": span},
                height=380,
                margin={"l": 8, "r": 8, "t": 48, "b": 8},
                legend={"orientation": "h", "y": -0.2, "x": 0},
                plot_bgcolor="rgba(0,0,0,0)",
                paper_bgcolor="rgba(0,0,0,0)",
                font={"color": MUTED},
            )
            fig.update_xaxes(gridcolor=RULE, zeroline=False)
            fig.update_yaxes(gridcolor=RULE, zeroline=False)
            st.plotly_chart(fig, use_container_width=True, config={"displayModeBar": False})
            st.caption("Points sit right of the diagonal when the method claims more certainty than it delivers.")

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
