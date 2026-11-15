"""Translate page (PAR-99): form, result fragment, context used, readable errors.

Stubbed model only; the page goes through the same `get_pipeline` dependency as
`POST /translate`.
"""

import logging
import re
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from parlance.api.app import app, get_pipeline
from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, LangPair, TranslationMemoryEntry
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.pipeline.runner import NUMBERING_WARNING, TranslationPipeline
from parlance.translation_memory.embedder import HashingEmbedder
from parlance.translation_memory.repository import InMemoryTranslationMemoryRepository
from tests.fakes import FakeChatModel

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "src" / "parlance" / "prompts"

EN_PARAGRAPH = "The insured must pay the premium. The insurer pays the claim."
TH_PARAGRAPH = "ผู้เอาประกันภัยต้องชำระเบี้ยประกันภัย ผู้รับประกันภัยต้องจ่ายค่าสินไหมทดแทน"
MEMORY_SOURCE = "The insured must pay the premium on time."
MEMORY_TARGET = "ผู้เอาประกันภัยต้องชำระเบี้ยประกันภัยตรงเวลา"


def _replies(segment: str) -> str:
    """A stub model: a fixed translation per source sentence."""
    return {
        "The insured must pay the premium.": "ผู้เอาประกันภัยต้องชำระเบี้ยประกันภัย",
        "The insurer pays the claim.": "ผู้รับประกันภัยจ่ายค่าสินไหม",
    }.get(segment, "The insured must pay the premium.")


def _pipeline(glossary_terms: list[GlossaryTerm], chat: object) -> TranslationPipeline:
    memory = InMemoryTranslationMemoryRepository(HashingEmbedder())
    memory.add(
        [
            TranslationMemoryEntry(
                source_lang="en",
                target_lang="th",
                source_locale="en-GB",
                target_locale="th-TH",
                domain="insurance",
                source_text=MEMORY_SOURCE,
                target_text=MEMORY_TARGET,
                origin="synthetic",
            )
        ]
    )
    return TranslationPipeline(
        glossary=InMemoryGlossaryRepository(glossary_terms + reverse_terms(glossary_terms)),
        memory=memory,
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=chat,  # type: ignore[arg-type]
    )


@pytest.fixture
def chat() -> FakeChatModel:
    return FakeChatModel(reply=_replies)


@pytest.fixture
def client(glossary_terms: list[GlossaryTerm], chat: FakeChatModel) -> Iterator[TestClient]:
    pipeline = _pipeline(glossary_terms, chat)
    app.dependency_overrides[get_pipeline] = lambda: pipeline
    yield TestClient(app)
    app.dependency_overrides.clear()


def _translate(client: TestClient, **form: str) -> tuple[int, str]:
    data = {"pair": "en-th", "mode": "full", "domain": "insurance"} | form  # as the form sends
    response = client.post("/ui/translate", data=data)
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    return response.status_code, response.text


def test_page_renders_the_form(client: TestClient) -> None:
    html = client.get("/ui/translate").text
    assert 'hx-post="/ui/translate"' in html
    assert '<option value="th-en">Thai → English</option>' in html
    assert '<option value="en-th">English → Thai</option>' in html
    assert '<option value="full" selected>' in html
    assert '<select name="domain">' in html
    assert '<option value="insurance" selected>insurance</option>' in html
    assert 'aria-current="page"' in html


def _domain_options(html: str) -> list[str]:
    select = html.split('<select name="domain">')[1].split("</select>", maxsplit=1)[0]
    return re.findall(r'<option value="([^"]*)"', select)


def _pipeline_with_domains(
    glossary_terms: list[GlossaryTerm], chat: FakeChatModel, domains: Callable[[], list[str]]
) -> TranslationPipeline:
    pipeline = _pipeline(glossary_terms, chat)
    pipeline.domains = domains  # type: ignore[method-assign]
    return pipeline


def test_page_renders_without_reading_the_domains(
    glossary_terms: list[GlossaryTerm], chat: FakeChatModel
) -> None:
    """PAR-149: the page must not wait for the database; the picker loads after it."""

    def not_on_page_load() -> list[str]:
        raise AssertionError("the page read the domains")

    pipeline = _pipeline_with_domains(glossary_terms, chat, not_on_page_load)
    app.dependency_overrides[get_pipeline] = lambda: pipeline
    try:
        html = TestClient(app).get("/ui/translate").text
    finally:
        app.dependency_overrides.clear()
    assert _domain_options(html) == ["", "insurance"]  # usable before the list arrives
    assert 'hx-get="/ui/translate/domains"' in html
    assert 'hx-trigger="load"' in html
    assert "Loading domains…" in html
    # Not inherited from the form: the load must not replace #result or show "Translating…".
    picker = html.split('<label class="domain-field"')[1].split(">", maxsplit=1)[0]
    assert 'hx-target="this"' in picker
    assert 'hx-indicator="#domain-status"' in picker
    status = html.split('<p id="domain-status"')[1].split("</p>", maxsplit=1)[0]
    assert "Loading domains…" in status  # under the row, not in the picker


def test_domain_picker_lists_no_domain_then_the_domains_in_the_data(
    glossary_terms: list[GlossaryTerm], chat: FakeChatModel
) -> None:
    pipeline = _pipeline(glossary_terms, chat)
    travel = glossary_terms[0].model_copy(update={"term_id": "trv-001", "domain": "travel"})
    pipeline._glossary.upsert([travel])
    app.dependency_overrides[get_pipeline] = lambda: pipeline
    try:
        html = TestClient(app).get("/ui/translate/domains").text
    finally:
        app.dependency_overrides.clear()
    assert _domain_options(html) == ["", "insurance", "travel"]
    assert '<option value="" >No domain (general text)</option>' in html
    assert '<option value="insurance" selected>insurance</option>' in html
    assert "hx-get" not in html  # loaded once, not again
    assert "unavailable" not in html
    assert 'id="domain-status"' in html  # clears the loading note
    assert 'hx-swap-oob="true"' in html


def test_domain_picker_keeps_the_choice_made_while_it_loaded(client: TestClient) -> None:
    html = client.get("/ui/translate/domains", params={"domain": ""}).text
    assert '<option value="" selected>No domain (general text)</option>' in html
    assert '<option value="insurance" >insurance</option>' in html


def test_domain_picker_offers_no_domain_and_the_default_and_warns_when_data_is_unreadable(
    glossary_terms: list[GlossaryTerm], chat: FakeChatModel
) -> None:
    def unreadable() -> list[str]:
        raise OSError("database down")

    pipeline = _pipeline_with_domains(glossary_terms, chat, unreadable)
    app.dependency_overrides[get_pipeline] = lambda: pipeline
    try:
        response = TestClient(app).get("/ui/translate/domains")
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200  # a degraded picker, not an error
    assert _domain_options(response.text) == ["", "insurance"]
    status = response.text.split('id="domain-status"')[1]
    assert 'hx-swap-oob="true"' in status
    # A proper error panel (as the server's error fragments), not a line of small text.
    assert 'class="note error domain-error" role="alert"' in status
    assert "<h3>Database not reachable</h3>" in status
    assert "glossary and translation memory can't be loaded" in status
    # Retrying reloads only the picker: its own target, never the form's #result.
    retry = status.split("<button", maxsplit=1)[1].split(">", maxsplit=1)[0]
    assert 'hx-get="/ui/translate/domains"' in retry
    assert 'hx-target=".domain-field"' in retry
    assert 'hx-indicator="#domain-status"' in retry


def test_page_swaps_error_responses_into_the_result(client: TestClient) -> None:
    """htmx does not swap 4xx/5xx by default; the readable error must still appear."""
    assert '"code":"...","swap":true' in client.get("/ui/translate").text


def test_english_paragraph_shows_translation_terms_and_memory(
    client: TestClient, chat: FakeChatModel
) -> None:
    status, html = _translate(client, text=EN_PARAGRAPH)

    assert status == 200
    assert 'lang="th">ผู้เอาประกันภัยต้องชำระเบี้ยประกันภัย ผู้รับประกันภัยจ่ายค่าสินไหม</div>' in html
    assert 'data-copy-target="#translation-text"' in html
    for chip in ["en-GB-&gt;th-TH", "full", "fake/echo"]:  # escaped "->"
        assert f'<span class="chip">{chip}</span>' in html
    # Glossary terms found in the source, with the post-check outcome.
    assert '<td lang="en">insured</td>' in html
    assert '<td lang="th">ผู้เอาประกันภัย</td>' in html
    assert "✓ used" in html
    # The translation memory example that went into the prompt.
    assert MEMORY_SOURCE in html
    assert MEMORY_TARGET in html
    assert MEMORY_SOURCE in chat.prompts[0][1]


def test_thai_paragraph_marks_a_missing_term(glossary_terms: list[GlossaryTerm]) -> None:
    pipeline = _pipeline(
        glossary_terms, FakeChatModel(reply=lambda _: "The insured must pay the premium.")
    )
    app.dependency_overrides[get_pipeline] = lambda: pipeline
    try:
        response = TestClient(app).post(
            "/ui/translate",
            data={"text": TH_PARAGRAPH, "pair": "th-en", "mode": "glossary", "domain": "insurance"},
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200
    html = response.text
    assert 'lang="en">The insured must pay the premium.' in html
    assert '<td lang="th">ผู้รับประกันภัย</td>' in html  # insurer: not in the output
    assert "✗ missing" in html
    assert "✓ used" in html
    assert "Not used in this mode." in html  # glossary mode retrieves no memory


def test_warnings_are_shown(glossary_terms: list[GlossaryTerm]) -> None:
    pipeline = _pipeline(glossary_terms, FakeChatModel(reply=_replies, keep_numbers=False))
    app.dependency_overrides[get_pipeline] = lambda: pipeline
    try:
        response = TestClient(app).post(
            "/ui/translate",
            data={"text": EN_PARAGRAPH, "pair": "en-th", "mode": "glossary", "domain": "insurance"},
        )
    finally:
        app.dependency_overrides.clear()

    assert "Check this output" in response.text
    assert NUMBERING_WARNING in response.text


def test_plain_mode_says_terms_were_only_checked(client: TestClient) -> None:
    _, html = _translate(client, text=EN_PARAGRAPH, mode="plain")
    assert "Checked only: this mode does not put glossary terms in the prompt." in html
    assert "Features on: none" in html


def test_source_text_is_html_escaped(client: TestClient) -> None:
    _, html = _translate(client, text='<script>alert("x")</script> The insured must pay.')
    assert "<script>alert" not in html


class _FailingChat:
    """Fails the way real providers do: the error message echoes the request."""

    name = "broken"

    def complete(self, system: str, user: str) -> object:
        raise TimeoutError(f"provider timed out on: {user}")


def test_provider_failure_is_a_readable_message(
    glossary_terms: list[GlossaryTerm], caplog: pytest.LogCaptureFixture
) -> None:
    pipeline = _pipeline(glossary_terms, _FailingChat())
    app.dependency_overrides[get_pipeline] = lambda: pipeline
    try:
        with caplog.at_level(logging.INFO):
            response = TestClient(app).post(
                "/ui/translate",
                data={"text": EN_PARAGRAPH, "pair": "en-th", "mode": "full", "domain": "insurance"},
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 502
    assert 'role="alert"' in response.text
    assert "The translation back-end failed" in response.text
    assert "Translation back-end failed (TimeoutError)" in response.text
    assert "Traceback" not in response.text
    assert "provider timed out" not in response.text  # raw provider text stays server-side
    assert "The insured must pay" not in caplog.text  # no customer text in logs
    assert "TimeoutError" in caplog.text


def test_unconfigured_google_is_a_readable_message(client: TestClient) -> None:
    status, html = _translate(client, text=EN_PARAGRAPH, mode="google")
    assert status == 503
    assert "A service is not available" in html
    assert "No machine translator configured" in html


def test_empty_text_is_a_readable_message(client: TestClient) -> None:
    status, html = _translate(client, text="   ")
    assert status == 422
    assert "Nothing to translate" in html


def test_unknown_mode_is_a_readable_message(client: TestClient) -> None:
    status, html = _translate(client, text=EN_PARAGRAPH, mode="magic")
    assert status == 422
    assert "Unknown mode" in html


class _BrokenPipeline:
    def translate(self, request: object) -> object:
        raise RuntimeError(f"bug while handling {EN_PARAGRAPH}")


def test_unexpected_error_hides_details_and_logs_no_text(
    caplog: pytest.LogCaptureFixture,
) -> None:
    app.dependency_overrides[get_pipeline] = _BrokenPipeline
    try:
        with caplog.at_level(logging.INFO):
            response = TestClient(app).post(
                "/ui/translate", data={"text": EN_PARAGRAPH, "pair": "en-th", "domain": "insurance"}
            )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 500
    assert "Something went wrong" in response.text
    assert EN_PARAGRAPH not in response.text
    assert EN_PARAGRAPH not in caplog.text
    assert "RuntimeError" in caplog.text


def test_a_blank_domain_translates_with_no_domain(client: TestClient, chat: FakeChatModel) -> None:
    status, _ = _translate(client, text="The insured must pay.", domain="")
    assert status == 200
    _, user = chat.prompts[-1]
    assert "Domain:" not in user
    assert "Required terminology" not in user


def test_database_outage_is_a_readable_503(
    glossary_terms: list[GlossaryTerm], chat: FakeChatModel
) -> None:
    """PAR-149: Postgres down is a "service not available" panel, not an unexpected error."""
    pipeline = _pipeline(glossary_terms, chat)

    def down(pair: LangPair, domain: str | None) -> list[GlossaryTerm]:
        raise OperationalError("SELECT glossary_term", {}, ConnectionError("refused"))

    pipeline._glossary.terms_for = down  # type: ignore[method-assign]
    app.dependency_overrides[get_pipeline] = lambda: pipeline
    try:
        status, html = _translate(TestClient(app), text=EN_PARAGRAPH)
    finally:
        app.dependency_overrides.clear()
    assert status == 503
    assert "A service is not available" in html
    assert "Glossary or memory unavailable" in html
