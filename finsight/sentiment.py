"""Headline sentiment: an LLM classifier when one is configured, else a finance lexicon.

Each headline gets a label in {-1, 0, +1}. The news score is a recency-weighted
average (half-life one week) mapped onto 10-90, with 50 meaning neutral or no news.
"""

import re
from datetime import datetime

from finsight import llm

HALF_LIFE_DAYS = 7.0

POSITIVE = frozenset(
    """beat beats beating record records surge surges soar soars jump jumps rally rallies gain gains rise rises
    rising climb climbs upgrade upgraded upgrades outperform outperforms raise raises raised boost boosts
    strong stronger strength growth grow grows expand expands expansion win wins won award awarded approval
    approved approves launch launches partnership deal contract profit profitable profits rebound recovers
    recovery optimistic bullish dividend buyback exceeds exceeded tops topped accelerates momentum resilient
    breakthrough milestone share-gain gains""".split()
)

NEGATIVE = frozenset(
    """miss misses missed plunge plunges plunged slump slumps fall falls fell drop drops dropped decline declines
    declining sink sinks tumble tumbles slide slides downgrade downgraded downgrades cut cuts cutting lawsuit
    sued sues probe investigation recall recalls fine fined penalty loss losses weak weaker weakness warning
    warns warned delay delays delayed shortage layoffs layoff bankruptcy default risk risks concern concerns
    fears fear bearish selloff sell-off halt halts halted ban banned tariff tariffs slowdown slows slowing
    pressure squeeze squeezes antitrust scrutiny crash""".split()
)

NEGATORS = frozenset("not no never without fails fail failed lacks".split())


def lexicon_label(headline: str) -> int:
    words = re.findall(r"[a-z][a-z\-']*", headline.lower())
    total = 0
    for index, word in enumerate(words):
        polarity = 1 if word in POSITIVE else -1 if word in NEGATIVE else 0
        if polarity and any(w in NEGATORS for w in words[max(0, index - 3) : index]):
            polarity = -polarity
        total += polarity
    return (total > 0) - (total < 0)


LABELS = {"positive": 1, "negative": -1, "neutral": 0}


def parse_llm_labels(text: str, count: int) -> list[int] | None:
    """Labels from lines like '3. negative'. None unless every headline got exactly one."""
    found: dict[int, int] = {}
    for number, label in re.findall(r"(?im)^\s*\[?(\d+)[\].):\-]*\s*\**(positive|negative|neutral)\b", text):
        index = int(number)
        if 1 <= index <= count and index not in found:
            found[index] = LABELS[label.lower()]
    if len(found) != count:
        return None
    return [found[i] for i in range(1, count + 1)]


def llm_labels(headlines: list[str]) -> tuple[list[int], dict]:
    listing = "\n".join(f"{i}. {h}" for i, h in enumerate(headlines, start=1))
    result = llm.chat(
        [
            {
                "role": "system",
                "content": (
                    "Classify the sentiment of each news headline for the company's shareholders. "
                    "Reply with one line per headline in the form "
                    "'<number>. <positive|negative|neutral>' and nothing else."
                ),
            },
            {"role": "user", "content": listing},
        ],
        max_tokens=12 * len(headlines) + 20,
        temperature=0.0,
    )
    labels = parse_llm_labels(result.text, len(headlines))
    if labels is None:
        raise llm.LLMUnavailable("LLM sentiment reply could not be parsed")
    return labels, {
        "mode": "llm",
        "model": result.model,
        "provider": result.provider,
        "via_gateway": result.via_gateway,
        "fallback_used": result.fallback_used,
        "attempts": result.attempts,
        "latency_ms": result.latency_ms,
    }


def recency_weight(published_at: datetime, as_of_end: datetime) -> float:
    age_days = max((as_of_end - published_at).total_seconds() / 86400, 0.0)
    return 0.5 ** (age_days / HALF_LIFE_DAYS)


def score_headlines(items: list[dict], as_of_end: datetime) -> dict:
    """items: dicts with 'headline' and 'published_at'."""
    if not items:
        return {"score": 50, "labels": [], "generation": {"mode": "deterministic", "reason": "no headlines in window"}}
    headlines = [item["headline"] for item in items]
    try:
        labels, generation = llm_labels(headlines)
    except llm.LLMUnavailable as exc:
        labels = [lexicon_label(h) for h in headlines]
        generation = {"mode": "deterministic", "reason": exc.reason}

    weights = [recency_weight(item["published_at"], as_of_end) for item in items]
    total = sum(weights)
    mean = sum(w * label for w, label in zip(weights, labels, strict=True)) / total if total else 0.0
    score = int(round(50 + 40 * mean))
    return {"score": score, "labels": labels, "generation": generation}
