"""Cross-page UI checks (PAR-103): Thai renders and wraps, and no customer text is logged.

Rendering is checked on what decides it in the browser (WebView2 is Chromium):
UTF-8, `lang` on every block of customer text so the Thai line breaker and
fonts apply, a Thai-capable font stack, and no CSS that breaks inside words.
How the text actually looks was checked by hand in the `parlance ui` window
(see docs/usage.md). Logs are captured at DEBUG for every logger while each page
handles Thai and English text, including its failure paths.
"""

import logging
import re
from collections.abc import Iterator, Sequence
from html import unescape
from pathlib import Path
from typing import Literal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from parlance.api.app import (
    app,
    get_document_options,
    get_glossary,
    get_media_options,
    get_pipeline,
    get_review_memory,
    get_run_store,
)
from parlance.api.dependencies import DocumentOptions
from parlance.documents.service import DocumentLimits
from parlance.eval.runs import RunStore
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, LangPair, TranslationMemoryEntry
from parlance.pipeline.runner import TranslationPipeline
from parlance.prompt_template import PromptBuilder
from parlance.sources.audio import TranscriptSegment
from parlance.subtitles.service import MediaLimits, MediaOptions
from parlance.translation_memory.embedder import HashingEmbedder
from parlance.translation_memory.repository import InMemoryTranslationMemoryRepository
from parlance.ui.document_store import DocumentJobStore, get_document_jobs
from parlance.ui.media_store import MediaJobStore, get_media_jobs
from tests.fakes import FakeChatModel, FakeTranscriber

# Both methods are off by default (PAR-246).
pytestmark = pytest.mark.usefixtures("translation_methods_on")

ROOT = Path(__file__).resolve().parents[2]
CSS = (ROOT / "src" / "parlance" / "ui" / "static" / "app.css").read_text(encoding="utf-8")

TH_SOURCE = "ผู้เอาประกันภัยต้องชำระเบี้ยประกันภัยภายในระยะเวลาผ่อนผันสามสิบวัน"
TH_OUTPUT = "กรมธรรม์สิ้นผลบังคับหากไม่ชำระเบี้ยประกันภัย"
EN_SOURCE = "The policy lapses if the premium is not paid within thirty days."
EN_OUTPUT = "The insured must pay the premium within the grace period."
CUSTOMER_TEXT = [TH_SOURCE, TH_OUTPUT, EN_SOURCE, EN_OUTPUT]

PAGES = [
    "/ui",
    "/ui/translate",
    "/ui/translate/document",
    "/ui/translate/media",
    "/ui/review",
    "/ui/qa",
    "/ui/results",
]
DOCX = (ROOT / "tests" / "fixtures" / "documents" / "policy_en.docx").read_bytes()
DOCX_TEXT = "Sample Motor Insurance Policy"  # the fixture's title
DOCX_NAME = "claim-for-somchai.docx"  # an uploaded file's name can be customer data too
WAV = (ROOT / "tests" / "fixtures" / "audio" / "two_utterances.wav").read_bytes()
WAV_NAME = "call-with-somchai.wav"


def _pipeline(reply: str, chat_model: object | None = None) -> TranslationPipeline:
    return TranslationPipeline(
        glossary=InMemoryGlossaryRepository([]),
        memory=InMemoryTranslationMemoryRepository(HashingEmbedder()),
        prompt_builder=PromptBuilder(ROOT / "src" / "parlance" / "prompts"),
        chat_model=chat_model or FakeChatModel(reply=lambda _: reply),  # type: ignore[arg-type]
    )


@pytest.fixture
def client() -> Iterator[TestClient]:
    app.dependency_overrides[get_pipeline] = lambda: _pipeline(TH_OUTPUT)
    app.dependency_overrides[get_review_memory] = lambda: InMemoryTranslationMemoryRepository(
        HashingEmbedder()
    )
    app.dependency_overrides[get_run_store] = lambda: RunStore(
        {"results": ROOT / "docs" / "results"}
    )
    app.dependency_overrides[get_glossary] = lambda: InMemoryGlossaryRepository([])
    app.dependency_overrides[get_document_options] = lambda: DocumentOptions(
        limits=DocumentLimits(max_bytes=5 * 1024 * 1024, max_pages=50, max_blocks=500),
        concurrency=1,
        prefer_docling=False,
    )
    jobs = DocumentJobStore()
    app.dependency_overrides[get_document_jobs] = lambda: jobs
    app.dependency_overrides[get_media_options] = lambda: MediaOptions(
        MediaLimits(max_bytes=5 * 1024 * 1024, max_seconds=600),
        FakeTranscriber([TranscriptSegment(0.0, 1.0, EN_SOURCE)]),
    )
    media_jobs = MediaJobStore()
    app.dependency_overrides[get_media_jobs] = lambda: media_jobs
    yield TestClient(app)
    app.dependency_overrides.clear()


def _post_document(client: TestClient) -> int:
    """Upload, let the background job end, and return the status of what it ended with."""
    response = client.post(
        "/ui/translate/document",
        data={"pair": "en-th", "domain": "insurance", "mode": "full"},
        files={"file": (DOCX_NAME, DOCX)},
    )
    assert response.status_code == 200
    job_id = response.headers["hx-push-url"].split("?job=", 1)[1]
    job = app.dependency_overrides[get_document_jobs]().get(job_id)
    job.join(timeout=30)
    return client.get(f"/ui/translate/document/jobs/{job_id}").status_code


def _post_media(client: TestClient) -> tuple[int, str]:
    """Upload a recording, let its job end, and return the status and the page it ends on."""
    response = client.post(
        "/ui/translate/media",
        data={"source_lang": "en", "target_lang": "th", "domain": "insurance"},
        files={"file": (WAV_NAME, WAV)},
    )
    assert response.status_code == 200
    job_id = response.headers["hx-push-url"].split("?job=", 1)[1]
    job = app.dependency_overrides[get_media_jobs]().get(job_id)
    job.join(timeout=30)
    ended = client.get(f"/ui/translate/media/jobs/{job_id}")
    return ended.status_code, ended.text


# --- Thai rendering -----------------------------------------------------------


@pytest.mark.parametrize("path", PAGES)
def test_every_page_is_utf8_with_a_document_language(client: TestClient, path: str) -> None:
    response = client.get(path)
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    assert '<html lang="en">' in response.text
    assert '<meta charset="utf-8">' in response.text


def test_font_stack_covers_thai_on_windows_and_elsewhere() -> None:
    font = re.search(r"--font:\s*([^;]+);", CSS)
    assert font is not None
    stack = font.group(1)
    # Leelawadee UI ships with Windows (WebView2); the others cover Linux/macOS browsers.
    for family in ["Leelawadee UI", "Noto Sans Thai", "Tahoma"]:
        assert family in stack
    assert "font-family: var(--font)" in CSS


def test_css_never_breaks_inside_words_or_crowds_thai_marks() -> None:
    # Thai has no spaces: `break-all` or `anywhere` would split words (and look like
    # split characters); the browser's dictionary line breaker must decide.
    assert "break-all" not in CSS
    assert "line-break: anywhere" not in CSS
    assert "overflow-wrap: anywhere" not in CSS
    assert "word-break: normal" in CSS
    line_height = re.search(r"body\s*{[^}]*line-height:\s*([\d.]+)", CSS)
    assert line_height is not None
    assert float(line_height.group(1)) >= 1.5


def test_translation_result_marks_both_languages(client: TestClient) -> None:
    html = client.post(
        "/ui/translate", data={"text": EN_SOURCE, "pair": "en-th", "mode": "plain"}
    ).text
    assert f'lang="th">{TH_OUTPUT}</div>' in html


def test_media_cues_mark_both_languages(client: TestClient) -> None:
    status, html = _post_media(client)
    assert status == 200
    assert f'<td lang="en" class="cue-text">{EN_SOURCE}</td>' in html
    assert f'<td lang="th" class="cue-text">{TH_OUTPUT}</td>' in html


def test_review_segment_marks_both_languages(client: TestClient) -> None:
    sheet = f"source_text,machine_output\n{EN_SOURCE},{TH_OUTPUT}\n"
    html = client.post(
        "/ui/review/load",
        data={"reviewer": "a", "pair": "en-th", "domain": "insurance"},
        files={"sheet": ("batch.csv", sheet.encode("utf-8"), "text/csv")},
    ).text
    assert f'<div class="segment-text" lang="en">{EN_SOURCE}</div>' in html
    assert f'<div class="segment-text" lang="th">{TH_OUTPUT}</div>' in html
    assert 'lang="th">' in html.split('id="target_text"', 1)[1][:200]


def test_terminology_qa_marks_both_languages(client: TestClient) -> None:
    html = client.post(
        "/ui/qa/check", data={"source_text": EN_SOURCE, "target_text": TH_OUTPUT, "pair": "en-th"}
    ).text
    assert f'<div class="segment-text qa-text" lang="en">{EN_SOURCE}</div>' in html
    assert f'<div class="segment-text qa-text" lang="th">{TH_OUTPUT}</div>' in html


# --- No customer text in logs -------------------------------------------------


def _assert_no_customer_text(caplog: pytest.LogCaptureFixture) -> None:
    logged = "\n".join(
        [r.getMessage() for r in caplog.records] + [str(r.args) for r in caplog.records]
    )
    assert DOCX_TEXT not in logged
    assert "somchai" not in logged
    for text in CUSTOMER_TEXT:
        assert text not in logged
        assert text[:20] not in logged


def test_no_customer_text_logged_on_success(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.DEBUG):
        client.post(
            "/ui/translate",
            data={"text": EN_SOURCE, "pair": "en-th", "mode": "full", "domain": "insurance"},
        )
        client.post(
            "/ui/translate",
            data={"text": TH_SOURCE, "pair": "th-en", "mode": "glossary", "domain": "insurance"},
        )
        sheet = f"source_text,machine_output\n{EN_SOURCE},{TH_OUTPUT}\n"
        client.post(
            "/ui/review/load",
            data={"reviewer": "a", "pair": "en-th", "domain": "insurance"},
            files={"sheet": ("batch.csv", sheet.encode("utf-8"), "text/csv")},
        )
        client.get("/ui/results/results/2026-11-08-ablation-oic-v0.2")
        client.post("/ui/qa/check", data={"source_text": EN_SOURCE, "target_text": TH_OUTPUT})
        pairs = f"source,target\n{EN_SOURCE},{TH_OUTPUT}\n{TH_SOURCE},{EN_OUTPUT}\n"
        client.post(
            "/ui/qa/batch",
            data={"pair": "en-th"},
            files={"pairs_file": ("pairs.csv", pairs.encode("utf-8"), "text/csv")},
        )
        assert _post_document(client) == 200
        assert _post_media(client)[0] == 200
    _assert_no_customer_text(caplog)
    assert WAV_NAME not in caplog.text


class _EchoingError(Exception):
    """A provider or database error whose message echoes the request, as real ones do."""


def test_no_customer_text_logged_on_failures(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    class FailingModel:
        def complete(self, system: str, user: str) -> object:
            raise _EchoingError(f"provider rejected: {user}")

    pipeline = _pipeline("", FailingModel())
    app.dependency_overrides[get_pipeline] = lambda: pipeline

    class DownMemory(InMemoryTranslationMemoryRepository):
        def save_reviewed(
            self, entries: Sequence[TranslationMemoryEntry]
        ) -> list[Literal["written", "updated"]]:
            raise OperationalError(f"INSERT ... ({TH_OUTPUT})", {"text": EN_SOURCE}, Exception())

    app.dependency_overrides[get_review_memory] = lambda: DownMemory(HashingEmbedder())

    class DownGlossary:
        def terms_for(self, pair: LangPair, domain: str) -> list[GlossaryTerm]:
            raise OperationalError(f"SELECT ... ({TH_SOURCE})", {"text": EN_SOURCE}, Exception())

        def upsert(self, terms: object) -> int:
            return 0

    app.dependency_overrides[get_glossary] = DownGlossary

    with caplog.at_level(logging.DEBUG):
        failed = client.post(
            "/ui/translate", data={"text": EN_SOURCE, "pair": "en-th", "mode": "plain"}
        )
        assert failed.status_code >= 500
        # A document whose every model call fails still comes back, untranslated...
        assert _post_document(client) == 200
        assert _post_media(client)[0] == 200  # and so does a recording
        # ...and one the glossary cannot be read for is a 503; neither logs its text.
        app.dependency_overrides[get_pipeline] = lambda: TranslationPipeline(
            glossary=DownGlossary(),  # type: ignore[arg-type]
            memory=InMemoryTranslationMemoryRepository(HashingEmbedder()),
            prompt_builder=PromptBuilder(ROOT / "src" / "parlance" / "prompts"),
            chat_model=FailingModel(),  # type: ignore[arg-type]
        )
        assert _post_document(client) == 503
        app.dependency_overrides[get_pipeline] = lambda: pipeline
        sheet = f"source_text,machine_output\n{EN_SOURCE},{TH_OUTPUT}\n"
        loaded = client.post(
            "/ui/review/load",
            data={"reviewer": "a", "pair": "en-th", "domain": "insurance"},
            files={"sheet": ("batch.csv", sheet.encode("utf-8"), "text/csv")},
        ).text
        fields = dict(re.findall(r'<input type="hidden" name="(\w+)" value="([^"]*)">', loaded))
        decided = client.post(
            "/ui/review/decide",
            data={k: unescape(v) for k, v in fields.items()}
            | {"action": "approve", "target_text": TH_OUTPUT},
        )
        assert decided.status_code == 503
        # A sheet that cannot be read names lines, not text.
        client.post(
            "/ui/review/load",
            data={"reviewer": "a", "pair": "en-th", "domain": "insurance"},
            files={"sheet": ("bad.csv", f"wrong_column\n{TH_SOURCE}\n".encode(), "text/csv")},
        )
        checked = client.post(
            "/ui/qa/check", data={"source_text": EN_SOURCE, "target_text": TH_OUTPUT}
        )
        assert checked.status_code == 503
        # A pairs file that cannot be read names lines, not text.
        client.post(
            "/ui/qa/batch",
            files={
                "pairs_file": ("bad.csv", f"source,target\n,{TH_OUTPUT}\n".encode(), "text/csv")
            },
        )
    # The failures were logged, by error type only.
    assert "Model call failed: _EchoingError" in caplog.text
    assert "Translation memory write failed: OperationalError" in caplog.text
    assert "Glossary read failed: OperationalError" in caplog.text
    _assert_no_customer_text(caplog)
