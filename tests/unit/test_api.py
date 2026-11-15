from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from parlance.api.app import app, get_pipeline
from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, LangPair
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.pipeline.runner import TranslationPipeline
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from tests.fakes import FakeChatModel

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "src" / "parlance" / "prompts"


@pytest.fixture
def client(glossary_terms: list[GlossaryTerm]) -> Iterator[TestClient]:
    pipeline = TranslationPipeline(
        glossary=InMemoryGlossaryRepository(glossary_terms + reverse_terms(glossary_terms)),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=FakeChatModel(reply=lambda _: "ผู้เอาประกันภัย"),
    )
    app.dependency_overrides[get_pipeline] = lambda: pipeline
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_health(client: TestClient) -> None:
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["languages"] == ["en", "ja", "th", "vi"]


def test_translate_returns_result_with_metadata(client: TestClient) -> None:
    response = client.post(
        "/translate",
        json={
            "text": "The insured must pay.",
            "source_lang": "en",
            "target_lang": "th",
            "mode": "glossary",
            "register": "formal_written",
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["text"] == "ผู้เอาประกันภัย"
    assert body["register"] == "formal_written"
    assert body["terms"]["hit"] == ["ins-001"]
    assert [t["term_id"] for t in body["matched_terms"]] == ["ins-001"]
    assert body["matched_terms"][0]["target_term"] == "ผู้เอาประกันภัย"
    assert body["model"] == "fake/echo"
    assert body["usage"]["cost_usd"] == 0.001
    [signal] = body["segment_signals"]
    assert signal["translation"] == "ผู้เอาประกันภัย"
    assert signal["terms"]["hit"] == ["ins-001"]
    assert signal["memory_best_score"] is None
    # PAR-66: no quality estimate or memory -> no signal -> needs review at the default 0.7
    assert (signal["confidence"], signal["needs_review"]) == (0.5, True)
    assert signal["reasons"] == ["no quality signal"]
    assert body["review"] == {"flagged": 1, "total": 1, "threshold": 0.7}


def test_translate_takes_a_review_threshold(client: TestClient) -> None:
    body = client.post(
        "/translate",
        json={
            "text": "The insured must pay.",
            "source_lang": "en",
            "target_lang": "th",
            "review_threshold": 0.4,
        },
    ).json()
    assert body["segment_signals"][0]["needs_review"] is False
    assert body["review"]["threshold"] == 0.4
    bad = {"text": "x", "source_lang": "en", "target_lang": "th", "review_threshold": 1.5}
    assert client.post("/translate", json=bad).status_code == 422


def test_unknown_language_is_422(client: TestClient) -> None:
    response = client.post(
        "/translate", json={"text": "x", "source_lang": "xx", "target_lang": "th"}
    )
    assert response.status_code == 422
    assert "No profile" in response.json()["detail"]


@pytest.mark.parametrize(
    "change",
    [
        {"target_locale": 'th-TH"; x=1'},
        {"source_locale": "en\r\nX-Evil: 1"},
        {"target_lang": "th th"},
        {"source_lang": "e" * 65},
    ],
)
def test_a_language_tag_outside_letters_digits_and_hyphens_is_422(
    client: TestClient, change: dict[str, str]
) -> None:
    body = {"text": "x", "source_lang": "en", "target_lang": "th"} | change
    response = client.post("/translate", json=body)
    assert response.status_code == 422
    assert response.json()["detail"][0]["type"] in ("string_pattern_mismatch", "string_too_long")


def test_long_locales_with_extensions_are_accepted(client: TestClient) -> None:
    body = {"text": "x.", "source_lang": "en", "target_lang": "ja"}
    response = client.post("/translate", json=body | {"target_locale": "ja-JP-u-ca-japanese"})
    assert response.status_code == 200, response.text


def test_unconfigured_google_is_503(client: TestClient) -> None:
    response = client.post(
        "/translate",
        json={"text": "x.", "source_lang": "en", "target_lang": "th", "mode": "google"},
    )
    assert response.status_code == 503


def test_invalid_mode_is_rejected_by_validation(client: TestClient) -> None:
    response = client.post(
        "/translate", json={"text": "x", "source_lang": "en", "target_lang": "th", "mode": "magic"}
    )
    assert response.status_code == 422


def test_translate_accepts_custom_feature_set(client: TestClient) -> None:
    response = client.post(
        "/translate",
        json={
            "text": "The insured must pay.",
            "source_lang": "en",
            "target_lang": "th",
            "features": ["glossary", "domain"],
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["mode"] == "llm[domain+glossary]"
    assert body["features"] == ["domain", "glossary"]
    assert body["terms"]["hit"] == ["ins-001"]


@pytest.mark.parametrize(
    ("features", "message"), [(["magic"], "unknown feature"), ([], "no features given")]
)
def test_invalid_feature_set_is_422(client: TestClient, features: list[str], message: str) -> None:
    response = client.post(
        "/translate",
        json={"text": "x", "source_lang": "en", "target_lang": "th", "features": features},
    )
    assert response.status_code == 422
    assert message in response.json()["detail"]


class _FailingChat:
    name = "broken"

    def complete(self, system: str, user: str) -> object:
        raise TimeoutError("provider timed out")


def test_model_failure_is_502(client: TestClient, glossary_terms: list[GlossaryTerm]) -> None:
    pipeline = TranslationPipeline(
        glossary=InMemoryGlossaryRepository(glossary_terms),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=_FailingChat(),  # type: ignore[arg-type]
    )
    # Replaces the `client` fixture's pipeline; the autouse `_no_dependency_overrides`
    # (conftest.py) clears it after the test even if an assertion fails.
    app.dependency_overrides[get_pipeline] = lambda: pipeline
    response = client.post(
        "/translate", json={"text": "x.", "source_lang": "en", "target_lang": "th"}
    )
    assert response.status_code == 502
    assert response.json()["detail"] == "Translation back-end failed (TimeoutError)"
    assert "provider timed out" not in response.text  # raw provider text stays server-side


def test_openapi_explains_the_domain_field(client: TestClient) -> None:
    schemas = client.get("/openapi.json").json()["components"]["schemas"]
    for name in ("TranslationRequest", "TerminologyQaRequest", "ReviewDecision"):
        description = schemas[name]["properties"]["domain"]["description"]
        assert "insurance" in description, name
    assert "means no domain" in schemas["TranslationRequest"]["properties"]["domain"]["description"]
    assert "rejected" in schemas["ReviewDecision"]["properties"]["domain"]["description"]


class _DownGlossary(InMemoryGlossaryRepository):
    """Postgres unreachable: the lookup fails as the driver reports it."""

    def terms_for(self, pair: LangPair, domain: str | None) -> list[GlossaryTerm]:
        raise OperationalError("SELECT glossary_term", {}, ConnectionError("connection refused"))


def test_database_outage_is_503_not_an_unexpected_error(client: TestClient) -> None:
    """PAR-149: the same 503 as /translate/document and /qa, not a 500."""
    pipeline = TranslationPipeline(
        glossary=_DownGlossary(),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=FakeChatModel(reply=lambda _: "x"),
    )
    app.dependency_overrides[get_pipeline] = lambda: pipeline
    response = client.post(
        "/translate", json={"text": "x.", "source_lang": "en", "target_lang": "th"}
    )
    assert response.status_code == 503
    assert response.json()["detail"] == "Glossary or memory unavailable"
    assert "connection refused" not in response.text
