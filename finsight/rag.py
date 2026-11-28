import logging
import math
import os
import re
from collections import Counter
from datetime import date

from finsight.store import get_filings

log = logging.getLogger(__name__)

STOP_WORDS = frozenset(
    """a about above after again against all am an and any are as at be because been before being below
    between both but by can could did do does doing down during each few for from further had has have
    having he her here hers him his how i if in into is it its itself just me more most my no nor not of
    off on once only or other our ours out over own same she should so some such than that the their
    theirs them then there these they this those through to too under until up very was we were what
    when where which while who whom why will with would you your yours company""".split()
)


def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z][a-z0-9]+", text.lower()) if t not in STOP_WORDS]


def tfidf_rank(documents: list[str], query: str) -> list[float]:
    """Cosine similarity between the query and each document under smoothed TF-IDF."""
    doc_tokens = [Counter(_tokens(d)) for d in documents]
    query_tokens = Counter(_tokens(query))
    n = len(documents) + 1
    df = Counter()
    for counts in doc_tokens + [query_tokens]:
        df.update(counts.keys())
    idf = {term: math.log((1 + n) / (1 + freq)) + 1 for term, freq in df.items()}

    def vector(counts: Counter) -> dict[str, float]:
        vec = {term: tf * idf[term] for term, tf in counts.items()}
        norm = math.sqrt(sum(v * v for v in vec.values())) or 1.0
        return {term: v / norm for term, v in vec.items()}

    q = vector(query_tokens)
    return [sum(weight * q.get(term, 0.0) for term, weight in vector(c).items()) for c in doc_tokens]


def retrieve_context(ticker: str, question: str, top_k: int = 3, as_of: date | None = None) -> list[dict]:
    """Top filing chunks for the question. Each item keeps its filing metadata for citation."""
    chunks = get_filings(ticker, as_of)
    if not chunks:
        return []
    scores = tfidf_rank([chunk["text"] for chunk in chunks], question)
    ranked = sorted(range(len(chunks)), key=lambda index: scores[index], reverse=True)[:top_k]
    return [chunks[index] for index in ranked]


def _source(chunk: dict) -> dict:
    return {
        "form": chunk["form"],
        "filed": chunk["filed"],
        "section": chunk["section"],
        "url": chunk["url"],
        "excerpt": chunk["text"][:400],
    }


def rag_agent(ticker: str, question: str, as_of: date | None = None) -> dict:
    context = retrieve_context(ticker, question, as_of=as_of)
    if not context:
        return {
            "score": 40,
            "answer": (
                f"Question: {question}\n\nNo annual filing for {ticker.upper()} was published "
                "on or before the analysis date."
            ),
            "sources": [],
        }
    texts = [chunk["text"] for chunk in context]
    confidence = 70 + min(len(context) * 8, 20)
    # The no-LLM answer quotes the retrieved chunks, so keep each quote short.
    quoted = " ".join(text if len(text) <= 500 else text[:500].rsplit(" ", 1)[0] + "..." for text in texts)
    answer = generate_grounded_answer(question, texts, quoted)
    return {"score": min(confidence, 95), "answer": answer, "sources": [_source(c) for c in context]}


def generate_grounded_answer(question: str, context: list[str], joined_context: str) -> str:
    if not os.getenv("OPENAI_API_KEY"):
        return (
            f"Question: {question}\n\n"
            f"Grounded answer: Based on retrieved filing context, {joined_context} "
            "The agent recommends treating the signal as explainable research support, "
            "not a standalone investment decision."
        )

    try:
        from openai import OpenAI

        client = OpenAI(timeout=20.0, max_retries=1)
        response = client.chat.completions.create(
            model=os.getenv("FINSIGHT_LLM_MODEL", "gpt-4o-mini"),
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a financial research assistant. Answer only from the provided context. "
                        "Be concise, cite the relevant evidence, and do not provide financial advice."
                    ),
                },
                {
                    "role": "user",
                    "content": f"Question: {question}\n\nContext:\n" + "\n".join(f"- {item}" for item in context),
                },
            ],
            temperature=0.2,
        )
        return response.choices[0].message.content or joined_context
    except Exception:
        log.exception("LLM call failed; using the deterministic grounded answer")
        return (
            f"Question: {question}\n\n"
            f"Grounded answer: Based on retrieved filing context, {joined_context} "
            "The hosted fallback stayed deterministic because the LLM call was unavailable."
        )
