"""`POST /score` (PAR-196): a scorecard back, scores stored, no customer text logged."""

import logging
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from parlance.api.app import MAX_SCORE_CHARS, app, get_scorecard_repository, get_scorer
from parlance.api.dependencies import INTERNAL_ERROR_DETAIL
from parlance.langfuse_tracer import LangfuseTracer
from parlance.models import Usage
from parlance.scoring.models import DocumentScorecard, ScoringRequest
from parlance.scoring.scorer import Scorer
from parlance.scoring.storage import InMemoryScorecardRepository
from parlance.translators.base import ChatCompletion
from tests.fakes import FakeLangfuseClient, ScriptedChatModel
from tests.scoring_fakes import build_scorer, clean_critique
from tests.scoring_fixtures import pair

# Personal data that must reach neither a log nor a trace.
NAME = "Somchai Jaidee"
SOURCE = f"นาย{NAME}เข้ารับการรักษาที่โรงพยาบาลด้วยโรคไข้เลือดออก เมื่อวันที่ 3 พฤษภาคม พ.ศ. 2569"
TRANSLATION = f"Mr {NAME} was admitted to hospital for dengue fever on 3 May 2026."
REQUEST = {
    "source_text": SOURCE,
    "translation_text": TRANSLATION,
    "source_lang": "th",
    "target_lang": "en",
    "domain": None,
}


@pytest.fixture
def repository() -> InMemoryScorecardRepository:
    return InMemoryScorecardRepository()


@pytest.fixture
def client(repository: InMemoryScorecardRepository) -> Iterator[TestClient]:
    app.dependency_overrides[get_scorer] = build_scorer_without_arguments
    app.dependency_overrides[get_scorecard_repository] = lambda: repository
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_a_translation_is_scored_and_stored(
    client: TestClient, repository: InMemoryScorecardRepository
) -> None:
    response = client.post("/score", json=REQUEST)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == 1
    card = DocumentScorecard.model_validate(body["scorecard"])
    assert card.source_lang == "th"
    assert all(gate.passed for gate in card.gates)
    assert card.overall.score is not None
    assert len(repository.rows) == 1
    assert repository.rows[0]["overall"] == card.overall.score
    assert NAME not in repr(repository.rows)


def test_a_failed_gate_is_in_the_response_with_its_evidence(client: TestClient) -> None:
    fixture = pair("gates-changed-amount-th-en")
    response = client.post(
        "/score",
        json={
            "source_text": fixture["source"],
            "translation_text": fixture["translation"],
            "source_lang": "th",
            "target_lang": "en",
        },
    )
    assert response.status_code == 200, response.text
    card = response.json()["scorecard"]
    assert card["capped"] is True
    assert card["overall"]["score"] == 0.0
    facts = next(g for g in card["gates"] if g["gate"] == "facts")
    assert {e["text"] for e in facts["evidence"]} == {"500,000 บาท", "50,000 baht"}


def test_an_unknown_language_is_a_422(client: TestClient) -> None:
    response = client.post("/score", json={**REQUEST, "target_lang": "xx"})
    assert response.status_code == 422
    assert "xx" in response.json()["detail"]


def test_a_text_over_the_limit_is_a_422_without_the_text(client: TestClient) -> None:
    long_text = "ก" * (MAX_SCORE_CHARS + 1)
    response = client.post("/score", json={**REQUEST, "source_text": long_text})
    assert response.status_code == 422
    assert response.json()["detail"] == (f"source_text is longer than {MAX_SCORE_CHARS} characters")


class _DownRepository:
    def save(self, card: DocumentScorecard) -> int:
        raise OperationalError("INSERT ... %(x)s", {"x": NAME}, Exception("down"))


def test_a_database_outage_is_a_503_and_logs_no_text(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    app.dependency_overrides[get_scorecard_repository] = _DownRepository
    with caplog.at_level(logging.INFO):
        response = client.post("/score", json=REQUEST)
    assert response.status_code == 503
    assert response.json() == {"detail": "Scoring database unavailable"}
    assert NAME not in caplog.text
    assert SOURCE not in caplog.text


class _RateLimitedChat:
    name = "fake/limited"

    def complete(self, system: str, user: str) -> ChatCompletion:
        error = RuntimeError(f"429 for {user}")
        error.status_code = 429  # type: ignore[attr-defined]
        raise error


def test_a_rate_limited_critic_is_a_503_and_logs_no_text(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    app.dependency_overrides[get_scorer] = lambda: build_scorer(critic_model=_RateLimitedChat())  # type: ignore[arg-type]
    with caplog.at_level(logging.INFO):
        response = client.post("/score", json=REQUEST)
    assert response.status_code == 503
    assert response.json() == {"detail": "Scoring back-end unavailable (RuntimeError)"}
    assert NAME not in caplog.text


class _BrokenScorer:
    def score(self, request: ScoringRequest) -> DocumentScorecard:
        raise ValueError(f"bad input {request.source_text}")


def test_anything_else_is_a_500_with_a_fixed_detail(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    app.dependency_overrides[get_scorer] = _BrokenScorer
    with caplog.at_level(logging.INFO):
        response = client.post("/score", json=REQUEST)
    assert response.status_code == 500
    assert response.json() == {"detail": INTERNAL_ERROR_DETAIL}
    assert NAME not in caplog.text


def test_score_is_in_the_openapi_schema() -> None:
    schema = TestClient(app).get("/openapi.json").json()
    assert "/score" in schema["paths"]


def _traced(content: bool) -> str:
    client = FakeLangfuseClient()
    scorer: Scorer = build_scorer(
        tracer=LangfuseTracer(client, client.propagate_attributes, content=content),
        critic_model=ScriptedChatModel(clean_critique, name="fake/critic"),
    )
    scorer.score(ScoringRequest.model_validate(REQUEST))
    sent: list[Any] = [(o.kwargs, o.updates) for o in client.observations]
    return repr(sent)


def test_no_customer_text_in_traces_by_default() -> None:
    sent = _traced(content=False)
    assert "critique" in sent  # the critic call is traced
    assert NAME not in sent
    assert "dengue" not in sent


def test_content_tracing_sends_the_text_only_when_turned_on() -> None:
    assert NAME in _traced(content=True)


def test_usage_reaches_the_scorecard(client: TestClient) -> None:
    body = client.post("/score", json=REQUEST).json()
    assert Usage.model_validate(body["scorecard"]["usage"]).cost_usd == 0.003


def build_scorer_without_arguments() -> Scorer:
    """`build_scorer` with its defaults (FastAPI would read its parameters as inputs)."""
    return build_scorer()
