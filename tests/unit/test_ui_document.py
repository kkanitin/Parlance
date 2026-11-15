"""Document page (PAR-150): upload, report, downloads and readable errors.

Stubbed model only; the page goes through the same `get_pipeline`, `get_document_options`
and `document_or_http_error` as `POST /translate/document`.
"""

import json
import logging
import re
from collections.abc import Callable, Iterator
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from parlance.api.app import app, get_document_options, get_pipeline
from parlance.api.dependencies import DocumentOptions
from parlance.api.upload_limit import ENVELOPE_BYTES
from parlance.documents.report import DocumentReport
from parlance.documents.service import DOCX_MEDIA_TYPE, DocumentLimits, OcrOptions
from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.pipeline.runner import TranslationPipeline
from parlance.sources.docx_source import DocxSource
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from parlance.ui.document import pages_label
from parlance.ui.document_store import DocumentStore, get_document_store, retention_label
from tests.fakes import FakeChatModel, FakeOcrEngine
from tests.ocr_samples import ENGLISH_PAGE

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
        self.store = DocumentStore(clock=self.clock)
        self.chat = FakeChatModel(reply=_thai)
        self.options = DocumentOptions(limits=LIMITS, concurrency=1, prefer_docling=False)
        app.dependency_overrides[get_pipeline] = self.pipeline
        app.dependency_overrides[get_document_options] = lambda: self.options
        app.dependency_overrides[get_document_store] = lambda: self.store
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

    def post(self, name: str, data: bytes | None = None, **form: str) -> tuple[int, str]:
        body = data if data is not None else (FIXTURES / name).read_bytes()
        fields = {"pair": "en-th", "domain": "insurance", "mode": "full"} | form  # as sent
        response = self.client.post(
            "/ui/translate/document", files={"file": (name, body)}, data=fields
        )
        assert response.headers["content-type"] == "text/html; charset=utf-8"
        return response.status_code, response.text


@pytest.fixture
def setup(glossary_terms: list[GlossaryTerm]) -> Iterator[_Setup]:
    yield _Setup(glossary_terms)
    app.dependency_overrides.clear()


def _link(html: str, kind: str) -> str:
    match = re.search(rf'href="(/ui/translate/document/[\w-]+/{kind})"', html)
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
    assert '<option value="full" selected>' in html
    assert "it is not installed here" in html  # no OCR engine in the options
    assert "stay here for 1 hour" in html


def test_the_switch_links_text_and_document_and_shows_media_as_not_yet(setup: _Setup) -> None:
    document = setup.client.get("/ui/translate/document").text
    text = setup.client.get("/ui/translate").text

    assert '<a href="/ui/translate/document" aria-current="page">Document</a>' in document
    assert '<a href="/ui/translate" >Text</a>' in document
    assert '<a href="/ui/translate" aria-current="page">Text</a>' in text
    # Not a link: out of the tab order, with visible text saying it is not available.
    for html in (document, text):
        switch = html.split('<nav class="switch"', 1)[1].split("</nav>", 1)[0]
        media = switch.split('class="switch-off"', 1)[1]
        assert media.startswith(' aria-disabled="true">Audio or video')
        assert "not yet" in media
        assert "<a" not in media
        assert "tabindex" not in media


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
        response = setup.client.get(f"/ui/translate/document/not-a-real-id/{kind}")
        assert response.status_code == 404
        assert "This translation is no longer here" in response.text


# --- the store --------------------------------------------------------------------------


def test_the_store_keeps_at_most_max_kept_and_expires_entries() -> None:
    clock = _Clock()
    store = DocumentStore(retention_seconds=60, max_kept=2, clock=clock)
    translation = object()  # the store never looks inside
    ids = [
        store.keep(
            f"{n}.docx",
            source_code="en",
            target_code="th",
            domain=None,
            translation=translation,  # type: ignore[arg-type]
        ).id
        for n in range(3)
    ]
    assert len(set(ids)) == 3
    assert all(len(i) >= 20 for i in ids)  # unguessable
    assert store.get(ids[0]) is None  # the oldest went first
    assert store.get(ids[2]) is not None
    clock.now += 60
    assert store.get(ids[2]) is None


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
