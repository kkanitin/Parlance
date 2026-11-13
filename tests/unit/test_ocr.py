"""OCR layout and wiring, offline, on boxes measured from real RapidOCR output
(tests/ocr_samples.py)."""

from pathlib import Path
from types import SimpleNamespace

import pymupdf
import pytest

from parlance.profiles import get_profile
from parlance.sources.base import Block, Document
from parlance.sources.document import DocumentSource, NoTextLayerError, _render_dpi
from parlance.sources.ocr import (
    OCR_KEY,
    ImageTooLargeError,
    OcrEngineError,
    OcrLine,
    OcrUnavailableError,
    RapidOcrEngine,
    image_size,
    layout_blocks,
    read_image,
)
from tests.fakes import FakeOcrEngine
from tests.ocr_samples import ENDORSEMENT, ENDORSEMENT_WORDS, ENGLISH_PAGE, THAI_PAGE, line

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "documents"
EN, TH = get_profile("en"), get_profile("th")


def _summary(blocks: list) -> list[tuple[str, str, str]]:  # type: ignore[type-arg]
    return [
        (b.kind, b.text, f"{b.metadata['row']},{b.metadata['col']}" if "row" in b.metadata else "")
        for b in blocks
    ]


def test_english_page_layout() -> None:
    blocks = layout_blocks(ENGLISH_PAGE, EN, page=3)

    assert _summary(blocks) == [
        ("heading", "Sample Motor Insurance Policy", ""),
        ("paragraph", "Part A General Conditions", ""),
        ("clause", "1.1 The insured must tell the insurer about any change of address.", ""),
        ("clause", "1.2 The insurer may cancel this policy by giving 15 days notice.", ""),
        ("paragraph", "Schedule of Benefits", ""),
        ("table_cell", "Cover", "0,0"),
        ("table_cell", "Limit (THB)", "0,1"),
        ("table_cell", "Third-party liability", "1,0"),
        ("table_cell", "1,000,000", "1,1"),
        ("table_cell", "Medical expenses", "2,0"),
        ("table_cell", "50,000", "2,1"),
        ("paragraph", "This schedule forms part of the policy.", ""),
    ]
    assert all(b.metadata["page"] == "3" and b.metadata[OCR_KEY] == "true" for b in blocks)
    assert {b.metadata["table"] for b in blocks if "table" in b.metadata} == {"0"}


def test_thai_page_layout_joins_a_wrapped_cell_and_fixes_thai_zeros() -> None:
    blocks = layout_blocks(THAI_PAGE, TH, page=1, first_table=4)

    cells = [(b.text, b.metadata["row"], b.metadata["col"]) for b in blocks if "row" in b.metadata]
    assert cells == [
        ("ความคุ้มครอง", "0", "0"),
        ("วงเงิน (บาท)", "0", "1"),
        ("ความรับผิดต่อบุคคลภายนอก", "1", "0"),
        ("๑,๐๐๐,๐๐๐", "1", "1"),
        ("ค่ารักษาพยาบาล", "2", "0"),
        ("๕๐,๐๐๐", "2", "1"),
    ]
    assert {b.metadata["table"] for b in blocks if "table" in b.metadata} == {"4"}
    assert [b.kind for b in blocks if "row" not in b.metadata] == [
        "heading",
        "paragraph",
        "clause",
        "clause",
        "paragraph",
        "paragraph",
    ]
    assert blocks[-1].text == "ตารางนี้เป็นส่วนหนึ่งของกรมธรรม์"


def test_word_boxes_on_one_row_are_one_line_not_a_table() -> None:
    blocks = layout_blocks(ENDORSEMENT_WORDS, EN, page=2)
    assert [b.text for b in blocks] == [ENDORSEMENT]
    assert "table" not in blocks[0].metadata


def test_a_wrapped_paragraph_is_joined_but_a_new_clause_is_not() -> None:
    lines = [
        line("2.1 The insurer pays the reasonable cost of repairing the", 100, 150, 50, 1000),
        line("insured vehicle after an accident.", 160, 210, 50, 600),
        line("2.2 The insured pays the excess.", 220, 270, 50, 1000),
        line("ผู้เอาประกันภัยต้องแจ้งการเปลี่ยนที่อยู่ให้ผู้รับ", 300, 350, 50, 1000),
        line("ประกันภัยทราบ", 360, 410, 50, 300),
    ]

    blocks = layout_blocks(lines, TH, page=1)

    assert [(b.kind, b.text) for b in blocks] == [
        (
            "clause",
            "2.1 The insurer pays the reasonable cost of repairing the insured vehicle "
            "after an accident.",
        ),
        ("clause", "2.2 The insured pays the excess."),
        # Thai has no spaces between words: a wrapped line continues the word.
        ("paragraph", "ผู้เอาประกันภัยต้องแจ้งการเปลี่ยนที่อยู่ให้ผู้รับประกันภัยทราบ"),
    ]


def test_a_short_line_or_a_wide_gap_ends_the_paragraph() -> None:
    lines = [
        line("Short first line.", 100, 150, 50, 400),
        line("Next paragraph that runs to the margin of the page.", 160, 210, 50, 1000),
        line("Far below it.", 260, 310, 50, 400),
    ]
    assert [b.text for b in layout_blocks(lines, EN, page=1)] == [
        "Short first line.",
        "Next paragraph that runs to the margin of the page.",
        "Far below it.",
    ]


def test_empty_ocr_gives_no_blocks() -> None:
    assert layout_blocks([line("   ", 0, 10, 0, 10)], EN, page=1) == []


def test_thai_profile_repairs_latin_zeros_only_in_thai_numbers() -> None:
    assert TH.fix_ocr_text("วงเงิน ๑,000,000 บาท") == "วงเงิน ๑,๐๐๐,๐๐๐ บาท"
    assert TH.fix_ocr_text("วงเงิน 50,000 บาท ปี 2020") == "วงเงิน 50,000 บาท ปี 2020"
    assert EN.fix_ocr_text("๑,000") == "๑,000"


# --- images -----------------------------------------------------------------------------


def test_image_size_comes_from_the_header() -> None:
    assert image_size((FIXTURES / "ocr_th.png").read_bytes()) == (1412, 1001)
    assert image_size((FIXTURES / "ocr_en.jpg").read_bytes()) == (1412, 1001)
    with pytest.raises(Exception, match="not a readable PNG or JPEG"):
        image_size(b"\x89PNG\r\n\x1a\n")


def test_read_image_checks_pixels_then_needs_an_engine() -> None:
    data = (FIXTURES / "ocr_th.png").read_bytes()
    with pytest.raises(ImageTooLargeError, match="1412x1001"):
        read_image(data, FakeOcrEngine([]), TH, max_pixels=1_000_000)
    with pytest.raises(OcrUnavailableError, match="uv sync --extra ocr"):
        read_image(data, None, TH, max_pixels=10**8)

    engine = FakeOcrEngine(THAI_PAGE)
    document = read_image(data, engine, TH, max_pixels=10**8, name="scan.png")

    assert engine.calls == [(len(data), "thai")]
    assert document.source_name == "scan.png"
    assert document.blocks[0].kind == "heading"
    assert document.blocks[1].path == ["กรมธรรม์ประกันภัยรถยนต์ตัวอย่าง"]


# --- scanned and partly scanned PDFs ----------------------------------------------------


def test_a_scanned_pdf_without_ocr_says_how_to_install_it() -> None:
    source = DocumentSource(FIXTURES / "scanned_en.pdf", prefer_docling=False, language=EN)
    with pytest.raises(NoTextLayerError, match=r"no text layer.*uv sync --extra ocr"):
        source.load()


def test_a_scanned_pdf_is_read_page_by_page_with_ocr() -> None:
    engine = FakeOcrEngine(ENGLISH_PAGE)
    source = DocumentSource(
        FIXTURES / "scanned_en.pdf", prefer_docling=False, ocr=engine, language=EN, ocr_dpi=150
    )

    document = source.load()

    assert [script for _, script in engine.calls] == ["latin"]
    assert [b.text for b in document.blocks] == [line.text for line in _reading_order()]
    assert document.unread_pages == []
    assert all(b.metadata[OCR_KEY] == "true" for b in document.blocks)


def _reading_order() -> list[OcrLine]:
    by_text = {line.text: line for line in ENGLISH_PAGE}
    order = [
        "Sample Motor Insurance Policy",
        "Part A General Conditions",
        "1.1 The insured must tell the insurer about any change of address.",
        "1.2 The insurer may cancel this policy by giving 15 days notice.",
        "Schedule of Benefits",
        "Cover",
        "Limit (THB)",
        "Third-party liability",
        "1,000,000",
        "Medical expenses",
        "50,000",
        "This schedule forms part of the policy.",
    ]
    return [by_text[text] for text in order]


def test_a_scanned_page_in_a_text_pdf_is_listed_without_ocr() -> None:
    document = DocumentSource(FIXTURES / "mixed_en.pdf", prefer_docling=False).load()

    assert document.unread_pages == [2]
    assert {b.metadata["page"] for b in document.blocks} == {"1"}


def test_a_scanned_page_in_a_text_pdf_is_read_in_page_order_with_ocr() -> None:
    engine = FakeOcrEngine(ENDORSEMENT_WORDS)
    document = DocumentSource(
        FIXTURES / "mixed_en.pdf", prefer_docling=False, ocr=engine, language=EN
    ).load()

    assert len(engine.calls) == 1  # only the page without text
    assert document.unread_pages == []
    assert document.blocks[-1].text == ENDORSEMENT
    assert document.blocks[-1].metadata == {"page": "2", OCR_KEY: "true"}
    assert all(OCR_KEY not in b.metadata for b in document.blocks[:-1])


def test_ocr_tables_are_numbered_after_the_documents_own_tables() -> None:
    source = DocumentSource(FIXTURES / "mixed_en.pdf", ocr=FakeOcrEngine(ENGLISH_PAGE), language=EN)
    cell = {"page": "1", "table": "0", "row": "0", "col": "0"}
    existing = Document(blocks=[Block(kind="table_cell", text="Cover", metadata=cell)])

    merged = source._insert_ocr_pages(existing, [2])

    ocr_tables = {b.metadata["table"] for b in merged.blocks if "table" in b.metadata}
    assert ocr_tables == {"0", "1"}  # the scanned page's table follows table 0
    assert merged.blocks[0].text == "Cover"


# --- page size, stamped scans, engine failures ------------------------------------------


def test_a_large_page_is_rendered_at_a_lower_dpi_or_refused() -> None:
    a4 = SimpleNamespace(width=595, height=842)  # points, as pymupdf's Rect
    assert _render_dpi(a4, 300, 50_000_000, page=1) == 300
    poster = SimpleNamespace(width=72 * 40, height=72 * 40)  # 40 x 40 inches
    assert _render_dpi(poster, 300, 50_000_000, page=1) == 176
    with pytest.raises(ImageTooLargeError, match="page 3 is 200x200 inches"):
        _render_dpi(SimpleNamespace(width=72 * 200, height=72 * 200), 300, 50_000_000, page=3)


def _stamped_scan(tmp_path: Path) -> Path:
    """The scanned English page with a stamped page number in the text layer."""
    path = tmp_path / "stamped.pdf"
    with pymupdf.open(FIXTURES / "scanned_en.pdf") as pdf:  # type: ignore[no-untyped-call]
        pdf[0].insert_text((500, 820), "Page 1")
        pdf.save(path)
    return path


def test_a_scan_with_a_stamped_page_number_is_still_a_scan(tmp_path: Path) -> None:
    path = _stamped_scan(tmp_path)

    with pytest.raises(NoTextLayerError):
        DocumentSource(path, prefer_docling=False, language=EN).load()
    document = DocumentSource(
        path, prefer_docling=False, ocr=FakeOcrEngine(ENGLISH_PAGE), language=EN
    ).load()

    assert "Page 1" not in [b.text for b in document.blocks]  # OCR reads the stamp itself
    assert len(document.blocks) == 12


def test_a_text_page_is_not_a_scan(tmp_path: Path) -> None:
    from parlance.sources.document import _scanned_pages  # noqa: PLC0415

    assert _scanned_pages(FIXTURES / "policy_en.pdf") == (1, [])
    assert _scanned_pages(FIXTURES / "mixed_en.pdf") == (2, [2])
    assert _scanned_pages(_stamped_scan(tmp_path)) == (1, [1])


def test_rapidocr_failures_become_ocr_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    engine = RapidOcrEngine()

    def no_models(script: str) -> object:
        raise TimeoutError("https://example.invalid/model.onnx timed out")

    monkeypatch.setattr(engine, "_build", no_models)
    with pytest.raises(OcrEngineError, match=r"could not start \(TimeoutError\)"):
        engine.read(b"png", "thai")
    with pytest.raises(OcrUnavailableError, match="no OCR model for the 'cyrillic' script"):
        engine.read(b"png", "cyrillic")

    def broken(image: bytes) -> object:
        raise RuntimeError("onnxruntime exploded")

    monkeypatch.setattr(engine, "_build", lambda script: broken)
    with pytest.raises(OcrEngineError, match=r"failed \(RuntimeError\)"):
        engine.read(b"png", "latin")
