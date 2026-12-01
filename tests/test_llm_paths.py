from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from api import app
from finsight import llm, rag, sentiment

client = TestClient(app)


@pytest.fixture(autouse=True)
def fresh_breaker(monkeypatch):
    monkeypatch.setattr(llm, "breaker", llm.CircuitBreaker())


def _completion(text: str, x_gateway: dict | None = None):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=text))],
        model="served-model",
        model_extra={"x_gateway": x_gateway} if x_gateway else {},
    )


class FakeOpenAI:
    """Stands in for openai.OpenAI; replies are queued per test."""

    replies: list = []
    calls: list = []

    def __init__(self, **kwargs):
        FakeOpenAI.calls.append(kwargs)
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, **kwargs):
        reply = FakeOpenAI.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


@pytest.fixture
def fake_openai(monkeypatch):
    import openai

    FakeOpenAI.replies, FakeOpenAI.calls = [], []
    monkeypatch.setattr(openai, "OpenAI", FakeOpenAI)
    monkeypatch.setenv("FINSIGHT_LLM_BASE_URL", "http://gateway.test/v1")
    monkeypatch.setenv("FINSIGHT_LLM_API_KEY", "team-key")
    monkeypatch.setenv("FINSIGHT_LLM_MODEL", "balanced")
    return FakeOpenAI


# --- circuit breaker -------------------------------------------------------


def test_breaker_opens_after_threshold_and_half_opens_after_cooldown():
    now = [0.0]
    breaker = llm.CircuitBreaker(threshold=2, cooldown_s=10, clock=lambda: now[0])
    breaker.record(False)
    assert breaker.allow()
    breaker.record(False)
    assert not breaker.allow() and breaker.state == "open"
    now[0] = 10.0
    assert breaker.allow() and breaker.state == "half_open"
    breaker.record(True)
    assert breaker.state == "closed"


def test_chat_without_configuration_is_unavailable():
    with pytest.raises(llm.LLMUnavailable, match="no LLM configured"):
        llm.chat([{"role": "user", "content": "hi"}])


def test_chat_reads_gateway_metadata(fake_openai):
    fake_openai.replies = [
        _completion(
            "Answer [1].",
            {
                "provider": "qwen",
                "served_model": "qwen2.5:0.5b",
                "fallback_used": True,
                "attempts": ["phi: timeout", "qwen: ok"],
            },
        )
    ]
    result = llm.chat([{"role": "user", "content": "hi"}])
    assert result.via_gateway and result.provider == "qwen" and result.model == "qwen2.5:0.5b"
    assert result.fallback_used and result.attempts == ["phi: timeout", "qwen: ok"]
    assert fake_openai.calls[0]["base_url"] == "http://gateway.test/v1"
    assert fake_openai.calls[0]["timeout"] == 20.0


def test_repeated_failures_open_the_circuit_and_skip_calls(fake_openai):
    fake_openai.replies = [ConnectionError("down")] * 3
    for _ in range(3):
        with pytest.raises(llm.LLMUnavailable, match="ConnectionError"):
            llm.chat([{"role": "user", "content": "hi"}])
    with pytest.raises(llm.LLMUnavailable, match="circuit open"):
        llm.chat([{"role": "user", "content": "hi"}])
    assert len(fake_openai.calls) == 3  # the fourth call never reached the client


# --- gateway Space transport -------------------------------------------------


class FakeSpace:
    """Stands in for the gateway Space's Gradio /chat API (submit, then event stream)."""

    def __init__(self, payload: dict | None = None, event: str = "complete"):
        self.payload, self.event, self.calls = payload, event, []

    def post(self, url, json=None, headers=None, timeout=None):
        self.calls.append(("post", url, json, headers))
        return SimpleNamespace(raise_for_status=lambda: None, json=lambda: {"event_id": "e1"})

    def get(self, url, headers=None, timeout=None):
        self.calls.append(("get", url, None, headers))
        data = "null" if self.event == "error" else __import__("json").dumps([self.payload])
        return SimpleNamespace(raise_for_status=lambda: None, text=f"event: {self.event}\ndata: {data}\n\n")


@pytest.fixture
def fake_space(monkeypatch):
    def install(payload=None, event="complete"):
        space = FakeSpace(payload, event)
        monkeypatch.setattr(llm.requests, "post", space.post)
        monkeypatch.setattr(llm.requests, "get", space.get)
        monkeypatch.setenv("FINSIGHT_LLM_SPACE", "oshom/self-healing-llm-gateway")
        monkeypatch.setenv("FINSIGHT_LLM_MODEL", "premium")
        monkeypatch.setenv("HF_TOKEN", "hf_test")
        return space

    return install


def test_space_url_from_repo_id():
    assert llm.space_url("oshom/self-healing-llm-gateway") == "https://oshom-self-healing-llm-gateway.hf.space"
    assert llm.space_url("Owner/My_Space") == "https://owner-my-space.hf.space"
    assert llm.space_url("https://example.test/") == "https://example.test"


def test_space_returns_real_model_answer(fake_space):
    space = fake_space(
        {
            "content": "Answer [1].",
            "served_model": "Qwen/Qwen2.5-1.5B-Instruct",
            "provider": "qwen",
            "fallback_used": True,
            "attempts": ["phi: quota", "qwen: ok"],
            "mock": False,
        }
    )
    result = llm.chat([{"role": "user", "content": "hi"}], max_tokens=64)
    assert result.text == "Answer [1]." and result.via_gateway
    assert result.model == "Qwen/Qwen2.5-1.5B-Instruct" and result.fallback_used
    method, url, body, headers = space.calls[0]
    assert url == "https://oshom-self-healing-llm-gateway.hf.space/gradio_api/call/chat"
    assert body["data"][1:] == ["premium", 64]
    assert headers == {"Authorization": "Bearer hf_test"}


def test_space_mock_answer_is_unavailable(fake_space):
    fake_space({"content": "[mock] Acknowledged", "provider": "mock", "mock": True})
    with pytest.raises(llm.LLMUnavailable, match="served its mock"):
        llm.chat([{"role": "user", "content": "hi"}])
    assert llm.breaker.state == "closed"


def test_space_error_payload_and_error_event_degrade(fake_space):
    fake_space({"error": "429 rate_limited: slow down"})
    with pytest.raises(llm.LLMUnavailable, match="refused"):
        llm.chat([{"role": "user", "content": "hi"}])
    fake_space(event="error")
    with pytest.raises(llm.LLMUnavailable, match="error event"):
        llm.chat([{"role": "user", "content": "hi"}])


# --- retrieval -------------------------------------------------------------


def test_bm25_prefers_documents_with_rare_query_terms():
    docs = [
        "Revenue grew because of strong demand.",
        "Export controls on China could restrict sales of our chips.",
        "Revenue revenue revenue in every region.",
    ]
    scores = rag.bm25_scores(docs, rag.query_terms("What do export controls on China mean?"))
    assert scores.index(max(scores)) == 1
    assert scores[0] == 0


def test_evidence_coverage_counts_question_terms_found():
    context = [{"text": "Supply chain disruption could hurt margins."}]
    assert rag.evidence_coverage("supply chain margins pricing", context) == 0.75


def test_unmatched_question_gets_no_sources_and_low_score():
    out = rag.rag_agent("TEST", "zzzz qqqq", as_of=None)
    assert out["sources"] == [] and out["score"] == 35


# --- sentiment -------------------------------------------------------------


@pytest.mark.parametrize(
    ("headline", "label"),
    [
        ("Test Corp beats estimates and raises guidance", 1),
        ("Test Corp shares plunge after earnings miss", -1),
        ("Test Corp does not expect layoffs", 1),
        ("Test Corp to hold annual meeting", 0),
    ],
)
def test_lexicon_labels(headline, label):
    assert sentiment.lexicon_label(headline) == label


def test_parse_llm_labels_requires_every_headline():
    assert sentiment.parse_llm_labels("1. positive\n2. Negative\n3. neutral", 3) == [1, -1, 0]
    assert sentiment.parse_llm_labels("1. positive\n3. neutral", 3) is None


def test_recent_headlines_weigh_more():
    end = datetime(2025, 6, 30, 23, 59)
    items = [
        {"headline": "Test Corp beats estimates", "published_at": datetime(2025, 6, 30)},
        {"headline": "Test Corp shares plunge", "published_at": datetime(2025, 6, 2)},
    ]
    assert sentiment.score_headlines(items, end)["score"] > 50


def test_unparseable_llm_sentiment_falls_back_to_lexicon(fake_openai):
    fake_openai.replies = [_completion("I think the news is mostly good!")]
    out = sentiment.score_headlines(
        [{"headline": "Test Corp beats estimates", "published_at": datetime(2025, 6, 30)}], datetime(2025, 6, 30, 23)
    )
    assert out["labels"] == [1]
    assert out["generation"] == {"mode": "deterministic", "reason": "LLM sentiment reply could not be parsed"}


# --- API -------------------------------------------------------------------


def test_api_without_llm_is_deterministic_but_not_degraded():
    body = client.post("/analyze", json={"ticker": "TEST", "question": "supply chain margins"}).json()
    assert body["degraded"] is False
    assert body["generation"]["answer"] == {
        "mode": "deterministic",
        "reason": "no LLM configured",
        "model": None,
        "provider": None,
        "via_gateway": False,
        "fallback_used": False,
        "attempts": [],
        "latency_ms": None,
    }
    assert body["sources"][0]["ref"] == 1


def test_api_uses_gateway_answer_and_reports_it(fake_openai):
    meta = {"provider": "qwen", "served_model": "qwen2.5:0.5b", "fallback_used": False, "attempts": ["qwen: ok"]}
    fake_openai.replies = [
        _completion("1. positive", meta),
        _completion("Supply chain disruption could hurt margins, the risk factors say [1].", meta),
    ]
    body = client.post("/analyze", json={"ticker": "TEST", "question": "supply chain margins"}).json()
    assert body["degraded"] is False
    assert body["grounded_answer"] == "Supply chain disruption could hurt margins, the risk factors say [1]."
    assert body["generation"]["answer"]["via_gateway"] is True
    assert body["generation"]["news_sentiment"]["mode"] == "llm"


def test_api_marks_degraded_when_configured_llm_fails(fake_openai):
    fake_openai.replies = [TimeoutError("slow"), TimeoutError("slow")]
    body = client.post("/analyze", json={"ticker": "TEST", "question": "supply chain margins"}).json()
    assert body["degraded"] is True
    assert body["generation"]["answer"]["reason"] == "LLM call failed: TimeoutError"
    assert "[1]" in body["grounded_answer"]


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("[1] [3]", "too short"),
        (
            "Margins could fall because suppliers are concentrated in one region [4].",
            "cites a passage that was not provided",
        ),
        ("Margins could fall because suppliers are concentrated in one region.", "no citations"),
        ("Margins could fall because suppliers are concentrated in one region [2].", None),
    ],
)
def test_answer_quality_check(text, problem):
    assert rag.answer_problem(text, passage_count=3) == problem


def test_rejected_llm_answer_falls_back_without_opening_circuit(fake_openai):
    fake_openai.replies = [_completion("1. positive"), _completion("[1]")]
    body = client.post("/analyze", json={"ticker": "TEST", "question": "supply chain margins"}).json()
    assert body["generation"]["answer"]["reason"] == "LLM answer rejected: too short"
    assert body["degraded"] is True
    assert llm.breaker.state == "closed"
