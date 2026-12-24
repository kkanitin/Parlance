"""Document page (PAR-150): upload, report, downloads and readable errors.

Stubbed model only; the page goes through the same `get_pipeline`, `get_document_options`
and `document_or_http_error` as `POST /translate/document`.
"""

import json
import logging
import re
import threading
import time
from collections.abc import Callable, Iterator
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from parlance.api.app import app, get_document_options, get_pipeline
from parlance.api.dependencies import DocumentOptions
from parlance.api.upload_limit import ENVELOPE_BYTES
from parlance.documents.report import DocumentReport
from parlance.documents.service import (
    DOCX_MEDIA_TYPE,
    DocumentLimits,
    DocumentTranslation,
    OcrOptions,
)
from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm
from parlance.pipeline.runner import TranslationPipeline
from parlance.prompt_template import PromptBuilder
from parlance.sources.docx_source import DocxSource
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from parlance.translators.base import ChatCompletion
from parlance.ui.document import pages_label
from parlance.ui.document_store import (
    DocumentJob,
    DocumentJobStore,
    get_document_jobs,
    retention_label,
)
from tests.fakes import FakeChatModel, FakeOcrEngine
from tests.ocr_samples import ENGLISH_PAGE

# Both methods are off by default (PAR-246).
pytestmark = pytest.mark.usefixtures("translation_methods_on")

ROOT = Path(__file__).resolve().parents[2]
PROMPTS_DIR = ROOT / "src" / "parlance" / "prompts"
FIXTURES = ROOT / "tests" / "fixtures" / "documents"
LIMITS = DocumentLimits(max_bytes=5 * 1024 * 1024, max_pages=50, max_blocks=500)
SECRET = "Excess"  # in the DOCX fixture; the fake model fails on it in some tests


def _thai(text: str) -> str:
    return f"แปล {text}"


def _failing_on_secret(text: str) -> str:
    if SECRET in text:
        raise TimeoutError(f"provider timed out on: {text}")
    return _thai(text)


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


class _Setup:
    """What a test may change before it posts: model replies, limits, OCR, the clock."""

    def __init__(self, glossary_terms: list[GlossaryTerm]) -> None:
        self.terms = glossary_terms
        self.clock = _Clock()
        self.jobs = DocumentJobStore(clock=self.clock)
        self.chat = FakeChatModel(reply=_thai)
        self.options = DocumentOptions(limits=LIMITS, concurrency=1, prefer_docling=False)
        app.dependency_overrides[get_pipeline] = self.pipeline
        app.dependency_overrides[get_document_options] = lambda: self.options
        app.dependency_overrides[get_document_jobs] = lambda: self.jobs
        self.client = TestClient(app)

    def pipeline(self) -> TranslationPipeline:
        return TranslationPipeline(
            glossary=InMemoryGlossaryRepository(self.terms + reverse_terms(self.terms)),
            memory=EmptyTranslationMemoryRepository(),
            prompt_builder=PromptBuilder(PROMPTS_DIR),
            chat_model=self.chat,
        )

    def reply(self, reply: Callable[[str], str]) -> None:
        self.chat = FakeChatModel(reply=reply)

    def start(self, name: str, data: bytes | None = None, **form: str) -> Any:
        """Upload as the form does; a valid upload starts a job and returns its progress."""
        body = data if data is not None else (FIXTURES / name).read_bytes()
        fields = {"pair": "en-th", "domain": "insurance", "mode": "full"} | form  # as sent
        response = self.client.post(
            "/ui/translate/document", files={"file": (name, body)}, data=fields
        )
        assert response.headers["content-type"] == "text/html; charset=utf-8"
        return response

    def state(self, job_id: str) -> Any:
        return self.client.get(f"/ui/translate/document/jobs/{job_id}")

    def post(self, name: str, data: bytes | None = None, **form: str) -> tuple[int, str]:
        """Upload, wait for the job to end, and return what the page then shows."""
        started = self.start(name, data, **form)
        job_id = _job_id(started)
        if job_id is None:  # refused before any job started
            return started.status_code, started.text
        job = self.jobs.get(job_id)
        assert job is not None
        job.join(timeout=30)
        assert not job.running
        ended = self.state(job_id)
        return ended.status_code, ended.text


def _job_id(response: Any) -> str | None:
    pushed = response.headers.get("hx-push-url")
    return pushed.split("?job=", 1)[1] if pushed else None


@pytest.fixture
def setup(glossary_terms: list[GlossaryTerm]) -> Iterator[_Setup]:
    yield _Setup(glossary_terms)
    app.dependency_overrides.clear()


def _link(html: str, kind: str) -> str:
    match = re.search(rf'href="(/ui/translate/document/jobs/[\w-]+/{kind})"', html)
    assert match, f"no {kind} link"
    return match.group(1)


# --- the page ----------------------------------------------------------------------------


def test_page_renders_the_form_with_limits_and_labels(setup: _Setup) -> None:
    html = setup.client.get("/ui/translate/document").text

    assert 'hx-post="/ui/translate/document"' in html
    assert 'hx-encoding="multipart/form-data"' in html
    assert '<label for="file">Document to translate</label>' in html
    assert 'accept=".docx,.pdf,.png,.jpg,.jpeg"' in html
    assert 'aria-describedby="file-help"' in html
    assert "Up to 5 MB,\n    50 pages and 500 blocks" in html
    # The shared domain picker, loaded after the page, with its status line.
    assert 'hx-get="/ui/translate/domains"' in html
    assert '<p id="domain-status"' in html
    # Registers per target language, and the models the pipeline was built with.
    assert '<optgroup label="Into Thai">' in html
    assert '<optgroup label="Into English">' in html
    assert '<option value="formal_written">formal written</option>' in html
    assert '<option value="">Default model (fake/echo)</option>' in html
    assert '<option value="document" selected>' in html
    assert "it is not installed here" in html  # no OCR engine in the options
    assert "stay here for 1 hour" in html


def test_the_switch_links_text_document_and_media(setup: _Setup) -> None:
    document = setup.client.get("/ui/translate/document").text
    text = setup.client.get("/ui/translate").text

    assert '<a href="/ui/translate/document" aria-current="page">Document</a>' in document
    assert '<a href="/ui/translate" >Text</a>' in document
    assert '<a href="/ui/translate" aria-current="page">Text</a>' in text
    for html in (document, text):  # PAR-152: the media tab is a link now
        assert '<a href="/ui/translate/media" >Audio or video</a>' in html
        assert "switch-off" not in html


def test_home_page_links_the_document_page(setup: _Setup) -> None:
    assert 'href="/ui/translate/document"' in setup.client.get("/ui").text


# --- translating -------------------------------------------------------------------------


@pytest.mark.parametrize("name", ["policy_en.docx", "policy_en.pdf"])
def test_docx_and_pdf_show_the_report_and_download_a_translated_docx(
    setup: _Setup, name: str
) -> None:
    status, html = setup.post(name)

    assert status == 200, html
    assert "✓ finished" in html
    assert f'<span class="mono">{name}</span>' in html
    assert "translated.th.docx" in html
    assert "Kept here for 1 hour" in html
    assert '<span class="chip">insurance</span>' in html
    assert '<span class="chip">full</span>' in html
    assert '<span class="chip">fake/echo</span>' in html

    response = setup.client.get(_link(html, "docx"))
    assert response.status_code == 200
    assert response.headers["content-type"] == DOCX_MEDIA_TYPE
    assert response.headers["content-disposition"] == 'attachment; filename="translated.th.docx"'
    blocks = DocxSource(BytesIO(response.content)).load().blocks
    assert blocks[0].text == "แปล Sample Motor Insurance Policy"

    report = setup.client.get(_link(html, "report"))
    assert report.status_code == 200
    assert report.headers["content-type"] == "application/json"
    assert report.headers["content-disposition"] == (
        'attachment; filename="translated.th.report.json"'
    )
    parsed = DocumentReport.model_validate(report.json())
    assert parsed.failed == 0
    counts = f"Blocks: {parsed.translated} translated, {parsed.skipped} skipped, 0 failed"
    assert counts in html


def test_the_docx_report_numbers_are_on_the_page(setup: _Setup) -> None:
    _, html = setup.post("policy_en.docx")
    report = DocumentReport.model_validate(setup.client.get(_link(html, "report")).json())

    assert (report.translated, report.skipped) == (16, 2)
    assert f"<b>{report.blocks}</b>Blocks: 16 translated, 2 skipped, 0 failed" in html
    assert report.term_accuracy is not None
    assert f"<b>{report.term_accuracy * 100:.1f}%</b>Term accuracy" in html
    assert "Check before you send it" in html
    assert f'<dt>Segments sent to the model</dt><dd class="mono">{report.segments}</dd>' in html
    assert "Translation memory: not used in this mode" not in html  # full uses memory


def test_failed_blocks_are_listed_and_no_customer_text_is_logged(
    setup: _Setup, caplog: pytest.LogCaptureFixture
) -> None:
    setup.reply(_failing_on_secret)
    caplog.set_level(logging.DEBUG)

    status, html = setup.post("policy_en.docx")

    assert status == 200
    assert "1 block stayed in English" in html
    assert '<td class="num">4</td><td>clause</td><td><code>TimeoutError</code></td>' in html
    assert "provider timed out" not in html
    assert SECRET not in caplog.text
    assert "policy_en" not in caplog.text  # the file name is not logged either
    report = setup.client.get(_link(html, "report")).json()
    assert report["failed_blocks"] == [{"index": 4, "kind": "clause", "error": "TimeoutError"}]


def test_a_blank_domain_translates_with_no_domain(setup: _Setup) -> None:
    status, html = setup.post("policy_en.docx", domain="")
    assert status == 200
    assert '<span class="chip">no domain</span>' in html
    assert all("Domain:" not in user for _, user in setup.chat.prompts)


def test_ocr_and_unread_pages_are_noted_above_the_result(setup: _Setup) -> None:
    setup.options = DocumentOptions(
        limits=LIMITS,
        concurrency=1,
        prefer_docling=False,
        ocr=OcrOptions(engine=FakeOcrEngine(ENGLISH_PAGE), dpi=72),
    )
    status, html = setup.post("ocr_en.jpg")
    assert status == 200, html
    assert "12 blocks were read by OCR" in html
    assert html.index("read by OCR") < html.index("Translated document")

    setup.options = DocumentOptions(limits=LIMITS, concurrency=1, prefer_docling=False)
    status, html = setup.post("mixed_en.pdf")
    assert status == 200, html
    assert "Page 2 is missing from the DOCX" in html
    assert "Download DOCX" in html  # the rest is still offered


def test_the_file_name_is_escaped(setup: _Setup) -> None:
    data = (FIXTURES / "policy_en.docx").read_bytes()
    _, html = setup.post('<img src=x onerror="alert(1)">.docx', data)
    assert "<img src=x" not in html
    assert "&lt;img src=x" in html


# --- errors ------------------------------------------------------------------------------


COULD_NOT = "The document could not be translated"


@pytest.mark.parametrize(
    ("upload", "form", "status", "shown"),
    [
        (("notes.txt", b"hello"), {}, 415, ("This file type is not supported", "the Text tab")),
        (("renamed.docx", b"%PDF-1.7"), {}, 415, ("This file type is not supported", ".docx")),
        (("scanned_en.pdf", None), {}, 422, ("This PDF has no text layer", "It looks scanned")),
        (("ocr_th.png", None), {}, 422, ("Images need OCR", "needs the ocr extra")),
        (("broken.docx", b"PK\x03\x04 no"), {}, 422, ("This file could not be opened", "damaged")),
        (("policy_en.docx", None), {"mode": "magic"}, 422, (COULD_NOT, "Unknown mode.")),
        (("policy_en.docx", None), {"pair": "en-xx"}, 422, (COULD_NOT, "No profile")),
        # An English register, but the target is Thai: the message lists Thai's registers.
        (("policy_en.docx", None), {"register": "plain"}, 422, (COULD_NOT, "formal_written")),
        (("policy_en.docx", None), {"model": "not/configured"}, 422, (COULD_NOT, "not configured")),
    ],
)  # fmt: skip
def test_bad_uploads_show_a_readable_error_and_no_download(
    setup: _Setup,
    upload: tuple[str, bytes | None],
    form: dict[str, str],
    status: int,
    shown: tuple[str, str],
) -> None:
    name, data = upload
    got, html = setup.post(name, data, **form)

    title, message = shown
    assert got == status
    assert 'role="alert"' in html
    assert f"<h3>{title}</h3>" in html
    assert message in html
    assert "Download DOCX" not in html
    assert "Traceback" not in html


@pytest.mark.parametrize(
    ("limits", "name", "message"),
    [
        (DocumentLimits(max_bytes=1024, max_pages=50, max_blocks=500), "policy_en.docx", "MB"),
        (DocumentLimits(max_bytes=LIMITS.max_bytes, max_pages=0, max_blocks=500), "policy_en.pdf",
         "The PDF has 1 pages; the limit is 0."),
        (DocumentLimits(max_bytes=LIMITS.max_bytes, max_pages=50, max_blocks=3), "policy_en.docx",
         "The document has 18 paragraphs and cells to translate; the limit is 3."),
    ],
)  # fmt: skip
def test_a_document_over_a_limit_is_413_and_says_what_to_do(
    setup: _Setup, limits: DocumentLimits, name: str, message: str
) -> None:
    setup.options = DocumentOptions(limits=limits, concurrency=1, prefer_docling=False)
    status, html = setup.post(name)
    assert status == 413
    assert "The document is over a limit" in html
    assert message in html
    assert "Split it and translate the parts one at a time." in html


def test_an_oversized_upload_gets_the_error_panel_before_the_route(setup: _Setup) -> None:
    setup.options = DocumentOptions(
        limits=DocumentLimits(max_bytes=1024, max_pages=50, max_blocks=500), concurrency=1
    )
    status, html = setup.post("big.docx", b"PK\x03\x04" + b"\0" * (ENVELOPE_BYTES + 2048))
    assert status == 413
    assert "The file was not accepted" in html
    assert setup.chat.prompts == []


def test_no_file_is_a_readable_error(setup: _Setup) -> None:
    response = setup.client.post(
        "/ui/translate/document", data={"pair": "en-th", "domain": "insurance"}
    )
    assert response.status_code == 422
    assert "Choose a file to translate." in response.text


def test_a_bad_direction_is_not_echoed(setup: _Setup) -> None:
    status, html = setup.post("policy_en.docx", pair='th-x"\r\nX-Evil: 1')
    assert status == 422
    assert "X-Evil" not in html


# --- downloads after the retention time -------------------------------------------------


def test_a_download_after_the_retention_time_says_the_result_is_gone(setup: _Setup) -> None:
    _, html = setup.post("policy_en.docx")
    link = _link(html, "docx")
    setup.clock.now += 3600

    response = setup.client.get(link)

    assert response.status_code == 404
    assert response.headers["content-type"] == "text/html; charset=utf-8"
    assert "This translation is no longer here" in response.text
    assert "Results are kept for 1 hour and do not survive a server restart." in response.text
    assert '<form id="document-form"' in response.text  # the page, ready to upload again


def test_an_unknown_id_is_404(setup: _Setup) -> None:
    for kind in ("docx", "report"):
        response = setup.client.get(f"/ui/translate/document/jobs/not-a-real-id/{kind}")
        assert response.status_code == 404
        assert "This translation is no longer here" in response.text


def test_labels() -> None:
    assert retention_label(3600) == "1 hour"
    assert retention_label(7200) == "2 hours"
    assert retention_label(1800) == "30 minutes"
    assert retention_label(60) == "1 minute"
    assert pages_label([4]) == "Page 4"
    assert pages_label([4, 9]) == "Pages 4 and 9"
    assert pages_label([2, 4, 9]) == "Pages 2, 4 and 9"


def test_report_json_is_the_whole_report(setup: _Setup) -> None:
    _, html = setup.post("policy_en.docx")
    body = setup.client.get(_link(html, "report")).text
    assert json.loads(body)["mode"] == "full"
    assert SECRET not in body  # no document text in the report


# --- long documents: background jobs, progress, cancel (PAR-151) -------------------------


class _GatedChat(FakeChatModel):
    """A slow model: each call waits for a permit, so a test decides when blocks finish.

    ``calls`` counts model calls as they start (one per translated block).
    """

    def __init__(self) -> None:
        super().__init__(reply=_thai)
        self.gate = threading.Semaphore(0)
        self.calls = 0
        self._count = threading.Lock()

    def complete(self, system: str, user: str) -> ChatCompletion:
        with self._count:
            self.calls += 1
        assert self.gate.acquire(timeout=30), "the test never let this call through"
        return super().complete(system, user)

    def let_through(self, calls: int) -> None:
        for _ in range(calls):
            self.gate.release()


def _wait_for(check: Callable[[], bool], what: str) -> None:
    deadline = time.monotonic() + 30
    while not check():
        assert time.monotonic() < deadline, f"timed out waiting for {what}"
        time.sleep(0.01)


@pytest.fixture
def gated(setup: _Setup) -> _GatedChat:
    chat = _GatedChat()
    setup.chat = chat
    return chat


def test_a_slow_document_returns_at_once_shows_progress_and_finishes(
    setup: _Setup, gated: _GatedChat
) -> None:
    """Longer than any request may take: the upload answers before any block is done."""
    started = setup.start("policy_en.docx")

    assert started.status_code == 200
    job_id = _job_id(started)
    assert job_id is not None
    assert started.headers["hx-push-url"] == f"/ui/translate/document?job={job_id}"
    assert f'hx-get="/ui/translate/document/jobs/{job_id}"' in started.text
    assert 'hx-trigger="load delay:1s"' in started.text
    assert "data-job-running" in started.text  # locks the form (app.js)
    assert "Cancel</button>" in started.text
    # The button is kept across polls, so a click or keyboard focus is not lost to a swap.
    assert '<button type="button" id="job-cancel" hx-preserve' in started.text

    _wait_for(lambda: gated.calls == 1, "the first model call")
    first = setup.state(job_id).text
    assert "Block 0 of 18" in first
    assert 'aria-valuemax="18" aria-valuenow="0"' in first
    assert "Translating…" in first

    gated.let_through(3)
    _wait_for(lambda: gated.calls == 4, "three blocks to finish")
    later = setup.state(job_id).text
    assert "Block" in later
    view = setup.jobs.get(job_id).view()  # type: ignore[union-attr]
    assert view.translated == 3
    assert f"<b>{view.translated}</b>Blocks translated" in later
    assert f"<b>{view.skipped}</b>Skipped" in later

    gated.let_through(100)
    job = setup.jobs.get(job_id)
    assert job is not None
    job.join(timeout=30)
    done = setup.state(job_id)
    assert done.status_code == 200
    assert "✓ finished" in done.text
    assert "data-job-running" not in done.text  # the form opens again; polling stops
    assert "hx-trigger" not in done.text
    docx = setup.client.get(_link(done.text, "docx"))
    assert DocxSource(BytesIO(docx.content)).load().blocks[0].text.startswith("แปล ")


def test_progress_counts_end_equal_to_the_report(setup: _Setup) -> None:
    setup.reply(_failing_on_secret)
    _, html = setup.post("policy_en.docx")
    job_id = _link(html, "docx").split("/")[-2]
    view = setup.jobs.get(job_id).view()  # type: ignore[union-attr]
    report = DocumentReport.model_validate(setup.client.get(_link(html, "report")).json())

    assert (view.done, view.total) == (report.blocks, report.blocks)
    assert (view.translated, view.skipped, view.failed) == (
        report.translated,
        report.skipped,
        report.failed,
    )
    assert report.failed == 1


def test_cancel_stops_the_run_and_no_further_model_call_is_made(
    setup: _Setup, gated: _GatedChat
) -> None:
    job_id = _job_id(setup.start("policy_en.docx"))
    assert job_id is not None
    gated.let_through(2)
    _wait_for(lambda: gated.calls == 3, "the third block's call to start")

    cancelled = setup.client.post(f"/ui/translate/document/jobs/{job_id}/cancel")

    assert cancelled.status_code == 200
    assert "Cancelling…" in cancelled.text
    assert "Cancel</button>" not in cancelled.text
    gated.let_through(100)  # the call in flight finishes; nothing after it starts
    job = setup.jobs.get(job_id)
    assert job is not None
    job.join(timeout=30)
    assert gated.calls == 3
    ended = setup.state(job_id)
    assert ended.status_code == 200
    assert '<span class="pill pending">cancelled</span>' in ended.text
    assert "Stopped at block 3 of 18." in ended.text
    assert "no DOCX was kept" in ended.text
    assert "data-job-running" not in ended.text
    for kind in ("docx", "report"):
        gone = setup.client.get(f"/ui/translate/document/jobs/{job_id}/{kind}")
        assert gone.status_code == 404


def test_a_job_that_fails_shows_the_error_panel_with_its_status(setup: _Setup) -> None:
    started = setup.start("scanned_en.pdf")
    assert started.status_code == 200  # the file is read on the job's thread

    status, html = setup.post("scanned_en.pdf")

    assert status == 422
    assert "<h3>This PDF has no text layer</h3>" in html
    assert "data-job-running" not in html


def test_an_unexpected_failure_is_a_500_panel_and_logs_the_type_only(
    setup: _Setup, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def broken(*args: object, **kwargs: object) -> object:
        raise RuntimeError(f"bug while handling {SECRET}")

    monkeypatch.setattr("parlance.api.dependencies.translate_file", broken)
    caplog.set_level(logging.DEBUG)

    status, html = setup.post("policy_en.docx")

    assert status == 500
    assert "Something went wrong" in html
    assert SECRET not in html
    assert SECRET not in caplog.text
    assert "RuntimeError" in caplog.text


def test_a_lost_job_after_a_restart_says_so_and_stops_polling(setup: _Setup) -> None:
    job_id = _job_id(setup.start("policy_en.docx"))
    setup.jobs.get(job_id or "").join(timeout=30)  # type: ignore[union-attr]
    setup.jobs = DocumentJobStore(clock=setup.clock)  # a new process: nothing kept

    response = setup.state(job_id or "")

    assert response.status_code == 404  # swapped in by htmx; it has no trigger
    assert "This translation is no longer here" in response.text
    assert "do not survive a server restart" in response.text
    assert "hx-trigger" not in response.text


def test_a_finished_job_is_gone_after_the_retention_time(setup: _Setup) -> None:
    job_id = _job_id(setup.start("policy_en.docx"))
    setup.jobs.get(job_id or "").join(timeout=30)  # type: ignore[union-attr]
    assert setup.state(job_id or "").status_code == 200
    setup.clock.now += 3600
    assert setup.state(job_id or "").status_code == 404


def test_a_reload_loads_the_job_into_the_result_area(setup: _Setup) -> None:
    html = setup.client.get("/ui/translate/document", params={"job": "abc_123"}).text
    loader = html.split('<section id="result"', 1)[1]
    assert 'hx-get="/ui/translate/document/jobs/abc_123"' in loader
    assert 'hx-trigger="load"' in loader
    assert "data-job-poll" in loader
    assert "What comes back" not in loader
    # The form can be locked: its fields sit in one fieldset app.js disables.
    assert '<fieldset id="document-fields"' in html
    assert "The form is locked while a document is translating." in html


def test_too_many_running_documents_is_a_readable_429(setup: _Setup, gated: _GatedChat) -> None:
    setup.jobs = DocumentJobStore(clock=setup.clock, max_running=1)
    first = setup.start("policy_en.docx")
    assert _job_id(first) is not None

    second = setup.start("policy_en.docx")

    assert second.status_code == 429
    assert "Documents are already translating" in second.text
    assert _job_id(second) is None
    gated.let_through(100)
    setup.jobs.get(_job_id(first) or "").join(timeout=30)  # type: ignore[union-attr]


def test_shutdown_cancels_running_jobs(setup: _Setup, gated: _GatedChat) -> None:
    job_id = _job_id(setup.start("policy_en.docx"))
    _wait_for(lambda: gated.calls == 1, "the first call")

    setup.jobs.cancel_all()
    gated.let_through(100)
    job = setup.jobs.get(job_id or "")
    assert job is not None
    job.join(timeout=30)

    assert job.view().status == "cancelled"
    assert gated.calls == 1


def test_the_store_keeps_at_most_max_kept_ended_jobs_and_expires_them() -> None:
    clock = _Clock()
    store = DocumentJobStore(retention_seconds=60, max_kept=2, clock=clock)

    def finished(job: DocumentJob) -> DocumentTranslation:
        return object()  # type: ignore[return-value]  # the store never looks inside

    jobs = [
        store.start(DocumentJob(f"{n}.docx", source_code="en", target_code="th", domain=None),
                    finished)
        for n in range(3)
    ]  # fmt: skip
    for job in jobs:
        job.join(timeout=30)
    assert len({job.id for job in jobs}) == 3
    assert all(len(job.id) >= 20 for job in jobs)  # unguessable
    assert store.get(jobs[0].id) is None  # the oldest went first
    assert store.get(jobs[2].id) is not None
    clock.now += 60
    assert store.get(jobs[2].id) is None


def test_app_js_shows_a_reload_panel_when_a_poll_loses_the_connection() -> None:
    script = (ROOT / "src" / "parlance" / "ui" / "static" / "app.js").read_text(encoding="utf-8")
    assert '"Lost the connection to the server"' in script
    assert "The translation may still be running. Reload the page to see where it is." in script
    assert 'closest("[data-job-poll]")' in script
    assert "window.location.reload()" in script
    assert 'querySelectorAll("[data-job-fields]")' in script
