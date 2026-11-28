import json
from datetime import date

import pytest
from fastapi.testclient import TestClient

from api import app
from finsight import backtest, calibration
from finsight.agents import run_investment_committee


def test_fit_curve_is_monotone_and_shrunk():
    scores = [30, 35, 40, 45, 50, 55, 60, 65, 70, 75] * 10
    # Mostly losers at low scores, mostly winners at high ones, with one inversion.
    outcomes = [s >= 55 or s == 35 for s in scores]
    curve = calibration.fit_curve(scores, outcomes)
    probs = [p for _, p in curve]
    assert probs == sorted(probs)
    # The prior keeps every block away from 0% and 100%.
    assert 0 < probs[0] < 0.5 < probs[-1] < 1


def test_predict_interpolates_and_clamps():
    curve = [[40.0, 0.4], [60.0, 0.6]]
    assert calibration.predict(curve, 30) == 0.4
    assert calibration.predict(curve, 50) == pytest.approx(0.5)
    assert calibration.predict(curve, 90) == 0.6
    assert calibration.predict([], 50) == 0.5


def test_month_ends_picks_last_trading_day():
    days = [date(2024, 1, 30), date(2024, 1, 31), date(2024, 2, 28), date(2024, 2, 29), date(2024, 3, 1)]
    assert backtest.month_ends(days, date(2024, 1, 1), date(2024, 2, 29)) == [date(2024, 1, 31), date(2024, 2, 29)]


def test_add_excess_is_relative_to_peers_and_drops_lone_dates():
    obs = [
        {"date": date(2024, 1, 31), "ticker": "A", "forward_return": 0.10, "outcome_date": date(2024, 3, 1)},
        {"date": date(2024, 1, 31), "ticker": "B", "forward_return": 0.00, "outcome_date": date(2024, 3, 1)},
        {"date": date(2024, 2, 29), "ticker": "A", "forward_return": 0.05, "outcome_date": date(2024, 3, 29)},
    ]
    kept = backtest.add_excess(obs)
    assert [(o["ticker"], round(o["excess_return"], 4)) for o in kept] == [("A", 0.05), ("B", -0.05)]


def test_is_right_per_signal():
    assert backtest.is_right({"signal": "BUY", "excess_return": 0.01})
    assert backtest.is_right({"signal": "SELL", "excess_return": -0.01})
    assert backtest.is_right({"signal": "HOLD", "excess_return": 0.04})
    assert not backtest.is_right({"signal": "HOLD", "excess_return": 0.06})


def test_spearman():
    assert backtest.spearman([1, 2, 3, 4], [10, 20, 30, 40]) == pytest.approx(1.0)
    assert backtest.spearman([1, 2, 3, 4], [4, 3, 2, 1]) == pytest.approx(-1.0)
    assert backtest.spearman([1, 1, 1], [1, 2, 3]) is None


def _synthetic(n_dates: int = 20) -> list[dict]:
    obs = []
    for m in range(n_dates):
        day = date(2015 + m // 12, m % 12 + 1, 28)
        for k, composite in enumerate((40, 55, 75)):
            obs.append(
                {
                    "date": day,
                    "ticker": f"T{k}",
                    "composite": composite,
                    "signal": backtest.decide_signal(composite),
                    "forward_return": (composite - 55) / 1000 + (0.01 if m % 3 == 0 else 0),
                    "outcome_date": date(2015 + (m + 1) // 12, (m + 1) % 12 + 1, 27),
                }
            )
    return backtest.add_excess(obs)


def test_evaluate_trains_only_on_outcomes_before_the_split():
    obs = _synthetic()
    evaluation = backtest.evaluate(obs)
    split = date.fromisoformat(evaluation["test"]["from"])
    train_count = sum(o["label_date"] < split for o in obs)
    assert evaluation["train"]["count"] == train_count
    assert evaluation["brier_calibrated"] is not None


def test_report_and_calibrated_confidence(tmp_path, monkeypatch):
    report = backtest.build_report(_synthetic())
    assert report["signals"]["BUY"]["hit_rate"] == 1.0
    assert report["buy_minus_sell_excess_pct"] > 0
    file = tmp_path / "calibration.json"
    file.write_text(json.dumps(report), encoding="utf-8")
    monkeypatch.setenv("FINSIGHT_CALIBRATION_PATH", str(file))
    calibration.load.cache_clear()

    fitted = date.fromisoformat(report["fitted_through"])
    assert calibration.confidence("BUY", 80, fitted) > 50
    assert calibration.confidence("SELL", 30, fitted) > 50
    # Dates before the fit window must not use it: those outcomes were still in the future.
    assert calibration.confidence("BUY", 80, date(2015, 1, 1)) is None


def test_committee_uses_calibration_only_after_fit_window(tmp_path, monkeypatch):
    report = backtest.build_report(_synthetic())
    report["fitted_through"] = "2025-01-31"
    file = tmp_path / "calibration.json"
    file.write_text(json.dumps(report), encoding="utf-8")
    monkeypatch.setenv("FINSIGHT_CALIBRATION_PATH", str(file))
    calibration.load.cache_clear()

    after = run_investment_committee("TEST", "risks?", date(2025, 6, 30))
    assert after.confidence_method == "calibrated"
    assert "calibrated on" in after.reasoning[-1]
    before = run_investment_committee("TEST", "risks?", date(2024, 12, 31))
    assert before.confidence_method == "heuristic"


def test_run_on_test_database():
    obs = backtest.run(["TEST"], date(2025, 1, 1), horizon=5)
    # A single ticker has no peer group, so every observation is dropped.
    assert obs == []


def test_backtest_endpoint_404_without_report():
    response = TestClient(app).get("/backtest")
    assert response.status_code == 404


def test_equal_scores_are_pooled_before_shrinking():
    curve = calibration.fit_curve([75] * 100, [True] * 100)
    # One block of 100 wins plus the prior: (100 + 10) / (100 + 20).
    assert curve == [[75.0, pytest.approx(110 / 120, abs=1e-4)]]


def test_label_date_waits_for_every_peer():
    obs = [
        {"date": date(2024, 1, 31), "ticker": "A", "forward_return": 0.1, "outcome_date": date(2024, 3, 1)},
        {"date": date(2024, 1, 31), "ticker": "B", "forward_return": 0.0, "outcome_date": date(2024, 3, 4)},
    ]
    assert {o["label_date"] for o in backtest.add_excess(obs)} == {date(2024, 3, 4)}


def test_other_horizon_does_not_drive_confidence(tmp_path, monkeypatch):
    report = backtest.build_report(_synthetic(), horizon=63)
    file = tmp_path / "calibration.json"
    file.write_text(json.dumps(report), encoding="utf-8")
    monkeypatch.setenv("FINSIGHT_CALIBRATION_PATH", str(file))
    assert calibration.load()["horizon_days"] == 63
    assert calibration.confidence("BUY", 80, date(2030, 1, 1)) is None


def test_load_picks_up_a_report_written_later(tmp_path, monkeypatch):
    file = tmp_path / "calibration.json"
    monkeypatch.setenv("FINSIGHT_CALIBRATION_PATH", str(file))
    assert calibration.load() is None
    file.write_text(json.dumps(backtest.build_report(_synthetic())), encoding="utf-8")
    assert calibration.load() is not None


def test_write_report_replaces_atomically(tmp_path):
    out = tmp_path / "calibration.json"
    out.write_text("old", encoding="utf-8")
    backtest.write_report({"n": 1}, str(out))
    assert json.loads(out.read_text(encoding="utf-8")) == {"n": 1}
    assert [p.name for p in tmp_path.iterdir()] == ["calibration.json"]
