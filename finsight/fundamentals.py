"""Point-in-time fundamental metrics computed from raw XBRL facts.

Only facts filed on or before ``as_of`` are used. When a period was restated, the
latest filing on or before ``as_of`` wins, so a restatement only shows up after its
filing date. Missing inputs give ``None`` instead of a guessed number.
"""

from dataclasses import dataclass
from datetime import date

# For each metric, candidate XBRL concepts in priority order. Companies switch concepts
# over time (Apple's "Revenues" stops in 2018), so values are merged per period.
REVENUE = [
    "RevenueFromContractWithCustomerExcludingAssessedTax",
    "Revenues",
    "SalesRevenueNet",
    "RevenuesNetOfInterestExpense",
]
GROSS_PROFIT = ["GrossProfit"]
COST_OF_REVENUE = ["CostOfRevenue", "CostOfGoodsAndServicesSold"]
EPS = ["EarningsPerShareDiluted", "EarningsPerShareBasic"]
EQUITY = [
    "StockholdersEquity",
    "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest",
]
# Total long-term debt including current maturities, or else noncurrent + current parts.
LONG_TERM_DEBT = ["LongTermDebt", "LongTermDebtAndCapitalLeaseObligationsIncludingCurrentMaturities"]
LONG_TERM_DEBT_NONCURRENT = ["LongTermDebtNoncurrent", "LongTermDebtAndCapitalLeaseObligations"]
LONG_TERM_DEBT_CURRENT = ["LongTermDebtCurrent"]
OPERATING_CASH_FLOW = ["NetCashProvidedByUsedInOperatingActivities"]
CAPEX = ["PaymentsToAcquirePropertyPlantAndEquipment"]

CONCEPTS = sorted(
    set(
        REVENUE
        + GROSS_PROFIT
        + COST_OF_REVENUE
        + EPS
        + EQUITY
        + LONG_TERM_DEBT
        + LONG_TERM_DEBT_NONCURRENT
        + LONG_TERM_DEBT_CURRENT
        + OPERATING_CASH_FLOW
        + CAPEX
    )
)

ANNUAL_FORMS = {"10-K", "10-K/A", "20-F", "20-F/A", "40-F"}


@dataclass(frozen=True)
class Fact:
    concept: str
    start: date | None
    end: date
    value: float
    form: str
    filed: date


def _is_annual_duration(fact: Fact) -> bool:
    return fact.start is not None and 350 <= (fact.end - fact.start).days <= 380


def _point_in_time(facts: list[Fact], as_of: date) -> dict[str, dict[tuple, Fact]]:
    """Per concept, the latest-filed annual fact for each period, as known on as_of."""
    out: dict[str, dict[tuple, Fact]] = {}
    for fact in facts:
        if fact.filed > as_of or fact.form not in ANNUAL_FORMS:
            continue
        if fact.start is not None and not _is_annual_duration(fact):
            continue
        key = (fact.start, fact.end)
        periods = out.setdefault(fact.concept, {})
        current = periods.get(key)
        if current is None or fact.filed > current.filed:
            periods[key] = fact
    return out


def _series(pit: dict[str, dict[tuple, Fact]], candidates: list[str]) -> dict[date, float]:
    """Values by period end, merged across candidate concepts.

    Companies switch concepts over time, so each period takes the value of the
    first candidate (in list order) that reports it. A year reported under an old
    concept still serves as the comparison year for one reported under a new one."""
    merged: dict[date, float] = {}
    for concept in candidates:
        # A restatement can change a period's start but keep its end: the latest filing wins.
        latest: dict[date, Fact] = {}
        for fact in (pit.get(concept) or {}).values():
            current = latest.get(fact.end)
            if current is None or fact.filed > current.filed:
                latest[fact.end] = fact
        for end, fact in latest.items():
            merged.setdefault(end, fact.value)
    return merged


def _pct_change(series: dict[date, float]) -> float | None:
    if len(series) < 2:
        return None
    ends = sorted(series)
    latest, prior = series[ends[-1]], series[ends[-2]]
    # The prior value must be about one year earlier and non-zero to make sense.
    if not 330 <= (ends[-1] - ends[-2]).days <= 400 or prior == 0:
        return None
    return (latest - prior) / abs(prior) * 100


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 2)


def compute_metrics(facts: list[Fact], as_of: date) -> dict:
    """Return the research agent's inputs as known on ``as_of``."""
    pit = _point_in_time(facts, as_of)

    revenue = _series(pit, REVENUE)
    gross = _series(pit, GROSS_PROFIT)
    cost = _series(pit, COST_OF_REVENUE)
    eps = _series(pit, EPS)
    equity = _series(pit, EQUITY)
    debt = _series(pit, LONG_TERM_DEBT)
    debt_noncurrent = _series(pit, LONG_TERM_DEBT_NONCURRENT)
    debt_current = _series(pit, LONG_TERM_DEBT_CURRENT)
    ocf = _series(pit, OPERATING_CASH_FLOW)
    capex = _series(pit, CAPEX)

    period_end = max(revenue) if revenue else None
    latest_revenue = revenue.get(period_end) if period_end else None

    gross_margin = None
    if latest_revenue:
        if period_end in gross:
            gross_margin = gross[period_end] / latest_revenue * 100
        elif period_end in cost:
            gross_margin = (latest_revenue - cost[period_end]) / latest_revenue * 100

    total_debt = None
    if period_end in debt:
        total_debt = debt[period_end]
    elif period_end in debt_noncurrent:
        total_debt = debt_noncurrent[period_end] + debt_current.get(period_end, 0.0)

    debt_to_equity = None
    if total_debt is not None and equity.get(period_end):
        debt_to_equity = total_debt / equity[period_end]

    fcf_margin = None
    # A missing capex fact is not zero capex, so both inputs must be reported.
    if latest_revenue and period_end in ocf and period_end in capex:
        fcf_margin = (ocf[period_end] - capex[period_end]) / latest_revenue * 100

    return {
        "period_end": period_end,
        "revenue": latest_revenue,
        "revenue_growth": _round(_pct_change(revenue)),
        "gross_margin": _round(gross_margin),
        "eps_growth": _round(_pct_change(eps)),
        "debt_to_equity": _round(debt_to_equity),
        "free_cash_flow_margin": _round(fcf_margin),
    }
