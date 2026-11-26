"""DOCX, PDF or page-image bytes in, translated DOCX bytes and a report out (PAR-83).

The one entry point the CLI (`parlance translate-document`) and the API
(`POST /translate/document`) share, so they check the same limits and produce the
same file. Steps: check the upload (type, size, content), validate the request,
turn a PDF (scanned pages through OCR) or a PNG/JPEG page image (OCR, PAR-104) into
a source-language DOCX (`docx_builder`), read the DOCX into blocks (`DocxSource`),
translate them (`translate_document`) and write the translations into the DOCX
(`docx_writer`).

Errors raised here (all `DocumentSourceError`) carry no customer text, so callers
may show them: `UnsupportedDocumentError` (wrong type or content), `DocumentTooLargeError`
(size, pages, pixels or blocks over the limits), `NoTextLayerError` (scanned PDF and
no OCR), `OcrUnavailableError` (an image and no OCR) and `DocumentSourceError`
(unreadable file).
"""

import tempfile
from dataclasses import dataclass, field
from io import BytesIO
from pathlib import Path

from parlance.config import Settings
from parlance.documents.docx_builder import build_docx
from parlance.documents.docx_writer import write_docx
from parlance.documents.report import DocumentReport
from parlance.documents.translate import (
    DocumentProgress,
    TranslatedDocument,
    translate_document,
    validate_request,
)
from parlance.models import TranslationRequest
from parlance.pipeline.runner import TranslationPipeline
from parlance.profiles import LanguageProfile, get_profile
from parlance.sources.base import Document, DocumentSourceError
from parlance.sources.document import DocumentSource
from parlance.sources.docx_source import DocxSource
from parlance.sources.ocr import OCR_KEY, ImageTooLargeError, OcrEngine, read_image

DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
# Suffix -> how the file must start (a DOCX is a zip package).
SIGNATURES = {
    ".docx": b"PK\x03\x04",
    ".pdf": b"%PDF-",
    ".png": b"\x89PNG\r\n\x1a\n",
    ".jpg": b"\xff\xd8\xff",
    ".jpeg": b"\xff\xd8\xff",
}
SUPPORTED_SUFFIXES = tuple(SIGNATURES)
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg")


class UnsupportedDocumentError(DocumentSourceError):
    """Not a DOCX, PDF, PNG or JPEG, or the content does not match the file type."""


class DocumentTooLargeError(DocumentSourceError):
    """Over the size, page, pixel or block limit."""


@dataclass(frozen=True)
class DocumentLimits:
    max_bytes: int
    max_pages: int
    max_blocks: int
    max_image_pixels: int = 50_000_000

    @classmethod
    def from_settings(cls, settings: Settings) -> "DocumentLimits":
        return cls(
            max_bytes=int(settings.document_max_mb * 1024 * 1024),
            max_pages=settings.document_max_pages,
            max_blocks=settings.document_max_blocks,
            max_image_pixels=int(settings.document_max_image_megapixels * 1_000_000),
        )


@dataclass(frozen=True)
class OcrOptions:
    """How scanned PDF pages and images are read; no ``engine`` means no OCR."""

    engine: OcrEngine | None = None
    dpi: int = 300


@dataclass(frozen=True)
class DocumentTranslation:
    docx: bytes  # the translated DOCX
    report: DocumentReport
    translated: TranslatedDocument
    source: Document = field(default_factory=lambda: Document(blocks=[]))  # PDF/image only


def check_upload(filename: str, data: bytes, limits: DocumentLimits) -> str:
    """The file's suffix, once its type, size and first bytes are acceptable."""
    suffix = Path(filename).suffix.lower()
    if suffix not in SIGNATURES:
        supported = ", ".join(SUPPORTED_SUFFIXES)
        raise UnsupportedDocumentError(
            f"unsupported file type {suffix or '(none)'!r}; use {supported}"
        )
    if len(data) > limits.max_bytes:
        raise DocumentTooLargeError(
            f"the file is {len(data) / 1024 / 1024:.1f} MB; the limit is "
            f"{limits.max_bytes / 1024 / 1024:.0f} MB"
        )
    if not data.startswith(SIGNATURES[suffix]):
        raise UnsupportedDocumentError(f"the file's content is not a {suffix} file")
    return suffix


def translate_file(
    data: bytes,
    filename: str,
    request: TranslationRequest,
    pipeline: TranslationPipeline,
    limits: DocumentLimits,
    *,
    concurrency: int = 1,
    prefer_docling: bool = True,
    ocr: OcrOptions | None = None,
    progress: DocumentProgress | None = None,
    window_size: int = 2,
) -> DocumentTranslation:
    """Translate a DOCX, PDF or page image into a DOCX in ``request.target_lang``.

    ``request.text`` and ``request.context_before`` are ignored. Raises the errors
    listed in the module docstring, and the pipeline's request errors (unknown
    language, register, mode or model: `RequestError`; no back-end: PipelineConfigError).
    ``progress`` (the UI's long-document path, PAR-151) hears the block count once the
    file is read and each finished block, and can stop the run between blocks
    (`DocumentCancelledError`).
    """
    suffix = check_upload(filename, data, limits)
    validate_request(pipeline, request)
    ocr = ocr or OcrOptions()
    profile = get_profile(request.source_lang)
    source = Document(blocks=[])
    if suffix == ".docx":
        original = data
    else:
        if suffix in IMAGE_SUFFIXES:
            source = _read_image(data, profile, limits, ocr)
        else:
            source = _read_pdf(data, profile, limits, ocr, prefer_docling=prefer_docling)
        buffer = BytesIO()
        build_docx(source, profile).save(buffer)
        original = buffer.getvalue()
    document = DocxSource(BytesIO(original), name=f"document{suffix}").load()
    if len(document.blocks) > limits.max_blocks:
        raise DocumentTooLargeError(
            f"the document has {len(document.blocks)} paragraphs and cells to translate; "
            f"the limit is {limits.max_blocks}"
        )
    if progress is not None:
        progress.started(len(document.blocks))
    translated = translate_document(
        pipeline,
        document,
        request,
        concurrency=concurrency,
        on_block=progress.block_done if progress else None,
        stop=progress.should_stop if progress else None,
        window_size=window_size,
    )
    out = BytesIO()
    write_docx(BytesIO(original), translated, request.target_lang, out)
    report = translated.report.model_copy(
        update={
            "ocr_blocks": sum(OCR_KEY in block.metadata for block in source.blocks),
            "unread_pages": source.unread_pages,
        }
    )
    return DocumentTranslation(
        docx=out.getvalue(), report=report, translated=translated, source=source
    )


def _read_image(
    data: bytes, profile: LanguageProfile, limits: DocumentLimits, ocr: OcrOptions
) -> Document:
    try:
        return read_image(data, ocr.engine, profile, max_pixels=limits.max_image_pixels)
    except ImageTooLargeError as exc:
        raise DocumentTooLargeError(str(exc)) from exc


def _read_pdf(
    data: bytes,
    profile: LanguageProfile,
    limits: DocumentLimits,
    ocr: OcrOptions,
    *,
    prefer_docling: bool,
) -> Document:
    import pymupdf  # noqa: PLC0415

    try:
        with pymupdf.open(stream=data, filetype="pdf") as pdf:  # type: ignore[no-untyped-call]
            pages = pdf.page_count
    except (pymupdf.FileDataError, RuntimeError, ValueError) as exc:
        raise DocumentSourceError("not a readable PDF file") from exc
    if pages > limits.max_pages:
        raise DocumentTooLargeError(f"the PDF has {pages} pages; the limit is {limits.max_pages}")
    # Docling, the text-layer check and page rendering read from a path.
    with tempfile.TemporaryDirectory(prefix="parlance-") as directory:
        path = Path(directory) / "document.pdf"
        path.write_bytes(data)
        try:
            return _load_pdf(path, profile, limits, ocr, prefer_docling=prefer_docling)
        except ImageTooLargeError as exc:
            raise DocumentTooLargeError(str(exc)) from exc


def _load_pdf(
    path: Path,
    profile: LanguageProfile,
    limits: DocumentLimits,
    ocr: OcrOptions,
    *,
    prefer_docling: bool,
) -> Document:
    return DocumentSource(
        path,
        prefer_docling=prefer_docling,
        ocr=ocr.engine,
        language=profile,
        ocr_dpi=ocr.dpi,
        ocr_max_pixels=limits.max_image_pixels,
    ).load()
