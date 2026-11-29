from datetime import date
from html import escape

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from finsight import calibration
from finsight.agents import AGENT_WEIGHTS, run_investment_committee
from finsight.quant import InsufficientDataError, get_price_frame
from finsight.store import get_company, get_news_after, latest_price_date, list_companies

st.set_page_config(
    page_title="FinSight AI",
    page_icon=":material/monitoring:",
    layout="wide",
    initial_sidebar_state="collapsed",
)

# Markets Page palette, shared with .streamlit/config.toml: ink on salmon newsprint, one teal accent.
INK, MUTED, RULE, PRIMARY = "#2e2a27", "#66605a", "#d9c8b8", "#0b6e78"
PAPER, PAPER_DEEP, RULE_SOFT = "#fbefe3", "#f5e3d3", "#eadbcd"
SMA_FAST, SMA_SLOW = "#b0642a", "#a89c90"
# Signal colours; each passes 4.5:1 on the paper ground.
SIGNAL_COLOUR = {"BUY": "#0a5e2a", "HOLD": "#7a5300", "SELL": "#8f1d1d"}
SIGNAL_WORD = {"BUY": "BUY", "HOLD": "HOLD", "SELL": "SELL"}
AGENTS = (
    ("research", "Research", "SEC XBRL fundamentals"),
    ("news", "News", "Recency-weighted headline sentiment"),
    ("quant", "Quant", "Momentum, volatility, RSI, trend"),
    ("rag", "Filing evidence", "10-K passages covering the question"),
)

st.markdown(
    f"""
<style>
  @import url('https://fonts.googleapis.com/css2?family=Libre+Franklin:wght@400;500;600;800&display=swap');
  html, body, [class*="st-"], button, input, textarea, select {{
    font-family: 'Libre Franklin', system-ui, sans-serif; }}
  [data-testid="stDecoration"], [data-testid="stSidebar"],
  [data-testid="stSidebarCollapsedControl"] {{ display: none; }}
  [data-testid="stMainBlockContainer"] {{ padding-top: 3.5rem; max-width: 1240px; }}
  ::selection {{ background: #f2c9a8; color: {INK}; }}
  h1, h2, h3 {{ text-wrap: balance; }}
  .mp-num {{ font-variant-numeric: tabular-nums lining-nums; }}

  .mp-mast {{ display: flex; align-items: baseline; justify-content: space-between; gap: 1rem; flex-wrap: wrap;
    border-bottom: 1px solid {INK}; padding-bottom: 0.5rem; margin-bottom: 0.75rem; }}
  .mp-brand {{ font-weight: 800; font-size: 1.35rem; letter-spacing: -0.01em; color: {INK}; }}
  .mp-edition {{ font-size: 0.85rem; color: {MUTED}; }}
  [data-testid="stHorizontalBlock"] label p {{ font-size: 0.78rem; font-weight: 600; color: {MUTED}; }}
  [data-baseweb="select"] > div, [data-baseweb="input"], [data-baseweb="input"] > div, [data-baseweb="input"] input {{
    background: #fffaf5 !important; border-color: {RULE}; border-radius: 2px; }}
  [data-testid="stBaseButton-primary"] {{ border-radius: 2px; font-weight: 600; }}

  h1.mp-head {{ font-family: 'Libre Franklin', system-ui, sans-serif !important; padding: 0 !important;
    margin: 2rem 0 1rem !important; }}
  .mp-head {{ font-size: 2.6rem; font-weight: 800; line-height: 1.08; letter-spacing: -0.02em; color: {INK};
    margin: 1.75rem 0 0.75rem; max-width: 22ch; }}
  .mp-head em {{ font-style: normal; }}
  .mp-standfirst {{ font-size: 1.1rem; line-height: 1.5; color: {INK}; max-width: 62ch; margin: 0 0 0.5rem; }}
  .mp-dateline {{ font-size: 0.85rem; color: {MUTED}; margin: 0 0 1.25rem; }}

  .mp-section {{ font-size: 0.8rem; font-weight: 800; letter-spacing: 0.04em; text-transform: uppercase; color: {INK};
    border-bottom: 2px solid {INK}; padding-bottom: 0.35rem; margin: 0 0 0.25rem; }}
  .mp-row {{ display: flex; justify-content: space-between; align-items: baseline; gap: 0.75rem;
    padding: 0.55rem 0; border-bottom: 1px solid {RULE_SOFT}; font-size: 0.95rem; color: {INK}; }}
  .mp-row small {{ display: block; font-size: 0.78rem; color: {MUTED}; }}
  .mp-row b {{ font-size: 1.15rem; font-weight: 800; }}
  .mp-row .mp-w {{ font-size: 0.78rem; color: {MUTED}; font-weight: 500; margin-left: 0.35rem; }}
  .mp-col {{ margin-bottom: 1.75rem; }}
  .mp-cite {{ font-size: 0.88rem; line-height: 1.45; padding: 0.45rem 0; border-bottom: 1px solid {RULE_SOFT}; }}
  .mp-cite a {{ color: {PRIMARY}; text-underline-offset: 2px; }}
  .mp-later {{ font-size: 0.86rem; line-height: 1.4; color: {MUTED}; padding: 0.45rem 0;
    border-bottom: 1px solid {RULE_SOFT}; }}
  .mp-later small {{ display: block; font-size: 0.75rem; }}
  .mp-note {{ font-size: 0.8rem; color: {MUTED}; line-height: 1.45; margin-top: 0.5rem; }}

  [data-testid="stPlotlyChart"] {{ border-top: 2px solid {INK}; padding-top: 0.25rem; }}
  [data-baseweb="tab-list"] {{ border-bottom: 1px solid {RULE}; gap: 1.25rem; }}
  [data-baseweb="tab-highlight"] {{ background: {PRIMARY}; }}
  .mp-foot {{ font-size: 0.8rem; color: {MUTED}; border-top: 1px solid {RULE};
    padding-top: 0.75rem; margin-top: 2rem; }}
  @media (max-width: 640px) {{ .mp-head {{ font-size: 1.9rem; }} }}
</style>
""",
    unsafe_allow_html=True,
)


def long_date(day: date) -> str:
    return f"{day.day} {day.strftime('%B %Y')}"


def headline_html(company, signal: str, confidence: int, method: str) -> str:
    colour = SIGNAL_COLOUR.get(signal, INK)
    kind = "calibrated" if method == "calibrated" else "estimated"
    return (
        f'<h1 class="mp-head">{escape(company.name)} rated '
        f'<em style="color:{colour}">{SIGNAL_WORD.get(signal, signal)}</em>'
        f' at <span class="mp-num">{confidence}%</span> {kind} confidence</h1>'
    )


def standfirst_html(result, rank_ic: float | None, as_of: date) -> str:
    if result.confidence_method == "calibrated":
        basis = "The confidence is the share of similar backtested calls that came true over 21 trading days."
    else:
        basis = "No backtest calibration covers this date, so the confidence is a heuristic estimate."
    edge = (
        f" The 14-year backtest found no edge in this signal (rank IC {rank_ic:.3f}): read it as evidence, not a tip."
        if rank_ic is not None
        else ""
    )
    return (
        f'<p class="mp-standfirst">Composite score <span class="mp-num">{result.composite_score}/100</span> from four '
        f"agents. {basis}{edge}</p>"
        f'<div class="mp-dateline">Analysis as of {long_date(as_of)} · only filings, prices and headlines public '
        "on that day are used</div>"
    )


def scores_html(scores) -> str:
    rows = "".join(
        f'<div class="mp-row"><span>{label}<small>{escape(basis)}</small></span>'
        f'<span><b class="mp-num">{getattr(scores, key)}</b>'
        f'<span class="mp-w mp-num">{round(AGENT_WEIGHTS[key] * 100)}%</span></span></div>'
        for key, label, basis in AGENTS
    )
    return f'<div class="mp-col"><p class="mp-section">Committee scores</p>{rows}</div>'


def citations_html(sources) -> str:
    if not sources:
        return (
            '<div class="mp-col"><p class="mp-section">Filing citations</p>'
            '<div class="mp-note">No passage matched.</div></div>'
        )
    rows = "".join(
        f'<div class="mp-cite"><span class="mp-num">[{s.ref}]</span> '
        f'<a href="{escape(s.url)}" target="_blank" rel="noopener">{escape(s.form)} {escape(s.section)}</a>'
        f', filed <span class="mp-num">{s.filed}</span></div>'
        for s in sources
    )
    return f'<div class="mp-col"><p class="mp-section">Filing citations</p>{rows}</div>'


def later_html(count: int, items: list[dict]) -> str:
    if not count:
        return ""
    rows = "".join(
        f'<div class="mp-later">{escape(item["headline"])}'
        f'<small class="mp-num">{item["published_at"].strftime("%d %b")} · '
        f"{escape(item.get('source') or '')}</small></div>"
        for item in items
    )
    return (
        f'<div class="mp-col"><p class="mp-section">After the date · not used</p>{rows}'
        f'<div class="mp-note"><span class="mp-num">{count}</span> headlines were published after the analysis date '
        "and are left out of this call.</div></div>"
    )


def price_chart(ticker: str, as_of: date) -> go.Figure:
    prices = get_price_frame(ticker, as_of)
    fig = go.Figure()
    for column, name, colour, width in (
        ("close", "Close", PRIMARY, 2.25),
        ("sma_20", "SMA 20", SMA_FAST, 1.25),
        ("sma_50", "SMA 50", SMA_SLOW, 1.25),
    ):
        fig.add_trace(
            go.Scatter(
                x=prices["date"], y=prices[column], mode="lines", name=name, line={"color": colour, "width": width}
            )
        )
    fig.update_layout(
        height=380,
        margin={"l": 4, "r": 4, "t": 36, "b": 4},
        legend={"orientation": "h", "y": 1.1, "x": 0, "font": {"color": MUTED}},
        yaxis_title="Adjusted close (USD)",
        hovermode="x unified",
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        font={"color": MUTED, "family": "Libre Franklin, sans-serif"},
    )
    fig.update_xaxes(showgrid=False, linecolor=RULE)
    fig.update_yaxes(gridcolor=RULE_SOFT, zeroline=False)
    return fig


companies = list_companies()
tickers = [company.ticker for company in companies]
names = {company.ticker: company.name for company in companies}

st.markdown(
    '<div class="mp-mast"><span class="mp-brand">FinSight AI</span>'
    '<span class="mp-edition">Point-in-time calls on 10 US large caps</span></div>',
    unsafe_allow_html=True,
)
c_company, c_question, c_date, c_run = st.columns([2, 5, 2, 1.4], vertical_alignment="bottom")
with c_company:
    ticker = st.selectbox("Company", tickers, index=0, format_func=lambda t: f"{t} · {names[t]}")
with c_question:
    question = st.text_input(
        "Research question", value="What are the main upside and downside risks for this company?", max_chars=500
    )
with c_date:
    as_of = st.date_input(
        "Analysis date",
        value=latest_price_date() or date.today(),
        max_value=date.today(),
        format="YYYY-MM-DD",
        help="Point-in-time: only filings, prices and news available on this date are used.",
    )
with c_run:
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
report = calibration.load()
freshness = result.data_as_of
later_count, later = get_news_after(ticker, as_of, limit=3)

st.markdown(headline_html(company, result.signal, result.confidence, result.confidence_method), unsafe_allow_html=True)
st.markdown(
    standfirst_html(result, report.get("mean_rank_ic") if report else None, as_of),
    unsafe_allow_html=True,
)

main_col, side_col = st.columns([8, 4], gap="large")

with main_col:
    st.plotly_chart(price_chart(ticker, as_of), use_container_width=True, config={"displayModeBar": False})
    st.markdown(f'<p class="mp-standfirst">{escape(result.executive_summary)}</p>', unsafe_allow_html=True)
    st.markdown(
        f'<div class="mp-note mp-num">Data as of {freshness.analysis_date}: fiscal year ending '
        f"{freshness.fundamentals_period_end or 'n/a'}, prices to {freshness.latest_price_date}, "
        f"10-K filed {freshness.latest_filing_date or 'n/a'}, {freshness.news_count} headlines used.</div>",
        unsafe_allow_html=True,
    )

with side_col:
    st.markdown(
        scores_html(result.agent_scores) + citations_html(result.sources) + later_html(later_count, later),
        unsafe_allow_html=True,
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
                    line={"dash": "dot", "color": SMA_SLOW, "width": 1},
                    hoverinfo="skip",
                )
            )
            for name, key, color in (
                ("Calibrated", "reliability_calibrated", PRIMARY),
                ("Old heuristic", "reliability_heuristic", SMA_FAST),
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
                font={"color": MUTED, "family": "Archivo, sans-serif"},
            )
            fig.update_xaxes(gridcolor=RULE_SOFT, zeroline=False)
            fig.update_yaxes(gridcolor=RULE_SOFT, zeroline=False)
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

st.markdown('<p class="mp-foot">Educational portfolio project only. Not financial advice.</p>', unsafe_allow_html=True)
