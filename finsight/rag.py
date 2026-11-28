"""Retrieval over 10-K passages (BM25) and a grounded answer with numbered citations."""

import logging
import math
import re
from collections import Counter
from datetime import date

from finsight import llm
from finsight.store import get_filings

log = logging.getLogger(__name__)

STOP_WORDS = frozenset(
    """a about above after again against all am an and any are as at be because been before being below
    between both but by can could did do does doing down during each few for from further had has have
    having he her here hers him his how i if in into is it its itself just me more most my no nor not of
    off on once only or other our ours out over own same she should so some such than that the their
    theirs them then there these they this those through to too under until up very was we were what
    when where which while who whom why will with would you your yours company companies main""".split()
)

# Words that make a question about risk rather than about a specific term.
QUERY_EXPANSION = {
    "risk": ["adverse", "uncertain", "decline", "harm"],
    "risks": ["adverse", "uncertain", "decline", "harm"],
    "downside": ["adverse", "decline", "loss"],
    "upside": ["growth", "increase", "demand", "opportunity"],
    "growth": ["increase", "demand", "expand"],
}

TOP_K = 3
BM25_K1 = 1.5
BM25_B = 0.75
EXCERPT_CHARS = 400
QUOTE_CHARS = 500


def tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z][a-z0-9]+", text.lower()) if t not in STOP_WORDS]


def query_terms(question: str) -> list[str]:
    terms = tokens(question)
    expanded = list(terms)
    for term in terms:
        expanded.extend(QUERY_EXPANSION.get(term, []))
    return expanded


def bm25_scores(documents: list[str], terms: list[str]) -> list[float]:
    """Okapi BM25 score of each document for the query terms."""
    doc_tokens = [Counter(tokens(d)) for d in documents]
    lengths = [sum(c.values()) for c in doc_tokens]
    avg_len = (sum(lengths) / len(lengths)) if lengths else 0.0
    n = len(documents)
    scores = []
    unique_terms = set(terms)
    df = {term: sum(1 for c in doc_tokens if term in c) for term in unique_terms}
    for counts, length in zip(doc_tokens, lengths, strict=True):
        score = 0.0
        for term in unique_terms:
            tf = counts.get(term, 0)
            if not tf:
                continue
            idf = math.log(1 + (n - df[term] + 0.5) / (df[term] + 0.5))
            norm = BM25_K1 * (1 - BM25_B + BM25_B * length / (avg_len or 1))
            score += idf * tf * (BM25_K1 + 1) / (tf + norm)
        scores.append(score)
    return scores


def retrieve_context(ticker: str, question: str, top_k: int = TOP_K, as_of: date | None = None) -> list[dict]:
    """Top filing passages for the question, each with its filing metadata and BM25 score."""
    chunks = get_filings(ticker, as_of)
    if not chunks:
        return []
    scores = bm25_scores([chunk["text"] for chunk in chunks], query_terms(question))
    ranked = sorted(range(len(chunks)), key=lambda index: scores[index], reverse=True)[:top_k]
    return [{**chunks[index], "score": round(scores[index], 3)} for index in ranked if scores[index] > 0]


def evidence_coverage(question: str, context: list[dict]) -> float:
    """Share of the question's own terms that appear in the retrieved passages (0-1)."""
    terms = set(tokens(question))
    if not terms:
        return 0.0
    found = set()
    for chunk in context:
        found |= terms & set(tokens(chunk["text"]))
    return len(found) / len(terms)


def _source(index: int, chunk: dict) -> dict:
    return {
        "ref": index,
        "form": chunk["form"],
        "filed": chunk["filed"],
        "section": chunk["section"],
        "url": chunk["url"],
        "excerpt": chunk["text"][:EXCERPT_CHARS],
        "relevance": chunk["score"],
    }


def _quote(text: str) -> str:
    return text if len(text) <= QUOTE_CHARS else text[:QUOTE_CHARS].rsplit(" ", 1)[0] + "..."


def rag_agent(ticker: str, question: str, as_of: date | None = None) -> dict:
    context = retrieve_context(ticker, question, as_of=as_of)
    if not context:
        return {
            "score": 35,
            "coverage": 0.0,
            "answer": (
                f"No passage in {ticker.upper()}'s annual filings available on the analysis date matches this question."
            ),
            "sources": [],
            "generation": {"mode": "deterministic", "reason": "no matching filing passages"},
        }

    coverage = evidence_coverage(question, context)
    # Score reflects how well the filing evidence covers the question, not a fixed number.
    score = int(round(40 + 55 * coverage))
    answer, generation = generate_grounded_answer(question, context)
    return {
        "score": score,
        "coverage": round(coverage, 2),
        "answer": answer,
        "sources": [_source(i, c) for i, c in enumerate(context, start=1)],
        "generation": generation,
    }


SYSTEM_PROMPT = (
    "You are a financial research assistant. Answer only from the numbered filing passages. "
    "Cite every claim with its passage number in square brackets, like [1]. "
    "If the passages do not answer the question, say so. Be concise and do not give investment advice."
)


MIN_ANSWER_WORDS = 8


def answer_problem(text: str, passage_count: int) -> str | None:
    """Why an LLM answer should not be shown, or None if it passes.

    Small models sometimes reply with bare citations or cite passages that do not
    exist. Those answers are replaced by the deterministic quote of the passages."""
    cited = {int(n) for n in re.findall(r"\[(\d+)\]", text)}
    if any(n < 1 or n > passage_count for n in cited):
        return "cites a passage that was not provided"
    words = re.findall(r"[A-Za-z]{2,}", re.sub(r"\[\d+\]", " ", text))
    if len(words) < MIN_ANSWER_WORDS:
        return "too short"
    if not cited:
        return "no citations"
    return None


def _deterministic_answer(context: list[dict]) -> str:
    quoted = " ".join(f"[{i}] {_quote(c['text'])}" for i, c in enumerate(context, start=1))
    return (
        f"Most relevant passages from the annual filing: {quoted}\n\n"
        "Treat these as research support, not a standalone investment decision."
    )


def generate_grounded_answer(question: str, context: list[dict]) -> tuple[str, dict]:
    passages = "\n\n".join(
        f"[{i}] ({c['section']}, {c['form']} filed {c['filed']}) {c['text']}" for i, c in enumerate(context, start=1)
    )
    try:
        result = llm.chat(
            [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": f"Question: {question}\n\nPassages:\n{passages}"},
            ]
        )
    except llm.LLMUnavailable as exc:
        return _deterministic_answer(context), {"mode": "deterministic", "reason": exc.reason}

    meta = {
        "model": result.model,
        "provider": result.provider,
        "via_gateway": result.via_gateway,
        "fallback_used": result.fallback_used,
        "attempts": result.attempts,
        "latency_ms": result.latency_ms,
    }
    problem = answer_problem(result.text, len(context))
    if problem:
        # The endpoint answered, so the circuit stays closed; only this answer is unusable.
        return _deterministic_answer(context), {
            "mode": "deterministic",
            "reason": f"LLM answer rejected: {problem}",
            **meta,
        }
    return result.text, {"mode": "llm", **meta}
