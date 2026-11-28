from datetime import date
from typing import Literal

from pydantic import BaseModel, Field


class Company(BaseModel):
    ticker: str
    name: str
    sector: str
    description: str


class AnalysisRequest(BaseModel):
    ticker: str = Field(..., min_length=1, max_length=16, examples=["AAPL"])
    question: str = Field(
        default="What are the main upside and downside risks?",
        max_length=500,
        examples=["Should this company be considered for a medium-risk growth portfolio?"],
    )
    as_of: date | None = Field(
        default=None,
        description=(
            "Analyze with only the data available on this date. Defaults to the latest trading day in the database."
        ),
        examples=["2025-06-30"],
    )


class AgentScores(BaseModel):
    research: int
    news: int
    quant: int
    rag: int


class Source(BaseModel):
    ref: int
    form: str
    filed: date
    section: str
    url: str
    excerpt: str
    relevance: float


class Generation(BaseModel):
    """How a piece of text was produced. ``reason`` says why the LLM was not used."""

    mode: Literal["llm", "deterministic"]
    reason: str | None = None
    model: str | None = None
    provider: str | None = None
    via_gateway: bool = False
    fallback_used: bool = False
    attempts: list[str] = []
    latency_ms: float | None = None


class DataAsOf(BaseModel):
    analysis_date: date
    fundamentals_period_end: date | None
    latest_price_date: date
    latest_filing_date: date | None
    news_count: int


class AnalysisResponse(BaseModel):
    ticker: str
    signal: str
    confidence: int = Field(description="Estimated chance, in percent, that the signal is right over the next month.")
    confidence_method: Literal["calibrated", "heuristic"] = Field(
        default="heuristic",
        description=(
            "'calibrated' when the confidence comes from the backtest calibration fitted on outcomes known "
            "by the analysis date; 'heuristic' otherwise."
        ),
    )
    composite_score: int
    agent_scores: AgentScores
    executive_summary: str
    grounded_answer: str
    reasoning: list[str]
    risk_flags: list[str]
    sources: list[Source] = []
    generation: dict[str, Generation]
    degraded: bool = Field(description="True when a configured LLM failed and deterministic output was used instead.")
    data_as_of: DataAsOf


class CompanyListResponse(BaseModel):
    companies: list[Company]
