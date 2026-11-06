"""PDF/DOCX input.

Docling (``uv sync --extra docs``) is preferred because it recovers headings,
list items and table cells. Without it, PDFs fall back to PyMuPDF text blocks
with a numbering heuristic for clauses; DOCX requires Docling.
"""

import re
from pathlib import Path
from typing import Any

from parlance.sources.base import Block, BlockKind, Document

# "4.", "4.2", "4.2.1" at the start of a line marks a policy clause.
_CLAUSE_NUMBER = re.compile(r"^\s*\d+(?:\.\d+)*\.?\s+\S")

# Docling item labels -> our block kinds. Anything unlisted becomes a paragraph.
_DOCLING_KINDS: dict[str, BlockKind] = {
    "title": "title",
    "section_header": "heading",
    "list_item": "list_item",
    "caption": "caption",
}


class DocumentSourceError(RuntimeError):
    """The file cannot be parsed with the installed backends."""


class DocumentSource:
    """Loads a PDF or DOCX file, preserving headings, clauses and tables."""

    def __init__(self, path: Path, prefer_docling: bool = True) -> None:
        self._path = path
        self._prefer_docling = prefer_docling

    def load(self) -> Document:
        suffix = self._path.suffix.lower()
        if suffix not in {".pdf", ".docx"}:
            raise DocumentSourceError(f"Unsupported file type: {suffix}")
        if self._prefer_docling and _docling_available():
            return _load_with_docling(self._path)
        if suffix == ".pdf":
            return _load_with_pymupdf(self._path)
        raise DocumentSourceError("DOCX needs Docling: run `uv sync --extra docs`")


def _docling_available() -> bool:
    try:
        import docling  # noqa: F401, PLC0415
    except ImportError:
        return False
    return True


def _load_with_docling(path: Path) -> Document:
    from docling.document_converter import DocumentConverter  # noqa: PLC0415

    doc = DocumentConverter().convert(path).document
    blocks: list[Block] = []
    headings: list[str] = []
    for item, _level in doc.iterate_items():
        label = str(getattr(item, "label", "text")).split(".")[-1].lower()
        if label == "table":
            blocks.extend(_table_blocks(item, headings))
            continue
        text = (getattr(item, "text", "") or "").strip()
        if not text:
            continue
        kind = _DOCLING_KINDS.get(label, "paragraph")
        if kind == "paragraph" and _CLAUSE_NUMBER.match(text):
            kind = "clause"
        if kind in ("title", "heading"):
            headings = [text]  # flat for now; nested heading levels can come later
        blocks.append(Block(kind=kind, text=text, path=list(headings)))
    return Document(blocks=blocks, source_name=path.name)


def _table_blocks(item: Any, headings: list[str]) -> list[Block]:
    blocks = []
    for row_index, row in enumerate(item.data.grid):
        for col_index, cell in enumerate(row):
            text = (cell.text or "").strip()
            if text:
                blocks.append(
                    Block(
                        kind="table_cell",
                        text=text,
                        path=list(headings),
                        metadata={"row": str(row_index), "col": str(col_index)},
                    )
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
                kind: BlockKind = "clause" if _CLAUSE_NUMBER.match(text) else "paragraph"
                blocks.append(Block(kind=kind, text=text, metadata={"page": str(page_number)}))
    return Document(blocks=blocks, source_name=path.name)
