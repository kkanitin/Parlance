"""Only request errors are 422; any other error is a 500 that echoes nothing (PAR-138).

An internal `ValueError` (or a pydantic `ValidationError`, which prints its input) must
not reach the response as a 422 with its message: the message can hold request text.
"""

import logging
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel

from parlance.api.app import app, get_document_options, get_glossary, get_pipeline
from parlance.api.dependencies import INTERNAL_ERROR_DETAIL, DocumentOptions
from parlance.documents.service import DocumentLimits
from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, LangPair
from parlance.pipeline.runner import TranslationPipeline
from parlance.prompt_template import PromptBuilder
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from tests.fakes import FakeChatModel

# Both methods are off by default (PAR-246).
pytestmark = pytest.mark.usefixtures("translation_methods_on")

ROOT = Path(__file__).resolve().parents[2]
PROMPTS_DIR = ROOT / "src" / "parlance" / "prompts"
DOCX = ROOT / "tests" / "fixtures" / "documents" / "policy_en.docx"
SECRET = "SECRET CLAUSE"


class _Strict(BaseModel):
    count: int


def _value_error() -> None:
    raise ValueError(f"internal bug: customer text {SECRET!r} in message")


def _validation_error() -> None:
    _Strict.model_validate({"count": SECRET})  # ValidationError prints the input


class _BrokenGlossary:
    """A glossary whose lookup fails with an internal error carrying request text."""

    def __init__(self, fail: Callable[[], None]) -> None:
        self._fail = fail

    def terms_for(self, pair: LangPair, domain: str | None) -> list[GlossaryTerm]:
        self._fail()
        return []


FAILURES = pytest.mark.parametrize(
    "fail", [_value_error, _validation_error], ids=["ValueError", "ValidationError"]
)


@pytest.fixture
def client() -> Iterator[TestClient]:
    yield TestClient(app)
    app.dependency_overrides.clear()


def _use_pipeline(glossary: object, reply: Callable[[str], str] = str.upper) -> None:
    pipeline = TranslationPipeline(
        glossary=glossary,  # type: ignore[arg-type]
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=FakeChatModel(reply=reply),
    )
    app.dependency_overrides[get_pipeline] = lambda: pipeline
    app.dependency_overrides[get_document_options] = lambda: DocumentOptions(
        limits=DocumentLimits(max_bytes=5 * 1024 * 1024, max_pages=50, max_blocks=500),
        concurrency=1,
        prefer_docling=False,
    )


def _assert_internal_error(response: object, caplog: pytest.LogCaptureFixture) -> None:
    assert response.status_code == 500, response.text  # type: ignore[attr-defined]
    assert response.json() == {"detail": INTERNAL_ERROR_DETAIL}  # type: ignore[attr-defined]
    assert SECRET not in response.text  # type: ignore[attr-defined]
    assert SECRET not in caplog.text


@FAILURES
def test_internal_error_in_translate_is_500_without_message(
    client: TestClient, caplog: pytest.LogCaptureFixture, fail: Callable[[], None]
) -> None:
    caplog.set_level(logging.DEBUG)
    _use_pipeline(_BrokenGlossary(fail))
    response = client.post(
        "/translate", json={"text": SECRET, "source_lang": "en", "target_lang": "th"}
    )
    _assert_internal_error(response, caplog)


@FAILURES
def test_internal_error_in_document_is_500_without_message(
    client: TestClient, caplog: pytest.LogCaptureFixture, fail: Callable[[], None]
) -> None:
    caplog.set_level(logging.DEBUG)
    _use_pipeline(_BrokenGlossary(fail))
    response = client.post(
        "/translate/document",
        files={"file": ("policy.docx", DOCX.read_bytes())},
        data={"source_lang": "en", "target_lang": "th"},
    )
    _assert_internal_error(response, caplog)


@FAILURES
def test_internal_error_in_qa_is_500_without_message(
    client: TestClient, caplog: pytest.LogCaptureFixture, fail: Callable[[], None]
) -> None:
    caplog.set_level(logging.DEBUG)
    app.dependency_overrides[get_glossary] = lambda: _BrokenGlossary(fail)
    pair = {"source_text": SECRET, "target_text": "x", "source_lang": "en", "target_lang": "th"}
    response = client.post("/qa", json=pair)
    _assert_internal_error(response, caplog)


@pytest.mark.parametrize(
    ("change", "detail"),
    [
        ({"source_lang": "xx"}, "No profile for 'xx'"),
        ({"register": "shouty"}, "Register 'shouty' not valid for th"),
        ({"model": "not/configured"}, "model 'not/configured' is not configured"),
        ({"features": ["magic"]}, "unknown feature(s) ['magic']"),
        ({"features": []}, "no features given"),
        ({"model": "  "}, "empty model name"),
        ({"mode": "google", "model": "fake/echo"}, "does not use an LLM"),
        ({"text": "   "}, "Nothing to translate"),
    ],
)
def test_request_errors_are_still_422_with_their_message(
    client: TestClient,
    glossary_terms: list[GlossaryTerm],
    change: dict[str, object],
    detail: str,
) -> None:
    _use_pipeline(InMemoryGlossaryRepository(glossary_terms + reverse_terms(glossary_terms)))
    body = {"text": "The insured must pay.", "source_lang": "en", "target_lang": "th"} | change
    response = client.post("/translate", json=body)
    assert response.status_code == 422, response.text
    assert detail in response.json()["detail"]


@pytest.mark.parametrize(
    ("form", "detail"),
    [
        ({"target_lang": "xx"}, "No profile for 'xx'"),
        ({"register": "shouty"}, "Register 'shouty' not valid for th"),
        ({"model": "not/configured"}, "is not configured"),
    ],
)
def test_document_request_errors_are_still_422(
    client: TestClient, glossary_terms: list[GlossaryTerm], form: dict[str, str], detail: str
) -> None:
    _use_pipeline(InMemoryGlossaryRepository(glossary_terms))
    response = client.post(
        "/translate/document",
        files={"file": ("policy.docx", DOCX.read_bytes())},
        data={"source_lang": "en", "target_lang": "th"} | form,
    )
    assert response.status_code == 422, response.text
    assert detail in response.json()["detail"]


def test_qa_unknown_language_is_still_422(
    client: TestClient, glossary_terms: list[GlossaryTerm]
) -> None:
    app.dependency_overrides[get_glossary] = lambda: InMemoryGlossaryRepository(glossary_terms)
    pair = {"source_text": "x", "target_text": "y", "source_lang": "xx", "target_lang": "th"}
    response = client.post("/qa", json={"pairs": [pair]})
    assert response.status_code == 422
    assert response.json()["detail"] == "pairs[0]: No profile for 'xx'; known: en, ja, th, vi"
