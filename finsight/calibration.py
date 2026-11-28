"""Calibrated confidence: the chance a signal is right, learned from the backtest.

The backtest (finsight.backtest) records, for past month-ends, each company's
composite score and how it then did against the rest of the watchlist. From those
outcomes this module fits P(outperform | composite score) with isotonic regression,
so a higher composite never means a lower chance. A signal's confidence is then:

- BUY: P(outperform)
- SELL: 1 - P(outperform)
- HOLD: the share of past HOLD calls whose excess return stayed inside the band

The calibration only applies to analysis dates on or after ``fitted_through``, the
last date whose outcome it used. Earlier dates get the heuristic, so a past-dated
analysis never sees outcomes from its own future.
"""

import json
import os
from datetime import date
from functools import lru_cache
from pathlib import Path

from finsight import config

# Pseudo-observations at 50% added to each isotonic block, so a block built from a
# handful of outcomes cannot claim near-certainty.
PRIOR_WEIGHT = 20.0


def path() -> Path:
    return Path(os.getenv("FINSIGHT_CALIBRATION_PATH") or config.DATA_DIR / "calibration.json")


@lru_cache(maxsize=1)
def load() -> dict | None:
    file = path()
    if not file.exists():
        return None
    data = json.loads(file.read_text(encoding="utf-8"))
    data["fitted_through"] = date.fromisoformat(data["fitted_through"])
    return data


def _pav(points: list[tuple[float, float, float]]) -> list[list[float]]:
    """Pool-adjacent-violators on (x, y, weight) sorted by x. Returns blocks of
    [x_sum, y_sum, weight] whose means y_sum/weight never decrease."""
    blocks: list[list[float]] = []
    for x, y, w in points:
        blocks.append([x * w, y * w, w])
        while len(blocks) > 1 and blocks[-2][1] / blocks[-2][2] > blocks[-1][1] / blocks[-1][2]:
            last = blocks.pop()
            for i in range(3):
                blocks[-1][i] += last[i]
    return blocks


def fit_curve(scores: list[float], outcomes: list[bool]) -> list[list[float]]:
    """Monotone curve of P(outcome) against score, as [score, probability] knots."""
    if not scores:
        return []
    raw = _pav(sorted((float(s), 1.0 if o else 0.0, 1.0) for s, o in zip(scores, outcomes, strict=True)))
    # Shrink each block toward 50%, then pool again in case shrinking broke the order.
    shrunk = [
        (x_sum / w, (y_sum + PRIOR_WEIGHT * 0.5) / (w + PRIOR_WEIGHT), w + PRIOR_WEIGHT) for x_sum, y_sum, w in raw
    ]
    return [[round(x_sum / w, 3), round(y_sum / w, 4)] for x_sum, y_sum, w in _pav(shrunk)]


def predict(curve: list[list[float]], score: float) -> float:
    """Linear interpolation between knots, flat beyond the ends."""
    if not curve:
        return 0.5
    if score <= curve[0][0]:
        return curve[0][1]
    for (x0, p0), (x1, p1) in zip(curve, curve[1:], strict=False):
        if score <= x1:
            return p0 if x1 == x0 else p0 + (p1 - p0) * (score - x0) / (x1 - x0)
    return curve[-1][1]


def probability_right(signal: str, composite: float, curve: list[list[float]], hold_hit_rate: float) -> float:
    if signal == "BUY":
        return predict(curve, composite)
    if signal == "SELL":
        return 1.0 - predict(curve, composite)
    return hold_hit_rate


def confidence(signal: str, composite: int, analysis_date: date) -> int | None:
    """Calibrated confidence in percent, or None when no calibration covers analysis_date."""
    data = load()
    if data is None or analysis_date < data["fitted_through"]:
        return None
    p = probability_right(signal, composite, data["curve"], data["hold_hit_rate"])
    return min(max(int(round(p * 100)), 1), 99)


def explain(signal: str, method: str) -> str:
    data = load()
    if method == "calibrated" and data is not None:
        right = {"BUY": "beat", "SELL": "lagged", "HOLD": f"stayed within ±{data['hold_band_pct']:g}% of"}[signal]
        return (
            f"Confidence is calibrated on {data['n']} backtest observations through {data['fitted_through']}: "
            f"the estimated share of past {signal} calls at this composite score whose stock {right} "
            f"the watchlist average over the next {data['horizon_days']} trading days."
        )
    return (
        "Confidence is a heuristic based on the composite's distance from neutral; no backtest calibration "
        "covers this analysis date."
    )
