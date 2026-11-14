"""PDF/DOCX input.

DOCX is read by `docx_source.DocxSource` (python-docx, with a locator per block).
For PDF, Docling (``uv sync --extra docs``) is preferred because it recovers headings,
list items and table cells. For a PDF, Docling decides the structure and the text
of each item or cell is read from the PDF's text layer by PyMuPDF inside the box
Docling found (Docling's own parser breaks Thai words apart). Without Docling,
PDFs fall back to PyMuPDF text blocks with a numbering heuristic for clauses.
"""

from collections.abc import Callable
from pathlib import Path
from typing import Any

from parlance.profiles import LanguageProfile
from parlance.sources.base import (
    CLAUSE_NUMBER,
    Block,
    BlockKind,
    Document,
    DocumentSourceError,
)
from parlance.sources.docx_source import DocxSource
from parlance.sources.ocr import (
    OCR_SETUP_HINT,
    ImageTooLargeError,
    OcrEngine,
    layout_blocks,
    with_headings,
)

__all__ = ["DocumentSource", "DocumentSourceError", "NoTextLayerError"]


# Docling item labels -> our block kinds. Anything unlisted becomes a paragraph.
_DOCLING_KINDS: dict[str, BlockKind] = {
    "title": "title",
    "section_header": "heading",
    "list_item": "list_item",
    "caption": "caption",
}


class NoTextLayerError(DocumentSourceError):
    """A PDF whose pages carry no text, only images (a scan or a photo)."""


class DocumentSource:
    """Loads a PDF or DOCX file, preserving headings, clauses and tables.

    PDF pages without text (scans) are read by ``ocr`` in the script of ``language``
    (the document's source language). Without an engine, a PDF with no text at all
    raises `NoTextLayerError`, and text-less pages of a text PDF are listed in
    ``Document.unread_pages``.
    """

    def __init__(
        self,
        path: Path,
        prefer_docling: bool = True,
        *,
        ocr: OcrEngine | None = None,
        language: LanguageProfile | None = None,
        ocr_dpi: int = 300,
        ocr_max_pixels: int = 50_000_000,
    ) -> None:
        self._path = path
        self._prefer_docling = prefer_docling
        self._ocr = ocr if language is not None else None
        self._language = language
        self._ocr_dpi = ocr_dpi
        self._ocr_max_pixels = ocr_max_pixels

    def load(self) -> Document:
        suffix = self._path.suffix.lower()
        if suffix not in {".pdf", ".docx"}:
            raise DocumentSourceError(f"Unsupported file type: {suffix}")
        if suffix == ".docx":
            # python-docx keeps a locator per block, so a translation can go back in place.
            return DocxSource(self._path).load()
        page_count, empty = _scanned_pages(self._path)
        if len(empty) == page_count:
            if self._ocr is None or self._language is None:
                raise NoTextLayerError(
                    "the PDF has no text layer (scanned or image-only pages); "
                    f"{OCR_SETUP_HINT} to read it"
                )
            blocks = self._ocr_pages(empty, first_table=0)
            return Document(blocks=with_headings(blocks), source_name=self._path.name)
        if self._prefer_docling and _docling_available():
            document = _load_with_docling(self._path)
        else:
            document = _load_with_pymupdf(self._path)
        if not empty:
            return document
        if self._ocr is None:
            return document.model_copy(update={"unread_pages": empty})
        return self._insert_ocr_pages(document, empty)

    def _ocr_pages(self, pages: list[int], first_table: int) -> list[Block]:
        import pymupdf  # noqa: PLC0415

        assert self._ocr is not None  # noqa: S101 - narrows the type for mypy; an invariant, not input validation
        assert self._language is not None  # noqa: S101
        blocks: list[Block] = []
        table = first_table
        with pymupdf.open(self._path) as pdf:  # type: ignore[no-untyped-call]
            for page in pages:
                dpi = _render_dpi(pdf[page - 1].rect, self._ocr_dpi, self._ocr_max_pixels, page)
                image = pdf[page - 1].get_pixmap(dpi=dpi).tobytes("png")
                lines = self._ocr.read(image, self._language.ocr_script)
                page_blocks = layout_blocks(lines, self._language, page=page, first_table=table)
                table = 1 + max(
                    (int(b.metadata["table"]) for b in page_blocks if "table" in b.metadata),
                    default=table - 1,
                )
                blocks.extend(page_blocks)
        return blocks

    def _insert_ocr_pages(self, document: Document, pages: list[int]) -> Document:
        """OCR the scanned pages of a text PDF and put their blocks in page order.

        Text-layer blocks of those pages (a stamped page number) are replaced: OCR
        reads the whole rendered page, stamp included.
        """
        tables = [int(b.metadata["table"]) for b in document.blocks if "table" in b.metadata]
        scanned = with_headings(self._ocr_pages(pages, first_table=max(tables, default=-1) + 1))
        replaced = {str(page) for page in pages}
        blocks = [b for b in document.blocks if b.metadata.get("page") not in replaced]
        for page in pages:
            position = sum(1 for b in blocks if int(b.metadata.get("page", "0")) <= page)
            page_blocks = [b for b in scanned if b.metadata["page"] == str(page)]
            blocks[position:position] = page_blocks
        return document.model_copy(update={"blocks": blocks})


# A page is a scan when it has no text, or only a stamp's worth of text (a page or Bates
# number, a header) over images covering most of it.
STAMP_CHARS = 40
SCANNED_IMAGE_SHARE = 0.6
MIN_OCR_DPI = 100  # below this, OCR is not worth running: refuse the page instead


def _scanned_pages(path: Path) -> tuple[int, list[int]]:
    """Page count and the scanned pages (from 1); refuses an unreadable PDF."""
    import pymupdf  # noqa: PLC0415

    try:
        pdf = pymupdf.open(path)  # type: ignore[no-untyped-call]
    except (pymupdf.FileDataError, RuntimeError, ValueError) as exc:
        raise DocumentSourceError("not a readable PDF file") from exc
    with pdf:
        scanned = [number + 1 for number in range(pdf.page_count) if _is_scan(pdf[number])]
        return pdf.page_count, scanned


def _is_scan(page: Any) -> bool:
    text = "".join(page.get_text("text").split())
    if not text:
        return True
    if len(text) > STAMP_CHARS:
        return False
    page_area = page.rect.width * page.rect.height or 1.0
    covered = 0.0
    for image in page.get_image_info():
        x0, y0, x1, y1 = image["bbox"]
        width = max(0.0, min(x1, page.rect.x1) - max(x0, page.rect.x0))
        height = max(0.0, min(y1, page.rect.y1) - max(y0, page.rect.y0))
        covered += width * height
    return covered / page_area >= SCANNED_IMAGE_SHARE


def _render_dpi(rect: Any, dpi: int, max_pixels: int, page: int) -> int:
    """``dpi``, lowered so the rendered page stays under ``max_pixels``."""
    pixels = (rect.width * dpi / 72) * (rect.height * dpi / 72)
    if pixels <= max_pixels:
        return dpi
    fitted = int(72 * (max_pixels / (rect.width * rect.height)) ** 0.5)
    if fitted < MIN_OCR_DPI:
        raise ImageTooLargeError(
            f"page {page} is {rect.width / 72:.0f}x{rect.height / 72:.0f} inches, too large to OCR"
        )
    return fitted


def _docling_available() -> bool:
    try:
        import docling  # noqa: F401, PLC0415
    except ImportError:
        return False
    return True


# Reads the PDF's own text inside a box: (page number from 1, Docling bounding box).
TextAt = Callable[[int, Any], str]


def _load_with_docling(path: Path) -> Document:
    from docling.datamodel.base_models import InputFormat  # noqa: PLC0415
    from docling.datamodel.pipeline_options import PdfPipelineOptions  # noqa: PLC0415
    from docling.document_converter import DocumentConverter, PdfFormatOption  # noqa: PLC0415

    # OCR is off: a text PDF has a text layer, and OCR would only add a slow pass.
    pdf_option = PdfFormatOption(pipeline_options=PdfPipelineOptions(do_ocr=False))
    converter = DocumentConverter(format_options={InputFormat.PDF: pdf_option})
    doc = converter.convert(path).document
    if path.suffix.lower() != ".pdf":
        return _docling_blocks(doc, path.name)
    import pymupdf  # noqa: PLC0415

    with pymupdf.open(path) as pdf:  # type: ignore[no-untyped-call]
        return _docling_blocks(doc, path.name, text_at=_pdf_text_at(pdf, doc))


def _pdf_text_at(pdf: Any, doc: Any) -> TextAt:
    """Docling decides the structure; the text comes from the PDF's text layer.

    Docling's PDF parser splits Thai combining marks (tone marks, upper vowels) off
    their words and inserts spaces; PyMuPDF reads the same boxes intact.
    """

    def text_at(page_no: int, bbox: Any) -> str:
        box = bbox.to_top_left_origin(page_height=doc.pages[page_no].size.height)
        rect = (box.l, box.t, box.r, box.b)
        return " ".join(pdf[page_no - 1].get_text("text", clip=rect).split())

    return text_at


def _docling_blocks(doc: Any, source_name: str, text_at: TextAt | None = None) -> Document:
    """Blocks from a converted Docling document, in reading order."""
    blocks: list[Block] = []
    headings: list[str] = []
    tables = 0
    for item, _level in doc.iterate_items():
        label = str(getattr(item, "label", "text")).split(".")[-1].lower()
        if label == "table":
            blocks.extend(_table_blocks(item, headings, text_at, table=tables))
            tables += 1
            continue
        text = _item_text(item, text_at)
        if not text:
            continue
        kind = _DOCLING_KINDS.get(label, "paragraph")
        if kind in ("paragraph", "list_item") and CLAUSE_NUMBER.match(text):
            kind = "clause"
        if kind in ("title", "heading"):
            headings = [text]  # flat for now; nested heading levels can come later
        blocks.append(Block(kind=kind, text=text, path=list(headings), metadata=_page(item)))
    return Document(blocks=blocks, source_name=source_name)


def _item_text(item: Any, text_at: TextAt | None) -> str:
    provenance = getattr(item, "prov", None) or []
    if text_at is not None and provenance:
        return " ".join(
            part for prov in provenance if (part := text_at(prov.page_no, prov.bbox))
        ).strip()
    text = (getattr(item, "text", "") or "").strip()
    marker = (getattr(item, "marker", "") or "").strip()
    if text and marker and getattr(item, "enumerated", False):
        text = f"{marker} {text}"  # Docling moves "4.2" into `marker`; it is clause text
    return text


def _page(item: Any) -> dict[str, str]:
    provenance = getattr(item, "prov", None) or []
    return {"page": str(provenance[0].page_no)} if provenance else {}


def _table_blocks(
    item: Any, headings: list[str], text_at: TextAt | None = None, *, table: int = 0
) -> list[Block]:
    """One block per table cell, with the table's number and the cell's span if merged."""
    blocks = []
    page = _page(item)
    for row_index, row in enumerate(item.data.grid):
        for col_index, cell in enumerate(row):
            # A merged cell repeats in every grid position it spans; keep its first one.
            start = (
                getattr(cell, "start_row_offset_idx", row_index),
                getattr(cell, "start_col_offset_idx", col_index),
            )
            if start != (row_index, col_index):
                continue
            bbox = getattr(cell, "bbox", None)
            if text_at is not None and bbox is not None and page:
                text = text_at(int(page["page"]), bbox)
            else:
                text = (cell.text or "").strip()
            if not text:
                continue
            metadata = {**page, "table": str(table), "row": str(row_index), "col": str(col_index)}
            for key, span in (("row_span", "row_span"), ("col_span", "col_span")):
                if (value := getattr(cell, span, 1) or 1) > 1:
                    metadata[key] = str(value)
            blocks.append(
                Block(kind="table_cell", text=text, path=list(headings), metadata=metadata)
            )
    return blocks


def _load_with_pymupdf(path: Path) -> Document:
    import pymupdf  # noqa: PLC0415

    blocks: list[Block] = []
    with pymupdf.open(path) as pdf:  # type: ignore[no-untyped-call]
        for page_number, page in enumerate(pdf, start=1):
            # get_text("blocks") -> (x0, y0, x1, y1, text, block_no, block_type); type 0 = text
            for *_coords, raw_text, _block_no, block_type in page.get_text("blocks"):
                text = " ".join(str(raw_text).split())
                if block_type != 0 or not text:
                    continue
                kind: BlockKind = "clause" if CLAUSE_NUMBER.match(text) else "paragraph"
                blocks.append(Block(kind=kind, text=text, metadata={"page": str(page_number)}))
    return Document(blocks=blocks, source_name=path.name)
