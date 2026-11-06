from pathlib import Path

import pymupdf
import pytest

from parlance.sources.document import DocumentSource, DocumentSourceError
from parlance.sources.plain_text import PlainTextSource


def test_plain_text_paragraphs() -> None:
    doc = PlainTextSource("First para.\nstill first.\n\n  \nSecond para.").load()
    assert [b.text for b in doc.blocks] == ["First para.\nstill first.", "Second para."]


def test_pdf_fallback_extracts_blocks_and_clauses(tmp_path: Path) -> None:
    path = tmp_path / "policy.pdf"
    pdf = pymupdf.open()  # type: ignore[no-untyped-call]
    page = pdf.new_page()
    page.insert_text((72, 72), "General Conditions")
    page.insert_text((72, 144), "4.2 The insurer may cancel this policy.")
    pdf.save(path)  # type: ignore[no-untyped-call]
    pdf.close()  # type: ignore[no-untyped-call]

    doc = DocumentSource(path, prefer_docling=False).load()
    assert [(b.kind, b.text) for b in doc.blocks] == [
        ("paragraph", "General Conditions"),
        ("clause", "4.2 The insurer may cancel this policy."),
    ]
    assert doc.blocks[0].metadata == {"page": "1"}


def test_unsupported_file_type(tmp_path: Path) -> None:
    path = tmp_path / "x.txt"
    path.write_text("x", encoding="utf-8")
    with pytest.raises(DocumentSourceError, match="Unsupported"):
        DocumentSource(path).load()
