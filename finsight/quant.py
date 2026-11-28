from datetime import date

import numpy as np
import pandas as pd

from finsight.store import get_company, get_prices

MIN_TRADING_DAYS = 30


class InsufficientDataError(LookupError):
    pass


def get_price_frame(ticker: str, as_of: date | None = None) -> pd.DataFrame:
    """Daily prices up to as_of. Indicators use the close adjusted point-in-time:
    only splits and dividends known on as_of are applied."""
    get_company(ticker)
    prices = get_prices(ticker, as_of)
    if len(prices) < MIN_TRADING_DAYS:
        raise InsufficientDataError(
            f"Only {len(prices)} trading days of prices for {ticker.upper()} on or before {as_of or 'today'}"
        )
    frame = pd.DataFrame({"date": pd.to_datetime(prices["date"]), "close": prices["adj_close"].astype(float)})
    frame["return"] = frame["close"].pct_change().fillna(0)
    frame["sma_20"] = frame["close"].rolling(20, min_periods=1).mean()
    frame["sma_50"] = frame["close"].rolling(50, min_periods=1).mean()
    return frame


def rsi(values: pd.Series, window: int = 14) -> float:
    delta = values.diff().fillna(0)
    gain = delta.clip(lower=0).rolling(window, min_periods=1).mean()
    loss = -delta.clip(upper=0).rolling(window, min_periods=1).mean()
    rs = gain / loss.replace(0, np.nan)
    score = 100 - (100 / (1 + rs))
    return float(score.fillna(50).iloc[-1])


def quant_agent(ticker: str, as_of: date | None = None) -> dict:
    frame = get_price_frame(ticker, as_of)
    latest = frame.iloc[-1]
    first = frame.iloc[0]
    momentum = ((latest["close"] / first["close"]) - 1) * 100
    realized_vol = frame["return"].std() * np.sqrt(252) * 100
    current_rsi = rsi(frame["close"])
    trend_positive = latest["sma_20"] > latest["sma_50"]
    drawdown = ((frame["close"] / frame["close"].cummax()) - 1).min() * 100

    score = 50
    score += min(max(momentum, -25), 25) * 0.7
    score += 12 if trend_positive else -8
    score += 8 if 40 <= current_rsi <= 70 else -6
    score -= max(realized_vol - 25, 0) * 0.4
    score += max(drawdown, -35) * 0.2
    score = int(round(min(max(score, 0), 100)))

    return {
        "score": score,
        "momentum": round(momentum, 2),
        "volatility": round(realized_vol, 2),
        "rsi": round(current_rsi, 2),
        "trend": "positive" if trend_positive else "negative",
        "max_drawdown": round(drawdown, 2),
        "price_date": latest["date"].date(),
    }
