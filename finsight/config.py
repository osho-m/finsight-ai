"""Runtime settings, read from environment variables."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
SNAPSHOT_DIR = DATA_DIR / "snapshot"

DEFAULT_WATCHLIST = ["AAPL", "MSFT", "NVDA", "AMZN", "JPM", "JNJ", "CVX", "WMT", "CAT", "TSLA"]

# SEC asks automated clients to identify themselves ("Company Name contact@domain").
# Set SEC_USER_AGENT to your own name and email before running ingestion.
DEFAULT_SEC_USER_AGENT = "FinSight-AI research demo admin@example.com"


def database_url() -> str:
    return os.getenv("DATABASE_URL") or f"sqlite:///{(DATA_DIR / 'finsight.db').as_posix()}"


def sec_user_agent() -> str:
    return os.getenv("SEC_USER_AGENT") or DEFAULT_SEC_USER_AGENT


def finnhub_api_key() -> str | None:
    return os.getenv("FINNHUB_API_KEY") or None


def watchlist() -> list[str]:
    raw = os.getenv("FINSIGHT_WATCHLIST")
    if not raw:
        return list(DEFAULT_WATCHLIST)
    return [item.strip().upper() for item in raw.split(",") if item.strip()]
