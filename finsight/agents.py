from datetime import date, datetime, time

from finsight.quant import quant_agent
from finsight.rag import rag_agent
from finsight.schemas import AgentScores, AnalysisResponse, DataAsOf, Generation, Source
from finsight.sentiment import score_headlines
from finsight.store import get_company, get_fundamentals, get_news_items, latest_price_date

METRIC_LABELS = {
    "revenue_growth": "revenue growth",
    "gross_margin": "gross margin",
    "eps_growth": "EPS growth",
    "free_cash_flow_margin": "free-cash-flow margin",
    "debt_to_equity": "debt to equity",
}

METRIC_LABELS = {
    "revenue_growth": "revenue growth",
    "gross_margin": "gross margin",
    "eps_growth": "EPS growth",
    "free_cash_flow_margin": "free-cash-flow margin",
    "debt_to_equity": "debt to equity",
}


def _clamp(value: float, low: float, high: float) -> float:
    return min(max(value, low), high)


# Lenders and insurers: operating cash flow swings with loans, deposits and trading assets.
FINANCIAL_SECTOR_WORDS = ("bank", "savings institution", "insurance", "security brokers", "finance services")


def research_agent(ticker: str, as_of: date | None = None) -> dict:
    item = dict(get_fundamentals(ticker, as_of))
    sector = get_company(ticker).sector.lower()
    if any(word in sector for word in FINANCIAL_SECTOR_WORDS):
        # Lenders fund themselves with debt and deposits, so neither free cash flow
        # nor debt to equity reads the same way it does for other companies.
        item["free_cash_flow_margin"] = None
        item["debt_to_equity"] = None
    # A metric the filings do not report (banks have no gross margin) scores neutral.
    missing = [label for key, label in METRIC_LABELS.items() if item.get(key) is None]

    def term(key: str, offset: float, low: float, high: float, weight: float) -> float:
        value = item.get(key)
        return 0.0 if value is None else _clamp(value - offset, low, high) * weight

def _clamp(value: float, low: float, high: float) -> float:
    return min(max(value, low), high)


# Lenders and insurers: operating cash flow swings with loans, deposits and trading assets.
FINANCIAL_SECTOR_WORDS = ("bank", "savings institution", "insurance", "security brokers", "finance services")


def research_agent(ticker: str, as_of: date | None = None) -> dict:
    item = dict(get_fundamentals(ticker, as_of))
    sector = get_company(ticker).sector.lower()
    if any(word in sector for word in FINANCIAL_SECTOR_WORDS):
        # Lenders fund themselves with debt and deposits, so neither free cash flow
        # nor debt to equity reads the same way it does for other companies.
        item["free_cash_flow_margin"] = None
        item["debt_to_equity"] = None
    # A metric the filings do not report (banks have no gross margin) scores neutral.
    missing = [label for key, label in METRIC_LABELS.items() if item.get(key) is None]

    def term(key: str, offset: float, low: float, high: float, weight: float) -> float:
        value = item.get(key)
        return 0.0 if value is None else _clamp(value - offset, low, high) * weight

    score = 50
    score += term("revenue_growth", 0, -10, 35, 0.7)
    score += term("gross_margin", 30, -10, 30, 0.5)
    score += term("eps_growth", 0, -20, 25, 0.5)
    score += term("free_cash_flow_margin", 0, -15, 20, 0.8)
    if item.get("debt_to_equity") is not None:
        score -= _clamp(item["debt_to_equity"] - 0.4, 0, 1.5) * 18
    score = int(round(_clamp(score, 0, 100)))

    def at_least(key: str, threshold: float) -> bool:
        return item.get(key) is not None and item[key] >= threshold

    def below(key: str, threshold: float) -> bool:
        return item.get(key) is not None and item[key] < threshold

    strengths = []
    risks = []
    if at_least("revenue_growth", 20):
        strengths.append("high revenue growth")
    if at_least("gross_margin", 45):
        strengths.append("premium margin profile")
    if at_least("free_cash_flow_margin", 8):
        strengths.append("healthy free-cash-flow margin")
    if at_least("debt_to_equity", 1):
        risks.append("elevated leverage")
    if below("free_cash_flow_margin", 0):
        risks.append("negative free cash flow")
    if below("eps_growth", 0):
        risks.append("declining EPS trend")
    if below("revenue_growth", 0):
        risks.append("shrinking revenue")

    return {"score": score, "strengths": strengths, "risks": risks, "metrics": item, "missing": missing}


def news_agent(ticker: str, as_of: date | None = None) -> dict:
    as_of = as_of or date.today()
    items = get_news_items(ticker, as_of)
    result = score_headlines(items, datetime.combine(as_of, time.max))
    headlines = [item["headline"] for item in items]
    labelled = list(zip(headlines, result["labels"], strict=True))
    return {
        "score": result["score"],
        "headlines": headlines,
        "positive": [h for h, label in labelled if label > 0],
        "negative": [h for h, label in labelled if label < 0],
        "generation": result["generation"],
    }


def decide_signal(score: int) -> str:
    if score >= 72:
        return "BUY"
    if score >= 48:
        return "HOLD"
    return "SELL"


def build_risk_flags(research: dict, quant: dict, news: dict) -> list[str]:
    flags = []
    flags.extend(research["risks"])
    if quant["volatility"] >= 35:
        flags.append("high realized volatility")
    if quant["max_drawdown"] <= -25:
        flags.append("material recent drawdown")
    if news["score"] < 45:
        flags.append("negative news sentiment")
    return flags


# Deterministic output for these reasons is by design, not a failure.
NOT_DEGRADED = {"no LLM configured", "no headlines in window", "no matching filing passages"}


def run_investment_committee(ticker: str, question: str, as_of: date | None = None) -> AnalysisResponse:
    ticker = ticker.upper().strip()
    analysis_date = as_of or latest_price_date() or date.today()
    company = get_company(ticker)
    research = research_agent(ticker, analysis_date)
    news = news_agent(ticker, analysis_date)
    quant = quant_agent(ticker, analysis_date)
    rag = rag_agent(ticker, question, analysis_date)

    composite = int(
        round(research["score"] * 0.35 + news["score"] * 0.20 + quant["score"] * 0.30 + rag["score"] * 0.15)
    )
    signal = decide_signal(composite)
    confidence = int(round(62 + abs(composite - 50) * 0.55))
    confidence = min(max(confidence, 55), 92)
    risks = build_risk_flags(research, quant, news)

    metrics = research["metrics"]
    period = metrics["period_end"].isoformat() if metrics["period_end"] else "no annual filing"
    reasoning = [
        f"Research Agent scored {research['score']}/100 from SEC XBRL fundamentals for {company.name} "
        f"(fiscal year ending {period}).",
        f"News Agent scored {news['score']}/100 from {len(news['headlines'])} headlines in the 30 days before "
        f"{analysis_date} ({len(news['positive'])} positive, {len(news['negative'])} negative, recency-weighted; "
        f"{'LLM' if news['generation']['mode'] == 'llm' else 'lexicon'} classifier).",
        f"Quant Agent scored {quant['score']}/100 with {quant['momentum']}% momentum, {quant['volatility']}% "
        f"volatility, and RSI {quant['rsi']} (prices to {quant['price_date']}).",
        f"RAG Agent scored {rag['score']}/100: {len(rag['sources'])} filing passages cover "
        f"{int(rag['coverage'] * 100)}% of the question's terms.",
    ]

    if research["strengths"]:
        reasoning.append("Key fundamental strengths: " + ", ".join(research["strengths"]) + ".")
    if research["missing"]:
        reasoning.append("Not reported in the filings, so scored neutral: " + ", ".join(research["missing"]) + ".")
    if risks:
        reasoning.append("The committee reduced conviction due to: " + ", ".join(risks) + ".")

    summary = (
        f"The agent committee rates {company.name} as {signal} with {confidence}% confidence. "
        f"The composite score is {composite}/100, balancing fundamentals, sentiment, technical behavior, "
        "and filing-grounded context."
    )

    sources = [Source(**source) for source in rag["sources"]]
    generation = {"answer": Generation(**rag["generation"]), "news_sentiment": Generation(**news["generation"])}
    return AnalysisResponse(
        ticker=ticker,
        signal=signal,
        confidence=confidence,
        composite_score=composite,
        agent_scores=AgentScores(
            research=research["score"],
            news=news["score"],
            quant=quant["score"],
            rag=rag["score"],
        ),
        executive_summary=summary,
        grounded_answer=rag["answer"],
        reasoning=reasoning,
        risk_flags=risks,
        sources=sources,
        generation=generation,
        degraded=any(g.mode == "deterministic" and g.reason not in NOT_DEGRADED for g in generation.values()),
        data_as_of=DataAsOf(
            analysis_date=analysis_date,
            fundamentals_period_end=metrics["period_end"],
            latest_price_date=quant["price_date"],
            latest_filing_date=max((s.filed for s in sources), default=None),
            news_count=len(news["headlines"]),
        ),
    )
