"""Turning document and audio/video translation on and off (PAR-246)."""

from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from parlance import cli
from parlance.api.app import MEDIA_UPLOAD_PATHS, app, get_pipeline
from parlance.api.toggles import TOGGLES
from parlance.config import PACKAGED_PROMPTS, Settings, get_settings
from parlance.documents import cli as documents_cli
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.pipeline.runner import TranslationPipeline
from parlance.prompt_template import PromptBuilder
from parlance.subtitles import cli as subtitles_cli
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from tests.fakes import FakeChatModel

ROOT = Path(__file__).resolve().parents[2]
DOCX = ROOT / "tests" / "fixtures" / "documents" / "policy_en.docx"
WAV = ROOT / "tests" / "fixtures" / "audio" / "two_utterances.wav"
DOCUMENT = "PARLANCE_DOCUMENT_TRANSLATION_ENABLED"
MEDIA = "PARLANCE_MEDIA_TRANSLATION_ENABLED"
DOCUMENT_PAGE = "/ui/translate/document"
MEDIA_PAGE = "/ui/translate/media"

SetToggles = Callable[[bool, bool], None]


@pytest.fixture
def set_toggles(monkeypatch: pytest.MonkeyPatch) -> Iterator[SetToggles]:
    """Set both toggles; a developer's `.env` never decides these tests."""

    def set_both(document: bool, media: bool) -> None:
        monkeypatch.setenv(DOCUMENT, str(document).lower())
        monkeypatch.setenv(MEDIA, str(media).lower())
        get_settings.cache_clear()

    set_both(False, False)
    yield set_both
    get_settings.cache_clear()


@pytest.fixture
def client(set_toggles: SetToggles) -> TestClient:
    pipeline = TranslationPipeline(
        glossary=InMemoryGlossaryRepository([]),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PACKAGED_PROMPTS),
        chat_model=FakeChatModel(lambda _prompt: "แปล"),
    )
    app.dependency_overrides[get_pipeline] = lambda: pipeline
    return TestClient(app)


def test_both_methods_are_off_with_no_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(DOCUMENT, raising=False)
    monkeypatch.delenv(MEDIA, raising=False)

    settings = Settings(_env_file=None)

    assert not settings.document_translation_enabled
    assert not settings.media_translation_enabled


@pytest.mark.parametrize(
    ("document", "media"), [(False, False), (True, False), (False, True), (True, True)]
)
def test_the_ui_offers_only_the_methods_that_are_on(
    client: TestClient, set_toggles: SetToggles, document: bool, media: bool
) -> None:
    set_toggles(document, media)

    for page in ("/ui", "/ui/translate"):
        html = client.get(page).text
        assert (f'href="{DOCUMENT_PAGE}"' in html) is document
        assert (f'href="{MEDIA_PAGE}"' in html) is media
    switch = 'aria-label="What to translate"' in client.get("/ui/translate").text
    assert switch is (document or media)  # one tab alone is no switch
    assert client.get(DOCUMENT_PAGE).status_code == (200 if document else 404)
    assert client.get(MEDIA_PAGE).status_code == (200 if media else 404)


@pytest.mark.parametrize(("page", "setting"), [(DOCUMENT_PAGE, DOCUMENT), (MEDIA_PAGE, MEDIA)])
def test_a_page_that_is_off_says_so(client: TestClient, page: str, setting: str) -> None:
    visit = client.get(page)
    assert visit.status_code == 404
    assert "<html" in visit.text  # a bookmark opens a whole page, with the navigation
    assert "is turned off" in visit.text
    assert setting in visit.text

    fragment = client.post(page, headers={"HX-Request": "true"})
    assert fragment.status_code == 404
    assert "<html" not in fragment.text  # htmx swaps in the panel only
    assert "is turned off" in fragment.text


@pytest.mark.parametrize(
    "path",
    [
        f"{DOCUMENT_PAGE}/jobs/abc",
        f"{DOCUMENT_PAGE}/jobs/abc/docx",
        f"{MEDIA_PAGE}/jobs/abc",
        f"{MEDIA_PAGE}/jobs/abc/cues",
    ],
)
def test_job_urls_are_off_with_their_page(client: TestClient, path: str) -> None:
    response = client.get(path)
    assert response.status_code == 404
    assert "is turned off" in response.text


def test_the_api_refuses_a_document_while_off(client: TestClient) -> None:
    response = client.post(
        "/translate/document",
        files={"file": ("policy.docx", DOCX.read_bytes())},
        data={"source_lang": "en", "target_lang": "th"},
    )
    assert response.status_code == 404
    assert response.json() == {
        "detail": f"Document translation is turned off on this server ({DOCUMENT})"
    }


def test_off_is_answered_before_the_upload_is_checked(
    client: TestClient, set_toggles: SetToggles
) -> None:
    """A chunked upload has no length: 411 while the method is on, but 404 while it is off."""
    assert client.post("/translate/document", content=iter([b"x"])).status_code == 404

    set_toggles(True, False)
    assert client.post("/translate/document", content=iter([b"x"])).status_code == 411


def test_the_document_toggle_reaches_the_api_route(
    client: TestClient, set_toggles: SetToggles
) -> None:
    set_toggles(True, False)
    assert client.post("/translate/document").status_code == 422  # the route's own answer


def test_text_translation_has_no_toggle(client: TestClient) -> None:
    response = client.post(
        "/translate",
        json={"text": "Hello", "source_lang": "en", "target_lang": "th", "mode": "plain"},
    )
    assert response.status_code == 200


def test_each_toggle_names_its_real_setting() -> None:
    fields = {f"PARLANCE_{name.upper()}" for name in Settings.model_fields}
    assert {toggle.setting for toggle in TOGGLES} == {DOCUMENT, MEDIA}
    assert {DOCUMENT, MEDIA} <= fields
    assert all(any(t.covers(path) for t in TOGGLES) for path in MEDIA_UPLOAD_PATHS)


@pytest.mark.parametrize(
    ("command", "file", "setting"),
    [("translate-document", DOCX, DOCUMENT), ("translate-media", WAV, MEDIA)],
)
@pytest.mark.usefixtures("set_toggles")
def test_a_cli_command_that_is_off_stops_before_any_work(
    monkeypatch: pytest.MonkeyPatch,
    command: str,
    file: Path,
    setting: str,
) -> None:
    def must_not_build(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("the pipeline was built")

    for module in (documents_cli, subtitles_cli):
        monkeypatch.setattr(module, "build_or_exit", must_not_build)

    result = CliRunner().invoke(cli.app, [command, str(file), "--from", "en", "--to", "th"])

    assert result.exit_code == 2
    assert f"is turned off; set {setting}=true" in result.output
