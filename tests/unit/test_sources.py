from dataclasses import dataclass, field
from pathlib import Path

import pymupdf
import pytest

from parlance.sources import document as document_module
from parlance.sources.document import (
    DocumentSource,
    DocumentSourceError,
    NoTextLayerError,
    _docling_blocks,
)
from parlance.sources.plain_text import PlainTextSource

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "documents"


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


# --- PyMuPDF fallback on the committed fixtures (build_fixtures.py) -------------------


def test_pymupdf_reads_english_fixture_in_reading_order() -> None:
    doc = DocumentSource(FIXTURES / "policy_en.pdf", prefer_docling=False).load()

    assert doc.source_name == "policy_en.pdf"
    assert [(b.kind, b.text) for b in doc.blocks] == [
        ("paragraph", "Sample Motor Insurance Policy"),
        ("paragraph", "Part A General Conditions"),
        ("clause", "1.1 The insured must tell the insurer about any change of address."),
        ("clause", "1.2 The insurer may cancel this policy by giving 15 days notice."),
        ("paragraph", "Schedule of Benefits"),
        # No table structure without Docling: each ruled row is one text block.
        ("paragraph", "Cover Limit (THB)"),
        ("paragraph", "Third-party liability 1,000,000"),
        ("paragraph", "Medical expenses 50,000"),
        ("paragraph", "This schedule forms part of the policy."),
    ]
    assert all(b.metadata == {"page": "1"} and b.path == [] for b in doc.blocks)


def test_pymupdf_reads_thai_fixture_text_exactly() -> None:
    doc = DocumentSource(FIXTURES / "policy_th.pdf", prefer_docling=False).load()

    assert [(b.kind, b.text) for b in doc.blocks] == [
        ("paragraph", "กรมธรรม์ประกันภัยรถยนต์ตัวอย่าง"),
        ("paragraph", "หมวด ก เงื่อนไขทั่วไป"),
        # Thai digits are decimal digits, so the clause pattern matches them too.
        ("clause", "๑.๑ ผู้เอาประกันภัยต้องแจ้งการเปลี่ยนที่อยู่ให้ผู้รับประกันภัยทราบ"),
        ("clause", "๑.๒ ผู้รับประกันภัยอาจบอกเลิกกรมธรรม์นี้โดยแจ้งล่วงหน้า ๑๕ วัน"),
        ("paragraph", "ตารางผลประโยชน์"),
        ("paragraph", "ความคุ้มครอง วงเงิน (บาท)"),
        ("paragraph", "ความรับผิดต่อบุคคลภายนอก ๑,๐๐๐,๐๐๐"),
        ("paragraph", "ค่ารักษาพยาบาล ๕๐,๐๐๐"),
        ("paragraph", "ตารางนี้เป็นส่วนหนึ่งของกรมธรรม์"),
    ]


@pytest.mark.parametrize("prefer_docling", [True, False])
def test_a_scanned_pdf_is_refused_with_a_clear_error(prefer_docling: bool) -> None:
    with pytest.raises(NoTextLayerError, match="no text layer"):
        DocumentSource(FIXTURES / "scanned_en.pdf", prefer_docling=prefer_docling).load()


def test_a_file_that_is_not_a_pdf_is_a_clear_error(tmp_path: Path) -> None:
    path = tmp_path / "policy.pdf"
    path.write_bytes(b"%PDF-1.7 truncated nonsense")
    with pytest.raises(DocumentSourceError, match="not a readable PDF"):
        DocumentSource(path).load()


def test_pdf_falls_back_to_pymupdf_without_docling(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(document_module, "_docling_available", lambda: False)
    doc = DocumentSource(FIXTURES / "policy_en.pdf").load()
    assert doc.blocks[0].text == "Sample Motor Insurance Policy"


# --- Docling items -> blocks, with stand-ins for Docling's objects --------------------


@dataclass
class FakeProv:
    page_no: int
    bbox: str  # stands in for Docling's BoundingBox; the fake text_at looks it up


@dataclass
class FakeItem:
    label: str
    text: str = ""
    marker: str = ""
    enumerated: bool = False
    data: "FakeTable | None" = None
    prov: list[FakeProv] = field(default_factory=list)


@dataclass
class FakeCell:
    text: str
    start_row_offset_idx: int
    start_col_offset_idx: int
    bbox: str | None = None
    row_span: int = 1
    col_span: int = 1


@dataclass
class FakeTable:
    grid: list[list[FakeCell]] = field(default_factory=list)


@dataclass
class FakeDoclingDocument:
    items: list[FakeItem]

    def iterate_items(self) -> list[tuple[FakeItem, int]]:
        return [(item, 1) for item in self.items]


def test_docling_blocks_keep_headings_markers_and_kinds() -> None:
    doc = FakeDoclingDocument(
        [
            FakeItem("DocItemLabel.TITLE", "Sample Policy"),
            FakeItem("section_header", "Part A General Conditions"),
            FakeItem("list_item", "The insured must tell us.", marker="1.1", enumerated=True),
            FakeItem("list_item", "a bulleted note", marker="-", enumerated=False),
            FakeItem("text", "   "),  # empty items are dropped
            FakeItem("text", "2. Numbered paragraph."),
            FakeItem("caption", "Figure 1"),
            FakeItem("page_footer", "Page 1"),
        ]
    )

    blocks = _docling_blocks(doc, "policy.pdf").blocks

    assert [(b.kind, b.text, b.path) for b in blocks] == [
        ("title", "Sample Policy", ["Sample Policy"]),
        ("heading", "Part A General Conditions", ["Part A General Conditions"]),
        ("clause", "1.1 The insured must tell us.", ["Part A General Conditions"]),
        ("list_item", "a bulleted note", ["Part A General Conditions"]),
        ("clause", "2. Numbered paragraph.", ["Part A General Conditions"]),
        ("caption", "Figure 1", ["Part A General Conditions"]),
        ("paragraph", "Page 1", ["Part A General Conditions"]),
    ]


def test_docling_table_cells_are_blocks_and_merged_cells_appear_once() -> None:
    merged = FakeCell("Cover", 0, 0, col_span=2)  # spans both columns of row 0
    table = FakeTable(
        grid=[
            [merged, merged],
            [FakeCell("Medical expenses", 1, 0), FakeCell("50,000", 1, 1)],
            [FakeCell("", 2, 0), FakeCell("note", 2, 1)],
        ]
    )
    doc = FakeDoclingDocument(
        [
            FakeItem("section_header", "Schedule"),
            FakeItem("table", data=table),
            FakeItem("table", data=FakeTable(grid=[[FakeCell("Second table", 0, 0)]])),
        ]
    )

    cells = [b for b in _docling_blocks(doc, "x.pdf").blocks if b.kind == "table_cell"]

    assert [(b.text, b.metadata) for b in cells] == [
        ("Cover", {"table": "0", "row": "0", "col": "0", "col_span": "2"}),
        ("Medical expenses", {"table": "0", "row": "1", "col": "0"}),
        ("50,000", {"table": "0", "row": "1", "col": "1"}),
        ("note", {"table": "0", "row": "2", "col": "1"}),
        ("Second table", {"table": "1", "row": "0", "col": "0"}),
    ]
    assert all(b.path == ["Schedule"] for b in cells)


def test_pdf_text_comes_from_the_text_layer_inside_each_box() -> None:
    layer = {
        (1, "title-box"): "กรมธรรม์ประกันภัย",
        (1, "clause-box"): "๑.๑ ผู้เอาประกันภัยต้องแจ้ง",
        (2, "clause-box-2"): "ที่อยู่",
        (1, "mark-box"): "",  # Docling's stray tone-mark item: nothing in the layer
        (1, "cell-box"): "วงเงิน",
    }
    table = FakeTable(grid=[[FakeCell("ว งเงิ น", 0, 0, bbox="cell-box")]])
    doc = FakeDoclingDocument(
        [
            FakeItem("section_header", "กรมธรรม์ ประกั นภั ย", prov=[FakeProv(1, "title-box")]),
            FakeItem("text", "่", prov=[FakeProv(1, "mark-box")]),
            FakeItem(
                "list_item",
                "ผู เอาประกั นภั ย",
                marker="๑.๑",
                enumerated=True,
                prov=[FakeProv(1, "clause-box"), FakeProv(2, "clause-box-2")],
            ),
            FakeItem("table", data=table, prov=[FakeProv(1, "table-box")]),
        ]
    )

    blocks = _docling_blocks(doc, "x.pdf", text_at=lambda page, box: layer[(page, box)]).blocks

    assert [(b.kind, b.text, b.metadata) for b in blocks] == [
        ("heading", "กรมธรรม์ประกันภัย", {"page": "1"}),
        ("clause", "๑.๑ ผู้เอาประกันภัยต้องแจ้ง ที่อยู่", {"page": "1"}),
        ("table_cell", "วงเงิน", {"page": "1", "table": "0", "row": "0", "col": "0"}),
    ]
