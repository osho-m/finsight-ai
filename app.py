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
)

# Case File palette, shared with .streamlit/config.toml. Stamp red marks the as-of date and nothing else.
INK, MUTED, RULE, PRIMARY = "#1d2433", "#56607a", "#d7dbd2", "#2f4b8f"
PAPER, MANILA, MANILA_EDGE, MANILA_INK, STAMP = "#f5f6f3", "#e2c78d", "#b99a5b", "#5a4521", "#c2362f"
SMA_FAST, SMA_SLOW = "#a06a1c", "#9aa3b5"
# Signal word colours; each passes 4.5:1 on the paper ground.
SIGNAL_COLOUR = {"BUY": "#1f6b45", "HOLD": "#7a5300", "SELL": "#8f1d1d"}
AGENTS = (
    ("research", "Research", "SEC XBRL fundamentals"),
    ("news", "News", "Recency-weighted headline sentiment"),
    ("quant", "Quant", "Momentum, volatility, RSI, trend"),
    ("rag", "Filing evidence", "10-K passages covering the question"),
)

st.markdown(
    f"""
<style>
  @import url('https://fonts.googleapis.com/css2?family=Archivo:wght@400;500;600;800&family=IBM+Plex+Mono:wght@400;500&display=swap');
  html, body, [class*="st-"], button, input, textarea, select {{ font-family: 'Archivo', system-ui, sans-serif; }}
  [data-testid="stDecoration"] {{ display: none; }}
  [data-testid="stMainBlockContainer"] {{ padding-top: 4.5rem; max-width: 1280px; }}
  ::selection {{ background: {MANILA}; color: {INK}; }}
  h1, h2, h3 {{ text-wrap: balance; letter-spacing: -0.015em; }}
  .fs-num, .fs-mono {{ font-family: 'IBM Plex Mono', ui-monospace, monospace; font-variant-numeric: tabular-nums; }}

  /* The file folder: manila side rail */
  [data-testid="stSidebar"] {{ background: {MANILA}; border-right: 1px solid {MANILA_EDGE}; }}
  [data-testid="stSidebar"] label p {{ font-size: 0.75rem; font-weight: 600; letter-spacing: 0.08em;
    text-transform: uppercase; color: {MANILA_INK}; }}
  [data-testid="stSidebar"] [data-baseweb="select"] > div,
  [data-testid="stSidebar"] [data-baseweb="input"],
  [data-testid="stSidebar"] [data-baseweb="textarea"] {{ background: #fbf7ec; border-color: {MANILA_EDGE}; }}
  [data-testid="stSidebar"] [data-testid="stBaseButton-primary"] {{ background: {INK}; border-color: {INK}; }}
  [data-testid="stSidebar"] [data-testid="stBaseButton-primary"]:hover {{ background: #2b3550; border-color: #2b3550; }}
  .fs-brand {{ font-weight: 800; font-size: 1.35rem; letter-spacing: -0.01em; color: {INK}; margin: 0; }}
  .fs-brand-sub {{ font-size: 0.8rem; color: {MANILA_INK}; margin: 0.2rem 0 1.25rem; }}
  .fs-tab {{ display: inline-block; background: #d4b574; border-radius: 6px 6px 0 0; padding: 0.3rem 0.8rem;
    font: 500 0.72rem 'IBM Plex Mono', monospace; letter-spacing: 0.08em; color: {INK};
    margin-bottom: 0.75rem; }}
  .fs-admit {{ font-size: 0.8rem; line-height: 1.5; color: {MANILA_INK}; margin-top: 0.75rem; }}

  /* The desk */
  .fs-head {{ display: flex; justify-content: space-between; align-items: flex-end; gap: 1rem; flex-wrap: wrap;
    border-bottom: 2px solid {INK}; padding-bottom: 0.75rem; margin-bottom: 1.25rem; }}
  .fs-co {{ font-size: 2.1rem; font-weight: 800; letter-spacing: -0.02em; line-height: 1.1; color: {INK}; margin: 0; }}
  .fs-meta {{ font: 500 0.85rem 'IBM Plex Mono', monospace; color: {MUTED}; margin-top: 0.35rem; }}
  .fs-stamp {{ border: 3px solid {STAMP}; color: {STAMP}; border-radius: 3px; padding: 0.3rem 0.75rem;
    font: 500 0.95rem 'IBM Plex Mono', monospace; letter-spacing: 0.1em; transform: rotate(-3deg);
    white-space: nowrap; margin-bottom: 0.2rem; }}
  .fs-verdict {{ display: flex; align-items: center; gap: 1rem; flex-wrap: wrap; }}
  .fs-signal {{ font-size: 3.25rem; font-weight: 800; letter-spacing: -0.02em; line-height: 1; }}
  .fs-odds {{ font-size: 1.05rem; line-height: 1.35; color: {INK}; }}
  .fs-odds strong {{ font-size: 1.6rem; }}
  .fs-note {{ font-size: 0.9rem; line-height: 1.55; color: {MUTED}; max-width: 46ch; margin: 0.9rem 0 1.25rem; }}
  .fs-label {{ font-size: 0.75rem; font-weight: 600; letter-spacing: 0.08em; text-transform: uppercase;
    color: {INK}; margin: 0 0 0.5rem; }}
  table.fs-ex {{ width: 100%; border-collapse: collapse; background: #fff;
    border: 1px solid {RULE}; font-size: 0.9rem; }}
  table.fs-ex th {{ text-align: left; font-size: 0.7rem; font-weight: 600; letter-spacing: 0.08em;
    text-transform: uppercase; color: {MUTED}; padding: 0.55rem 0.75rem; border-bottom: 1px solid {RULE}; }}
  table.fs-ex {{ table-layout: fixed; }}
  table.fs-ex th, table.fs-ex td {{ border-left: none; border-right: none; }}
  table.fs-ex td {{ padding: 0.6rem 0.75rem; border-bottom: 1px solid #eceee8; vertical-align: middle; color: {INK}; }}
  table.fs-ex td small {{ display: block; color: {MUTED}; font-size: 0.78rem; }}
  .fs-score {{ white-space: nowrap; }}
  .fs-bar {{ display: inline-block; width: 4.5rem; height: 0.45rem; background: #e6e8e1; border-radius: 2px;
    vertical-align: middle; margin-right: 0.5rem; }}
  .fs-bar i {{ display: block; height: 100%; background: {PRIMARY}; border-radius: 2px; }}
  tr.fs-sealed td {{ color: #8b90a0; }}
  tr.fs-sealed .fs-h {{ text-decoration: line-through; }}
  .fs-sealed-list {{ margin-top: 1rem; }}
  .fs-seal {{ font: 500 0.68rem 'IBM Plex Mono', monospace; letter-spacing: 0.06em; border: 1px solid #8b90a0;
    color: #6b7080; padding: 0.05rem 0.35rem; white-space: nowrap; }}
  [data-testid="stPlotlyChart"] {{ background: #fff; border: 1px solid {RULE}; border-radius: 6px; overflow: hidden; }}
  .fs-summary {{ font-size: 1rem; line-height: 1.6; max-width: 72ch; color: {INK}; margin-top: 1.5rem; }}
  .fs-fresh {{ font: 400 0.8rem 'IBM Plex Mono', monospace; color: {MUTED}; margin: 0.25rem 0 1rem; }}
  [data-baseweb="tab-list"] {{ border-bottom: 1px solid {RULE}; }}
  [data-baseweb="tab-highlight"] {{ background: {INK}; }}
  .fs-foot {{ font-size: 0.8rem; color: {MUTED}; border-top: 1px solid {RULE};
    padding-top: 0.75rem; margin-top: 2rem; }}
</style>
""",
    unsafe_allow_html=True,
)


def stamp_date(day: date) -> str:
    return day.strftime("%d %b %Y").upper()


def header_html(company, as_of: date) -> str:
    return (
        f'<div class="fs-head"><div><div class="fs-co" role="heading" aria-level="1">{escape(company.name)}</div>'
        f'<div class="fs-meta">{escape(company.ticker)} · {escape(company.sector)}</div></div>'
        f'<div class="fs-stamp" role="note" aria-label="Analysis as of {as_of.isoformat()}">'
        f"AS OF {stamp_date(as_of)}</div></div>"
    )


def verdict_html(signal: str, confidence: int, method: str, composite: int, rank_ic: float | None) -> str:
    colour = SIGNAL_COLOUR.get(signal, INK)
    if method == "calibrated":
        note = "Calibrated on the backtest: the share of similar past calls that came true over 21 trading days."
    else:
        note = "Heuristic estimate: no backtest calibration covers this analysis date."
    if rank_ic is not None:
        note += f" The backtest found no edge (rank IC {rank_ic:.3f}), so read this as evidence, not a tip."
    return (
        f'<div class="fs-verdict"><span class="fs-signal" style="color:{colour}">{signal}</span>'
        f'<span class="fs-odds"><strong class="fs-num">{confidence}%</strong>&nbsp;chance this call is right'
        f'<br><span class="fs-num" style="color:{MUTED}">Composite {composite} / 100</span></span></div>'
        f'<p class="fs-note">{note}</p>'
    )


def exhibits_html(scores, news_count: int) -> str:
    rows = []
    for key, label, basis in AGENTS:
        score = getattr(scores, key)
        detail = f"{news_count} headlines admitted" if key == "news" else basis
        rows.append(
            f"<tr><td>{label}<small>{escape(detail)}</small></td>"
            f'<td class="fs-score"><span class="fs-bar"><i style="width:{score}%"></i></span>'
            f'<span class="fs-num">{score}</span></td>'
            f'<td class="fs-num">{round(AGENT_WEIGHTS[key] * 100)}%</td></tr>'
        )
    return (
        '<p class="fs-label">Exhibits admitted</p><table class="fs-ex">'
        '<colgroup><col style="width:48%"><col style="width:32%"><col style="width:20%"></colgroup>'
        "<tr><th>Agent</th><th>Score</th><th>Weight</th></tr>" + "".join(rows) + "</table>"
    )


def sealed_html(count: int, items: list[dict]) -> str:
    if not count:
        return ""
    rows = [
        f'<tr class="fs-sealed"><td><span class="fs-h">{escape(item["headline"])}</span>'
        f'<small class="fs-num">{item["published_at"].strftime("%d %b")} · {escape(item.get("source") or "")}</small>'
        '</td><td><span class="fs-seal">SEALED</span></td></tr>'
        for item in items
    ]
    more = count - len(items)
    if more > 0:
        rows.append(f'<tr class="fs-sealed"><td colspan="2"><small>{more} more sealed.</small></td></tr>')
    return (
        f'<div class="fs-sealed-list"><p class="fs-label">Sealed: {count} headlines after the as-of date</p>'
        '<table class="fs-ex"><colgroup><col style="width:80%"><col style="width:20%"></colgroup>'
        + "".join(rows)
        + "</table></div>"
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
                x=prices["date"],
                y=prices[column],
                mode="lines",
                name=name,
                line={"color": colour, "width": width},
            )
        )
    fig.update_layout(
        height=360,
        margin={"l": 8, "r": 8, "t": 36, "b": 8},
        legend={"orientation": "h", "y": 1.1, "x": 0, "font": {"color": MUTED}},
        yaxis_title="Adjusted close (USD)",
        hovermode="x unified",
        plot_bgcolor="#ffffff",
        paper_bgcolor="#ffffff",
        font={"color": MUTED, "family": "Archivo, sans-serif"},
    )
    fig.update_xaxes(showgrid=False, linecolor=RULE)
    fig.update_yaxes(gridcolor="#eceee8", zeroline=False)
    return fig


companies = list_companies()
tickers = [company.ticker for company in companies]

with st.sidebar:
    st.markdown(
        '<p class="fs-brand">FinSight AI</p>'
        '<p class="fs-brand-sub">Case files on 10 US large caps</p><span class="fs-tab">CASE FILE</span>',
        unsafe_allow_html=True,
    )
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
    run_button = st.button("Open case", type="primary", use_container_width=True)
    st.markdown(
        '<p class="fs-admit">Only filings, prices and headlines public on the analysis date are admitted. '
        "Anything later is sealed.</p>",
        unsafe_allow_html=True,
    )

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
sealed_count, sealed = get_news_after(ticker, as_of, limit=2)

st.markdown(header_html(company, as_of), unsafe_allow_html=True)

left, right = st.columns([5, 7], gap="large")

with left:
    st.markdown(
        verdict_html(
            result.signal,
            result.confidence,
            result.confidence_method,
            result.composite_score,
            report.get("mean_rank_ic") if report else None,
        ),
        unsafe_allow_html=True,
    )
    st.markdown(exhibits_html(result.agent_scores, freshness.news_count), unsafe_allow_html=True)

with right:
    st.plotly_chart(price_chart(ticker, as_of), use_container_width=True, config={"displayModeBar": False})
    st.markdown(sealed_html(sealed_count, sealed), unsafe_allow_html=True)

st.markdown(f'<p class="fs-summary">{escape(result.executive_summary)}</p>', unsafe_allow_html=True)
st.markdown(
    f'<div class="fs-fresh">Data as of {freshness.analysis_date}: fiscal year ending '
    f"{freshness.fundamentals_period_end or 'n/a'}, prices to {freshness.latest_price_date}, "
    f"10-K filed {freshness.latest_filing_date or 'n/a'}, {freshness.news_count} headlines.</div>",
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
                plot_bgcolor="#ffffff",
                paper_bgcolor="#ffffff",
                font={"color": MUTED, "family": "Archivo, sans-serif"},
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

st.markdown('<p class="fs-foot">Educational portfolio project only. Not financial advice.</p>', unsafe_allow_html=True)
