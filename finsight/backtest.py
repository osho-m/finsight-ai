"""Walk-forward backtest of the committee's signal, and the confidence calibration.

At each month-end the Research and Quant agents score every watchlist company
using only data available that day (point-in-time fundamentals and prices). The
outcome is the company's return over the next ``horizon`` trading days minus the
equal-weight watchlist average over the same window.

News and filing-evidence scores are held at a neutral 50: the database has no
historical news, and the filing score depends on the user's question. The backtest
therefore tests the fundamentals-plus-technicals core of the composite.

Run it, and write data/calibration.json, with:

    python -m finsight.backtest --start 2012-01-01
"""

import argparse
import json
import logging
import math
import os
from collections import defaultdict
from datetime import date
from pathlib import Path

from finsight import calibration, config, store
from finsight.agents import composite_score, decide_signal, heuristic_confidence, research_agent
from finsight.quant import InsufficientDataError, quant_agent

log = logging.getLogger(__name__)

HORIZON_DAYS = calibration.LIVE_HORIZON_DAYS
HOLD_BAND_PCT = 5.0
NEUTRAL = 50
TRAIN_SHARE = 0.7
ALL_HISTORY = 1_000_000


def month_ends(trading_days: list[date], start: date, end: date) -> list[date]:
    """The last trading day of each month between start and end."""
    last: dict[tuple[int, int], date] = {}
    for day in trading_days:
        if start <= day <= end:
            last[(day.year, day.month)] = max(day, last.get((day.year, day.month), day))
    return sorted(last.values())


def run(tickers: list[str], start: date, end: date | None = None, horizon: int = HORIZON_DAYS) -> list[dict]:
    """One observation per ticker and month-end whose outcome is already known."""
    histories = {}
    for ticker in tickers:
        # Ratios of adjusted closes are total returns whatever the adjustment date,
        # so one read per ticker serves every outcome window.
        prices = store.get_prices(ticker, as_of=end, days=ALL_HISTORY)
        days = list(prices["date"])
        histories[ticker] = (days, list(prices["adj_close"].astype(float)), {d: i for i, d in enumerate(days)})
    calendar = sorted({d for days, _, _ in histories.values() for d in days})
    if not calendar:
        return []
    observations = []
    for day in month_ends(calendar, start, end or calendar[-1]):
        for ticker, (days, closes, position) in histories.items():
            i = position.get(day)
            if i is None:
                continue
            if i + horizon >= len(days):
                continue
            try:
                quant = quant_agent(ticker, day)
            except InsufficientDataError:
                continue
            research = research_agent(ticker, day)
            composite = composite_score(research["score"], NEUTRAL, quant["score"], NEUTRAL)
            observations.append(
                {
                    "date": day,
                    "ticker": ticker,
                    "research": research["score"],
                    "quant": quant["score"],
                    "composite": composite,
                    "signal": decide_signal(composite),
                    "forward_return": closes[i + horizon] / closes[i] - 1,
                    "outcome_date": days[i + horizon],
                }
            )
    return add_excess(observations)


def add_excess(observations: list[dict]) -> list[dict]:
    """Excess return over the equal-weight average of the tickers scored that day.
    Days with a single ticker have no peer group and are dropped.

    ``label_date`` is the latest outcome date among the peers: a ticker missing a
    session ends its window later than the rest, and the excess label depends on
    every peer's window, so the label is only known once all of them have ended."""
    by_date = defaultdict(list)
    for obs in observations:
        by_date[obs["date"]].append(obs)
    kept = []
    for group in by_date.values():
        if len(group) < 2:
            continue
        mean = sum(o["forward_return"] for o in group) / len(group)
        label_date = max(o["outcome_date"] for o in group)
        for obs in group:
            kept.append({**obs, "excess_return": obs["forward_return"] - mean, "label_date": label_date})
    return sorted(kept, key=lambda o: (o["date"], o["ticker"]))


def is_right(obs: dict, band_pct: float = HOLD_BAND_PCT) -> bool:
    excess = obs["excess_return"]
    if obs["signal"] == "BUY":
        return excess > 0
    if obs["signal"] == "SELL":
        return excess < 0
    return abs(excess) * 100 <= band_pct


def fit(observations: list[dict], band_pct: float = HOLD_BAND_PCT) -> dict:
    curve = calibration.fit_curve(
        [o["composite"] for o in observations], [o["excess_return"] > 0 for o in observations]
    )
    holds = [o for o in observations if o["signal"] == "HOLD"]
    hits = sum(is_right(o, band_pct) for o in holds)
    hold_hit_rate = (hits + calibration.PRIOR_WEIGHT * 0.5) / (len(holds) + calibration.PRIOR_WEIGHT)
    return {"curve": curve, "hold_hit_rate": round(hold_hit_rate, 4)}


def _rank(values: list[float]) -> list[float]:
    order = sorted(range(len(values)), key=values.__getitem__)
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2
        i = j + 1
    return ranks


def spearman(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) < 3:
        return None
    rx, ry = _rank(xs), _rank(ys)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry, strict=True))
    var = math.sqrt(sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry))
    return None if var == 0 else cov / var


def signal_stats(observations: list[dict], band_pct: float = HOLD_BAND_PCT) -> dict:
    stats = {}
    for signal in ("BUY", "HOLD", "SELL"):
        group = [o for o in observations if o["signal"] == signal]
        if not group:
            stats[signal] = {"count": 0}
            continue
        stats[signal] = {
            "count": len(group),
            "hit_rate": round(sum(is_right(o, band_pct) for o in group) / len(group), 4),
            "mean_excess_pct": round(sum(o["excess_return"] for o in group) / len(group) * 100, 3),
        }
    return stats


def reliability(predicted: list[float], outcomes: list[bool]) -> list[dict]:
    bins = defaultdict(list)
    for p, o in zip(predicted, outcomes, strict=True):
        bins[min(int(p * 10), 9)].append((p, o))
    return [
        {
            "range": f"{b * 10}-{b * 10 + 10}%",
            "count": len(items),
            "mean_predicted": round(sum(p for p, _ in items) / len(items), 4),
            "observed": round(sum(o for _, o in items) / len(items), 4),
        }
        for b, items in sorted(bins.items())
    ]


def brier(predicted: list[float], outcomes: list[bool]) -> float | None:
    if not predicted:
        return None
    return round(sum((p - o) ** 2 for p, o in zip(predicted, outcomes, strict=True)) / len(predicted), 4)


def evaluate(observations: list[dict], band_pct: float = HOLD_BAND_PCT) -> dict:
    """Out-of-sample check: fit on the earliest TRAIN_SHARE of dates, score the rest.
    Training rows whose label needs a peer outcome after the split are dropped, so no test-period
    return leaks into the fit."""
    dates = sorted({o["date"] for o in observations})
    if len(dates) < 4:
        return {"note": "too few dates for an out-of-sample split"}
    split = dates[int(len(dates) * TRAIN_SHARE)]
    train = [o for o in observations if o["label_date"] < split]
    test = [o for o in observations if o["date"] >= split]
    model = fit(train, band_pct)
    outcomes = [is_right(o, band_pct) for o in test]
    calibrated = [
        calibration.probability_right(o["signal"], o["composite"], model["curve"], model["hold_hit_rate"]) for o in test
    ]
    heuristic = [heuristic_confidence(o["composite"]) / 100 for o in test]
    return {
        "train": {"from": str(train[0]["date"]) if train else None, "count": len(train)},
        "test": {"from": str(split), "to": str(test[-1]["date"]), "count": len(test)},
        "brier_calibrated": brier(calibrated, outcomes),
        "brier_heuristic": brier(heuristic, outcomes),
        "reliability_calibrated": reliability(calibrated, outcomes),
        "reliability_heuristic": reliability(heuristic, outcomes),
        "test_signals": signal_stats(test, band_pct),
    }


def build_report(observations: list[dict], horizon: int = HORIZON_DAYS, band_pct: float = HOLD_BAND_PCT) -> dict:
    if not observations:
        raise ValueError("no backtest observations: check that prices and fundamentals are loaded")
    by_date = defaultdict(list)
    for o in observations:
        by_date[o["date"]].append(o)
    daily_ic = [
        ic
        for group in by_date.values()
        if (ic := spearman([o["composite"] for o in group], [o["excess_return"] for o in group])) is not None
    ]
    stats = signal_stats(observations, band_pct)
    spread = None
    if stats["BUY"]["count"] and stats["SELL"]["count"]:
        spread = round(stats["BUY"]["mean_excess_pct"] - stats["SELL"]["mean_excess_pct"], 3)
    return {
        "version": 1,
        "horizon_days": horizon,
        "hold_band_pct": band_pct,
        "start": str(observations[0]["date"]),
        "end": str(observations[-1]["date"]),
        "fitted_through": str(max(o["label_date"] for o in observations)),
        "n": len(observations),
        "tickers": sorted({o["ticker"] for o in observations}),
        "neutral_inputs": ["news", "rag"],
        **fit(observations, band_pct),
        "signals": stats,
        "buy_minus_sell_excess_pct": spread,
        "mean_rank_ic": round(sum(daily_ic) / len(daily_ic), 4) if daily_ic else None,
        "evaluation": evaluate(observations, band_pct),
    }


def write_report(report: dict, out: str) -> None:
    """Write to a temporary file beside ``out``, then swap it in, so a running
    server that reloads the report never reads a half-written file."""
    target = Path(out)
    tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as file:
            json.dump(report, file, indent=2)
            file.write("\n")
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> dict:
    parser = argparse.ArgumentParser(description="Backtest the committee signal and fit calibrated confidence.")
    parser.add_argument("--start", type=date.fromisoformat, default=date(2012, 1, 1))
    parser.add_argument("--end", type=date.fromisoformat, default=None)
    parser.add_argument("--horizon", type=int, default=HORIZON_DAYS)
    parser.add_argument("--tickers", default=",".join(config.watchlist()))
    parser.add_argument("--out", default=str(calibration.path()))
    args = parser.parse_args(argv)
    tickers = [t.strip().upper() for t in args.tickers.split(",") if t.strip()]
    observations = run(tickers, args.start, args.end, args.horizon)
    report = build_report(observations, args.horizon)
    with open(args.out, "w", encoding="utf-8") as file:
        json.dump(report, file, indent=2)
        file.write("\n")
    calibration.load.cache_clear()
    evaluation = report["evaluation"]
    print(f"{report['n']} observations, {report['start']} to {report['end']}, {len(report['tickers'])} tickers")
    for signal, s in report["signals"].items():
        if s["count"]:
            print(f"  {signal}: {s['count']} calls, hit rate {s['hit_rate']:.1%}, mean excess {s['mean_excess_pct']}%")
    print(f"  BUY minus SELL excess: {report['buy_minus_sell_excess_pct']}%  mean rank IC: {report['mean_rank_ic']}")
    print(
        f"  out-of-sample Brier: calibrated {evaluation.get('brier_calibrated')} "
        f"vs heuristic {evaluation.get('brier_heuristic')} (lower is better)"
    )
    print(f"Wrote {args.out}")
    return report


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
