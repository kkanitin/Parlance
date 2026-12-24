import json
import logging
from collections.abc import Callable, Iterator
from io import BytesIO
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner, Result

from parlance import cli
from parlance.api.app import app, get_document_options, get_pipeline
from parlance.api.dependencies import DocumentOptions, document_or_http_error
from parlance.config import Settings
from parlance.documents import cli as documents_cli
from parlance.documents.report import BlockOutcome
from parlance.documents.service import (
    DOCX_MEDIA_TYPE,
    DocumentLimits,
    DocumentTooLargeError,
    OcrOptions,
    UnsupportedDocumentError,
    check_upload,
    translate_file,
)
from parlance.documents.translate import DocumentCancelledError
from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, TranslationRequest
from parlance.pipeline.runner import TranslationPipeline
from parlance.prompt_template import PromptBuilder
from parlance.sources.docx_source import DocxSource, open_word
from parlance.sources.ocr import OcrEngineError, OcrLine, OcrUnavailableError, RapidOcrEngine
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from tests.fakes import FakeChatModel, FakeOcrEngine
from tests.ocr_samples import ENGLISH_PAGE

# Both methods are off by default (PAR-246).
pytestmark = pytest.mark.usefixtures("translation_methods_on")

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "src" / "parlance" / "prompts"
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "documents"
SECRET = "Excess"  # in the DOCX fixture; the fake model fails on it in some tests

LIMITS = DocumentLimits(max_bytes=5 * 1024 * 1024, max_pages=50, max_blocks=500)


def _thai(text: str) -> str:
    return f"แปล {text}"


def _failing_on_secret(text: str) -> str:
    if SECRET in text:
        raise TimeoutError(f"provider timed out on: {text}")
    return _thai(text)


def _pipeline(
    terms: list[GlossaryTerm], reply: Callable[[str], str] = _thai
) -> TranslationPipeline:
    return TranslationPipeline(
        glossary=InMemoryGlossaryRepository(terms + reverse_terms(terms)),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=FakeChatModel(reply=reply),
    )


def _request() -> TranslationRequest:
    return TranslationRequest(text="", source_lang="en", target_lang="th", mode="full")


# --- service: checks shared by CLI and API --------------------------------------------


def test_uploads_are_checked_for_type_size_and_content() -> None:
    docx_bytes = (FIXTURES / "policy_en.docx").read_bytes()
    assert check_upload("policy.DOCX", docx_bytes, LIMITS) == ".docx"
    with pytest.raises(UnsupportedDocumentError, match=r"unsupported file type '\.txt'"):
        check_upload("notes.txt", b"hello", LIMITS)
    with pytest.raises(UnsupportedDocumentError, match=r"not a \.pdf file"):
        check_upload("renamed.pdf", docx_bytes, LIMITS)
    small = DocumentLimits(max_bytes=1024, max_pages=50, max_blocks=500)
    with pytest.raises(DocumentTooLargeError, match="limit is 0 MB"):
        check_upload("policy.docx", docx_bytes, small)


def test_page_and_block_limits(glossary_terms: list[GlossaryTerm]) -> None:
    pdf = (FIXTURES / "policy_en.pdf").read_bytes()
    no_pages = DocumentLimits(max_bytes=LIMITS.max_bytes, max_pages=0, max_blocks=500)
    with pytest.raises(DocumentTooLargeError, match="1 pages; the limit is 0"):
        translate_file(pdf, "p.pdf", _request(), _pipeline(glossary_terms), no_pages)
    few_blocks = DocumentLimits(max_bytes=LIMITS.max_bytes, max_pages=50, max_blocks=3)
    docx_bytes = (FIXTURES / "policy_en.docx").read_bytes()
    with pytest.raises(DocumentTooLargeError, match="18 paragraphs and cells"):
        translate_file(docx_bytes, "p.docx", _request(), _pipeline(glossary_terms), few_blocks)


@pytest.mark.parametrize("name", ["policy_en.docx", "policy_en.pdf"])
def test_docx_and_pdf_come_back_as_translated_docx(
    name: str, glossary_terms: list[GlossaryTerm]
) -> None:
    data = (FIXTURES / name).read_bytes()

    result = translate_file(
        data, name, _request(), _pipeline(glossary_terms), LIMITS, prefer_docling=False
    )

    blocks = DocxSource(BytesIO(result.docx)).load().blocks
    assert blocks[0].text == "แปล Sample Motor Insurance Policy"
    assert result.report.failed == 0
    assert result.report.translated == sum(b.text.startswith("แปล ") for b in blocks)


class _StopAfter:
    """A `DocumentProgress` that asks to stop once ``calls`` model calls have started
    (PAR-151): a fixed point, however the worker threads interleave."""

    def __init__(self, calls: int, chat: FakeChatModel | None = None) -> None:
        self.stop_after = calls
        self.chat = chat
        self.total: int | None = None
        self.outcomes: list[BlockOutcome] = []

    def started(self, blocks: int) -> None:
        self.total = blocks

    def block_done(self, outcome: BlockOutcome) -> None:
        self.outcomes.append(outcome)

    def should_stop(self) -> bool:  # asked from worker threads
        calls = len(self.chat.prompts) if self.chat is not None else 0
        return calls >= self.stop_after


@pytest.mark.parametrize("concurrency", [1, 4])
def test_progress_hears_every_block_and_stops_the_run(
    glossary_terms: list[GlossaryTerm], concurrency: int
) -> None:
    data = (FIXTURES / "policy_en.docx").read_bytes()
    chat = FakeChatModel(reply=_thai)
    pipeline = TranslationPipeline(
        glossary=InMemoryGlossaryRepository(glossary_terms),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=chat,
    )

    everything = _StopAfter(1000)
    translate_file(data, "p.docx", _request(), pipeline, LIMITS, progress=everything)
    assert everything.total == 18
    assert [o.index for o in everything.outcomes] == list(range(18))
    chat.prompts.clear()

    stopped = _StopAfter(3, chat)
    with pytest.raises(DocumentCancelledError):
        translate_file(
            data, "p.docx", _request(), pipeline, LIMITS, concurrency=concurrency, progress=stopped
        )
    # Each block asks before its call: once told to stop, only workers already past the
    # check (at most one per other worker) still call the model.
    assert 3 <= len(chat.prompts) <= 3 + (concurrency - 1)
    if concurrency == 1:
        assert len(chat.prompts) == 3
        assert len(stopped.outcomes) >= 3


def test_a_cancelled_document_is_not_an_http_error(glossary_terms: list[GlossaryTerm]) -> None:
    data = (FIXTURES / "policy_en.docx").read_bytes()
    options = DocumentOptions(limits=LIMITS, concurrency=1, prefer_docling=False)
    with pytest.raises(DocumentCancelledError):
        document_or_http_error(
            _pipeline(glossary_terms), options, data, "p.docx", _request(), progress=_StopAfter(0)
        )


# --- CLI -------------------------------------------------------------------------------


@pytest.fixture
def run_cli(
    glossary_terms: list[GlossaryTerm], monkeypatch: pytest.MonkeyPatch
) -> Callable[..., Result]:
    def run(
        *args: str, reply: Callable[[str], str] = _thai, settings: Settings | None = None
    ) -> Result:
        pipeline = _pipeline(glossary_terms, reply)
        monkeypatch.setattr(documents_cli, "build_or_exit", lambda *a, **k: pipeline)
        if settings is not None:
            monkeypatch.setattr(documents_cli, "get_settings", lambda: settings)
        return CliRunner().invoke(cli.app, ["translate-document", *args])

    return run


def test_cli_writes_the_translated_docx_and_a_report(
    run_cli: Callable[..., Result], tmp_path: Path
) -> None:
    source = tmp_path / "policy.docx"
    source.write_bytes((FIXTURES / "policy_en.docx").read_bytes())

    result = run_cli(str(source), "--from", "en", "--to", "th")

    assert result.exit_code == 0, result.output
    out = tmp_path / "policy.th.docx"
    report = json.loads((tmp_path / "policy.th.docx.report.json").read_text(encoding="utf-8"))
    assert DocxSource(out).load().blocks[0].text == "แปล Sample Motor Insurance Policy"
    assert (report["translated"], report["skipped"], report["failed"]) == (16, 2, 0)
    assert "16 translated, 2 skipped, 0 failed" in result.output


def test_cli_translates_a_pdf_to_the_named_output(
    run_cli: Callable[..., Result], tmp_path: Path
) -> None:
    out = tmp_path / "out.docx"
    report = tmp_path / "r.json"

    result = run_cli(
        str(FIXTURES / "policy_en.pdf"), "--out", str(out), "--report", str(report), "--no-docling"
    )

    assert result.exit_code == 0, result.output
    texts = [b.text for b in DocxSource(out).load().blocks]
    assert "แปล 1.1 The insured must tell the insurer about any change of address." in texts
    # `document` is the default (ADR 0013).
    assert json.loads(report.read_text(encoding="utf-8"))["mode"] == "document"


def test_cli_reports_failed_blocks_but_still_writes_the_file(
    run_cli: Callable[..., Result], tmp_path: Path
) -> None:
    out = tmp_path / "out.docx"
    result = run_cli(str(FIXTURES / "policy_en.docx"), "--out", str(out), reply=_failing_on_secret)

    assert result.exit_code == 0, result.output
    assert "warning: 1 blocks failed and were left untranslated: 4" in result.output
    assert out.exists()


@pytest.mark.parametrize(
    ("name", "message"),
    [("scanned_en.pdf", "no text layer"), ("build_fixtures.py", "unsupported file type '.py'")],
)
def test_cli_errors_are_clear_and_write_nothing(
    run_cli: Callable[..., Result], tmp_path: Path, name: str, message: str
) -> None:
    out = tmp_path / "out.docx"
    result = run_cli(str(FIXTURES / name), "--out", str(out))

    assert result.exit_code == 2
    assert message in result.output
    assert "Traceback" not in result.output
    assert not out.exists()


def test_cli_refuses_an_oversized_file(run_cli: Callable[..., Result], tmp_path: Path) -> None:
    result = run_cli(
        str(FIXTURES / "policy_en.docx"),
        "--out",
        str(tmp_path / "out.docx"),
        settings=Settings(document_max_mb=0.001),
    )
    assert result.exit_code == 2
    assert "the limit is 0 MB" in result.output


# --- API -------------------------------------------------------------------------------


@pytest.fixture
def client(glossary_terms: list[GlossaryTerm]) -> Iterator[Callable[..., TestClient]]:
    def make(reply: Callable[[str], str] = _thai, limits: DocumentLimits = LIMITS) -> TestClient:
        pipeline = _pipeline(glossary_terms, reply)
        app.dependency_overrides[get_pipeline] = lambda: pipeline
        app.dependency_overrides[get_document_options] = lambda: DocumentOptions(
            limits=limits, concurrency=2, prefer_docling=False
        )
        return TestClient(app)

    yield make
    app.dependency_overrides.clear()


def _post(client: TestClient, name: str, data: bytes | None = None, **form: str) -> Any:
    body = data if data is not None else (FIXTURES / name).read_bytes()
    fields = {"source_lang": "en", "target_lang": "th"} | form
    return client.post("/translate/document", files={"file": (name, body)}, data=fields)


@pytest.mark.parametrize("name", ["policy_en.docx", "policy_en.pdf"])
def test_api_returns_a_translated_docx_with_the_report_in_a_header(
    client: Callable[..., TestClient], name: str
) -> None:
    response = _post(client(), name)

    assert response.status_code == 200, response.text
    assert response.headers["content-type"] == DOCX_MEDIA_TYPE
    assert response.headers["content-disposition"] == ('attachment; filename="translated.th.docx"')
    report = json.loads(response.headers["x-parlance-report"])
    assert report["failed"] == 0
    assert report["mode"] == "document"  # the default (ADR 0013)
    blocks = DocxSource(BytesIO(response.content)).load().blocks
    assert blocks[0].text == "แปล Sample Motor Insurance Policy"


@pytest.mark.parametrize(
    ("upload", "form", "status", "detail"),
    [
        (("notes.txt", b"hello"), {}, 415, "unsupported file type"),
        (("renamed.docx", b"%PDF-1.7"), {}, 415, "not a .docx file"),
        (("scanned_en.pdf", None), {}, 422, "no text layer"),
        (("broken.docx", b"PK\x03\x04 not really a zip"), {}, 422, "not a readable DOCX"),
        (("policy_en.docx", None), {"target_lang": "xx"}, 422, "No profile for 'xx'"),
        (("policy_en.docx", None), {"model": "not/configured"}, 422, "not configured"),
    ],
)
def test_api_errors_are_4xx_with_a_clear_detail(
    client: Callable[..., TestClient],
    upload: tuple[str, bytes | None],
    form: dict[str, str],
    status: int,
    detail: str,
) -> None:
    name, data = upload
    response = _post(client(), name, data, **form)

    assert response.status_code == status
    assert detail in response.json()["detail"]


@pytest.mark.parametrize(
    "target_lang", ['th-x"; filename="evil.exe', "th-x\r\nX-Evil: 1", "th;x", "th x"]
)
def test_a_target_lang_outside_letters_digits_and_hyphens_is_422(
    client: Callable[..., TestClient], target_lang: str
) -> None:
    response = _post(client(), "policy_en.docx", target_lang=target_lang)

    assert response.status_code == 422, response.headers
    for name, value in response.headers.items():
        if name != "content-type":  # "application/json" has no request text
            assert not any(c in value for c in '";\r\n'), (name, value)
        assert "evil" not in value.lower()


def test_the_download_name_uses_the_resolved_language_code(
    client: Callable[..., TestClient],
) -> None:
    response = _post(client(), "policy_en.docx", target_lang="TH-th")

    assert response.status_code == 200, response.text
    assert response.headers["content-disposition"] == 'attachment; filename="translated.th.docx"'


def test_api_refuses_an_oversized_upload(client: Callable[..., TestClient]) -> None:
    small = DocumentLimits(max_bytes=1024, max_pages=50, max_blocks=500)
    response = _post(client(limits=small), "policy_en.docx")
    assert response.status_code == 413


def test_api_logs_no_customer_text_and_reports_failed_blocks(
    client: Callable[..., TestClient], caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)

    response = _post(client(reply=_failing_on_secret), "policy_en.docx")

    assert response.status_code == 200
    report = json.loads(response.headers["x-parlance-report"])
    assert report["failed_blocks"] == [{"index": 4, "kind": "clause", "error": "TimeoutError"}]
    assert SECRET not in response.headers["x-parlance-report"]
    assert SECRET not in caplog.text
    assert "policy_en" not in caplog.text


# --- OCR: page images and scanned pages (PAR-104) --------------------------------------


@pytest.fixture(autouse=True)
def _no_real_ocr(monkeypatch: pytest.MonkeyPatch) -> None:
    """A developer's installed `ocr` extra must not change what these tests see."""
    monkeypatch.setattr(documents_cli, "build_ocr_engine", lambda settings: None)


def _ocr(lines: list[OcrLine] = ENGLISH_PAGE) -> OcrOptions:
    return OcrOptions(engine=FakeOcrEngine(lines), dpi=72)


@pytest.mark.parametrize("name", ["ocr_th.png", "ocr_en.jpg", "scanned_en.pdf"])
def test_images_and_scans_are_read_by_ocr_into_a_translated_docx(
    name: str, glossary_terms: list[GlossaryTerm]
) -> None:
    data = (FIXTURES / name).read_bytes()

    result = translate_file(data, name, _request(), _pipeline(glossary_terms), LIMITS, ocr=_ocr())

    blocks = DocxSource(BytesIO(result.docx)).load().blocks
    assert [b.text for b in blocks][:2] == [
        "แปล Sample Motor Insurance Policy",
        "แปล Part A General Conditions",
    ]
    assert result.report.ocr_blocks == 12
    assert result.report.unread_pages == []
    assert len(open_word(BytesIO(result.docx)).tables) == 1


def test_an_image_needs_ocr_and_a_sane_size(glossary_terms: list[GlossaryTerm]) -> None:
    data = (FIXTURES / "ocr_th.png").read_bytes()
    with pytest.raises(OcrUnavailableError, match="an image needs OCR"):
        translate_file(data, "scan.png", _request(), _pipeline(glossary_terms), LIMITS)
    small = DocumentLimits(
        max_bytes=LIMITS.max_bytes, max_pages=50, max_blocks=500, max_image_pixels=1000
    )
    with pytest.raises(DocumentTooLargeError, match="1412x1001 pixels"):
        translate_file(data, "scan.png", _request(), _pipeline(glossary_terms), small, ocr=_ocr())


def test_a_scanned_page_without_ocr_is_reported(glossary_terms: list[GlossaryTerm]) -> None:
    data = (FIXTURES / "mixed_en.pdf").read_bytes()

    result = translate_file(
        data, "m.pdf", _request(), _pipeline(glossary_terms), LIMITS, prefer_docling=False
    )

    assert result.report.unread_pages == [2]
    assert result.report.ocr_blocks == 0


def test_cli_reads_an_image_with_ocr_and_warns_about_unread_pages(
    run_cli: Callable[..., Result], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        documents_cli, "build_ocr_engine", lambda settings: FakeOcrEngine(ENGLISH_PAGE)
    )
    out = tmp_path / "scan.docx"
    result = run_cli(str(FIXTURES / "ocr_en.jpg"), "--out", str(out))
    assert result.exit_code == 0, result.output
    assert "note: 12 blocks were read by OCR" in result.output
    assert DocxSource(out).load().blocks[0].text == "แปล Sample Motor Insurance Policy"

    monkeypatch.setattr(documents_cli, "build_ocr_engine", lambda settings: None)
    result = run_cli(str(FIXTURES / "mixed_en.pdf"), "--out", str(out), "--no-docling")
    assert result.exit_code == 0, result.output
    assert "pages with no text were not read (no OCR installed): 2" in result.output


def test_api_reads_an_uploaded_image_with_ocr(
    client: Callable[..., TestClient], glossary_terms: list[GlossaryTerm]
) -> None:
    api = client()
    pipeline = _pipeline(glossary_terms)
    app.dependency_overrides[get_pipeline] = lambda: pipeline
    app.dependency_overrides[get_document_options] = lambda: DocumentOptions(
        limits=LIMITS, concurrency=1, prefer_docling=False, ocr=_ocr()
    )

    response = _post(api, "ocr_en.jpg")

    assert response.status_code == 200, response.text
    assert json.loads(response.headers["x-parlance-report"])["ocr_blocks"] == 12


def test_api_refuses_an_image_without_ocr(client: Callable[..., TestClient]) -> None:
    response = _post(client(), "ocr_th.png")
    assert response.status_code == 422
    assert "an image needs OCR" in response.json()["detail"]


def test_api_reports_a_failing_ocr_engine_as_503(
    client: Callable[..., TestClient], glossary_terms: list[GlossaryTerm]
) -> None:
    class Broken(FakeOcrEngine):
        def read(self, image: bytes, script: str) -> list[OcrLine]:
            raise OcrEngineError("the OCR engine failed (RuntimeError)")

    api = client()
    app.dependency_overrides[get_document_options] = lambda: DocumentOptions(
        limits=LIMITS, concurrency=1, prefer_docling=False, ocr=OcrOptions(engine=Broken([]))
    )

    response = _post(api, "ocr_en.jpg")

    assert response.status_code == 503
    assert response.json()["detail"] == "the OCR engine failed (RuntimeError)"


def test_download_ocr_models_needs_the_extra_then_loads_both_scripts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = CliRunner().invoke(cli.app, ["download-ocr-models"])
    assert result.exit_code == 2
    assert "uv sync --extra ocr" in result.output

    engine = RapidOcrEngine()
    built: list[str] = []

    def build(script: str) -> object:
        built.append(script)
        return object()

    monkeypatch.setattr(engine, "_build", build)
    monkeypatch.setattr(documents_cli, "build_ocr_engine", lambda settings: engine)

    result = CliRunner().invoke(cli.app, ["download-ocr-models"])

    assert result.exit_code == 0, result.output
    assert built == ["thai", "latin"]
    assert "OCR models ready" in result.output
