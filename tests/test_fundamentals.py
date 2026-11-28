from datetime import date

from finsight.fundamentals import Fact, compute_metrics


def f(concept, start, end, value, filed, form="10-K"):
    return Fact(
        concept=concept,
        start=date.fromisoformat(start) if start else None,
        end=date.fromisoformat(end),
        value=value,
        form=form,
        filed=date.fromisoformat(filed),
    )


BASE = [
    f("RevenueFromContractWithCustomerExcludingAssessedTax", "2023-01-01", "2023-12-31", 100, "2024-02-15"),
    f("RevenueFromContractWithCustomerExcludingAssessedTax", "2024-01-01", "2024-12-31", 120, "2025-02-15"),
    f("GrossProfit", "2024-01-01", "2024-12-31", 60, "2025-02-15"),
    f("StockholdersEquity", None, "2024-12-31", 200, "2025-02-15"),
    f("LongTermDebt", None, "2024-12-31", 50, "2025-02-15"),
    f("NetCashProvidedByUsedInOperatingActivities", "2024-01-01", "2024-12-31", 30, "2025-02-15"),
    f("PaymentsToAcquirePropertyPlantAndEquipment", "2024-01-01", "2024-12-31", 6, "2025-02-15"),
]


def test_metrics_from_latest_annual_report():
    m = compute_metrics(BASE, date(2025, 6, 30))
    assert m["period_end"] == date(2024, 12, 31)
    assert m["revenue_growth"] == 20.0
    assert m["gross_margin"] == 50.0
    assert m["debt_to_equity"] == 0.25
    assert m["free_cash_flow_margin"] == 20.0


def test_facts_filed_after_as_of_are_invisible():
    m = compute_metrics(BASE, date(2025, 1, 31))
    assert m["period_end"] == date(2023, 12, 31)
    assert m["revenue_growth"] is None  # only one year was public then


def test_restatement_only_counts_after_its_filing_date():
    restated = BASE + [
        f(
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "2024-01-01",
            "2024-12-31",
            110,
            "2025-08-01",
            form="10-K/A",
        )
    ]
    assert compute_metrics(restated, date(2025, 6, 30))["revenue_growth"] == 20.0
    assert compute_metrics(restated, date(2025, 9, 1))["revenue_growth"] == 10.0


def test_concept_with_most_recent_period_wins():
    # The company stopped tagging "Revenues" years ago; the newer concept must win.
    facts = BASE + [
        f("Revenues", "2016-01-01", "2016-12-31", 999, "2017-02-15"),
        f("Revenues", "2017-01-01", "2017-12-31", 1, "2018-02-15"),
    ]
    assert compute_metrics(facts, date(2025, 6, 30))["revenue_growth"] == 20.0


def test_gross_margin_falls_back_to_cost_of_revenue():
    facts = [x for x in BASE if x.concept != "GrossProfit"] + [
        f("CostOfRevenue", "2024-01-01", "2024-12-31", 90, "2025-02-15")
    ]
    assert compute_metrics(facts, date(2025, 6, 30))["gross_margin"] == 25.0


def test_debt_falls_back_to_noncurrent_plus_current():
    facts = [x for x in BASE if x.concept != "LongTermDebt"] + [
        f("LongTermDebtNoncurrent", None, "2024-12-31", 40, "2025-02-15"),
        f("LongTermDebtCurrent", None, "2024-12-31", 20, "2025-02-15"),
    ]
    assert compute_metrics(facts, date(2025, 6, 30))["debt_to_equity"] == 0.3


def test_missing_inputs_are_none_not_guesses():
    facts = [x for x in BASE if x.concept in {"RevenueFromContractWithCustomerExcludingAssessedTax"}]
    m = compute_metrics(facts, date(2025, 6, 30))
    assert m["gross_margin"] is None
    assert m["debt_to_equity"] is None
    assert m["free_cash_flow_margin"] is None
    assert m["eps_growth"] is None


def test_quarterly_and_non_annual_forms_are_ignored():
    facts = BASE + [
        f(
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "2025-01-01",
            "2025-03-31",
            40,
            "2025-04-30",
            form="10-Q",
        ),
        f("RevenueFromContractWithCustomerExcludingAssessedTax", "2024-10-01", "2024-12-31", 35, "2025-02-15"),
    ]
    assert compute_metrics(facts, date(2025, 6, 30))["revenue_growth"] == 20.0


def test_no_facts_gives_empty_metrics():
    m = compute_metrics([], date(2025, 6, 30))
    assert m["period_end"] is None
    assert all(
        m[k] is None
        for k in ("revenue_growth", "gross_margin", "eps_growth", "debt_to_equity", "free_cash_flow_margin")
    )


def test_comparison_year_survives_a_concept_change():
    facts = [
        f("Revenues", "2023-01-01", "2023-12-31", 100, "2024-02-15"),
        f("RevenueFromContractWithCustomerExcludingAssessedTax", "2024-01-01", "2024-12-31", 120, "2025-02-15"),
    ]
    assert compute_metrics(facts, date(2025, 6, 30))["revenue_growth"] == 20.0


def test_concept_priority_wins_when_both_report_a_period():
    facts = BASE + [f("Revenues", "2024-01-01", "2024-12-31", 999, "2025-02-15")]
    assert compute_metrics(facts, date(2025, 6, 30))["revenue_growth"] == 20.0


def test_missing_capex_means_no_free_cash_flow_margin():
    facts = [x for x in BASE if x.concept != "PaymentsToAcquirePropertyPlantAndEquipment"]
    assert compute_metrics(facts, date(2025, 6, 30))["free_cash_flow_margin"] is None


def test_reported_zero_capex_is_used():
    facts = [x for x in BASE if x.concept != "PaymentsToAcquirePropertyPlantAndEquipment"] + [
        f("PaymentsToAcquirePropertyPlantAndEquipment", "2024-01-01", "2024-12-31", 0, "2025-02-15")
    ]
    assert compute_metrics(facts, date(2025, 6, 30))["free_cash_flow_margin"] == 25.0


def test_restatement_with_a_shifted_start_replaces_the_original():
    for order in (1, -1):
        restated = f(
            "RevenueFromContractWithCustomerExcludingAssessedTax", "2023-12-31", "2024-12-31", 150, "2025-08-01"
        )
        facts = (BASE + [restated])[::order]
        assert compute_metrics(facts, date(2025, 9, 1))["revenue_growth"] == 50.0
        assert compute_metrics(facts, date(2025, 6, 30))["revenue_growth"] == 20.0
