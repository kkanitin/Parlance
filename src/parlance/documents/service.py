"""DOCX or PDF bytes in, translated DOCX bytes and a report out (PAR-83).

The one entry point the CLI (`parlance translate-document`) and the API
(`POST /translate/document`) share, so they check the same limits and produce the
same file. Steps: check the upload (type, size, content), validate the request,
turn a PDF into a source-language DOCX (`docx_builder`), read the DOCX into blocks
(`DocxSource`), translate them (`translate_document`) and write the translations into
the DOCX (`docx_writer`).

Errors raised here (all `DocumentSourceError`) carry no customer text, so callers
may show them: `UnsupportedDocumentError` (wrong type or content), `DocumentTooLargeError`
(size, pages or blocks over the limits), `NoTextLayerError` (scanned PDF) and
`DocumentSourceError` (unreadable file).
"""

import tempfile
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

from parlance.config import Settings
from parlance.documents.docx_builder import build_docx
from parlance.documents.docx_writer import write_docx
from parlance.documents.report import DocumentReport
from parlance.documents.translate import (
    TranslatedDocument,
    translate_document,
    validate_request,
)
from parlance.models import TranslationRequest
from parlance.pipeline.runner import TranslationPipeline
from parlance.profiles import get_profile
from parlance.sources.base import DocumentSourceError
from parlance.sources.document import DocumentSource
from parlance.sources.docx_source import DocxSource

DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
# Suffix -> how the file must start (a DOCX is a zip package).
SIGNATURES = {".docx": b"PK\x03\x04", ".pdf": b"%PDF-"}
SUPPORTED_SUFFIXES = tuple(SIGNATURES)


class UnsupportedDocumentError(DocumentSourceError):
    """Not a DOCX or PDF, or the content does not match the file type."""


class DocumentTooLargeError(DocumentSourceError):
    """Over the size, page or block limit."""


@dataclass(frozen=True)
class DocumentLimits:
    max_bytes: int
    max_pages: int
    max_blocks: int

    @classmethod
    def from_settings(cls, settings: Settings) -> "DocumentLimits":
        return cls(
            max_bytes=int(settings.document_max_mb * 1024 * 1024),
            max_pages=settings.document_max_pages,
            max_blocks=settings.document_max_blocks,
        )


@dataclass(frozen=True)
class DocumentTranslation:
    docx: bytes  # the translated DOCX
    report: DocumentReport
    translated: TranslatedDocument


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
) -> DocumentTranslation:
    """Translate a DOCX or PDF into a DOCX in ``request.target_lang``.

    ``request.text`` and ``request.context_before`` are ignored. Raises the errors
    listed in the module docstring, and the pipeline's request errors (unknown
    language or model: ValueError; no back-end: PipelineConfigError).
    """
    suffix = check_upload(filename, data, limits)
    validate_request(pipeline, request)
    original = (
        data
        if suffix == ".docx"
        else _pdf_as_docx(data, request.source_lang, limits, prefer_docling=prefer_docling)
    )
    document = DocxSource(BytesIO(original), name=f"document{suffix}").load()
    if len(document.blocks) > limits.max_blocks:
        raise DocumentTooLargeError(
            f"the document has {len(document.blocks)} paragraphs and cells to translate; "
            f"the limit is {limits.max_blocks}"
        )
    translated = translate_document(pipeline, document, request, concurrency=concurrency)
    out = BytesIO()
    write_docx(BytesIO(original), translated, request.target_lang, out)
    return DocumentTranslation(docx=out.getvalue(), report=translated.report, translated=translated)


def _pdf_as_docx(
    data: bytes, source_lang: str, limits: DocumentLimits, *, prefer_docling: bool = True
) -> bytes:
    import pymupdf  # noqa: PLC0415

    try:
        with pymupdf.open(stream=data, filetype="pdf") as pdf:  # type: ignore[no-untyped-call]
            pages = pdf.page_count
    except (pymupdf.FileDataError, RuntimeError, ValueError) as exc:
        raise DocumentSourceError("not a readable PDF file") from exc
    if pages > limits.max_pages:
        raise DocumentTooLargeError(f"the PDF has {pages} pages; the limit is {limits.max_pages}")
    # Docling and the text-layer check read from a path.
    with tempfile.TemporaryDirectory(prefix="parlance-") as directory:
        path = Path(directory) / "document.pdf"
        path.write_bytes(data)
        document = DocumentSource(path, prefer_docling=prefer_docling).load()
    out = BytesIO()
    build_docx(document, get_profile(source_lang)).save(out)
    return out.getvalue()
