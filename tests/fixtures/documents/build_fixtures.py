# mypy: disable-error-code="no-untyped-call"
"""Regenerate the synthetic document fixtures in this directory.

    uv run python tests/fixtures/documents/build_fixtures.py

Every text here is synthetic (agent/docs/data-rules.md). Thai is drawn with
Noto Sans Thai (``fonts/``, SIL Open Font License), embedded in the PDFs, because
PDF base fonts have no Thai glyphs. Tests read the committed files; rerun this
script after changing the content below and commit the results.
"""

from pathlib import Path

import pymupdf

HERE = Path(__file__).resolve().parent
THAI_FONT = HERE / "fonts" / "NotoSansThai-Regular.ttf"

LEFT = 72.0
TITLE_SIZE = 18
HEADING_SIZE = 14
BODY_SIZE = 11

# (kind, text): kinds drive font size; "table" rows are drawn as a ruled grid.
EN_POLICY: list[tuple[str, object]] = [
    ("title", "Sample Motor Insurance Policy"),
    ("heading", "Part A General Conditions"),
    ("body", "1.1 The insured must tell the insurer about any change of address."),
    ("body", "1.2 The insurer may cancel this policy by giving 15 days notice."),
    ("heading", "Schedule of Benefits"),
    (
        "table",
        [
            ["Cover", "Limit (THB)"],
            ["Third-party liability", "1,000,000"],
            ["Medical expenses", "50,000"],
        ],
    ),
    ("body", "This schedule forms part of the policy."),
]

TH_POLICY: list[tuple[str, object]] = [
    ("title", "กรมธรรม์ประกันภัยรถยนต์ตัวอย่าง"),
    ("heading", "หมวด ก เงื่อนไขทั่วไป"),
    ("body", "๑.๑ ผู้เอาประกันภัยต้องแจ้งการเปลี่ยนที่อยู่ให้ผู้รับประกันภัยทราบ"),
    ("body", "๑.๒ ผู้รับประกันภัยอาจบอกเลิกกรมธรรม์นี้โดยแจ้งล่วงหน้า ๑๕ วัน"),
    ("heading", "ตารางผลประโยชน์"),
    (
        "table",
        [
            ["ความคุ้มครอง", "วงเงิน (บาท)"],
            ["ความรับผิดต่อบุคคลภายนอก", "๑,๐๐๐,๐๐๐"],
            ["ค่ารักษาพยาบาล", "๕๐,๐๐๐"],
        ],
    ),
    ("body", "ตารางนี้เป็นส่วนหนึ่งของกรมธรรม์"),
]

_SIZES = {"title": TITLE_SIZE, "heading": HEADING_SIZE, "body": BODY_SIZE}
_CELL_WIDTHS = (220.0, 140.0)
_ROW_HEIGHT = 24.0


def _write_policy(path: Path, content: list[tuple[str, object]], thai: bool) -> None:
    pdf = pymupdf.open()
    page = pdf.new_page()
    # A TextWriter font is embedded as a CID font with a ToUnicode map, so Thai
    # extracts as the code points written here (insert_text with a font file does not).
    font = pymupdf.Font(fontfile=str(THAI_FONT)) if thai else pymupdf.Font("helv")
    writer = pymupdf.TextWriter(page.rect)
    y = 72.0
    for kind, value in content:
        if kind == "table":
            assert isinstance(value, list)
            y = _draw_table(page, writer, font, value, y)
            continue
        size = _SIZES[kind]
        y += size * 1.6
        writer.append((LEFT, y), str(value), font=font, fontsize=size)
        y += size * 0.8
    writer.write_text(page)
    pdf.subset_fonts()
    pdf.save(path, garbage=4, deflate=True)
    pdf.close()


def _draw_table(
    page: pymupdf.Page,
    writer: pymupdf.TextWriter,
    font: pymupdf.Font,
    rows: list[list[str]],
    top: float,
) -> float:
    y = top + 12
    for row in rows:
        x = LEFT
        for width, text in zip(_CELL_WIDTHS, row, strict=True):
            page.draw_rect(pymupdf.Rect(x, y, x + width, y + _ROW_HEIGHT), color=(0, 0, 0))
            writer.append((x + 6, y + 16), text, font=font, fontsize=BODY_SIZE)
            x += width
        y += _ROW_HEIGHT
    return y + 12


def _write_scanned(source: Path, path: Path) -> None:
    """An image-only PDF: the English policy rendered to pixels, no text layer."""
    with pymupdf.open(source) as text_pdf:
        pixmap = text_pdf[0].get_pixmap(dpi=100)
        rect = text_pdf[0].rect
    pdf = pymupdf.open()
    page = pdf.new_page(width=rect.width, height=rect.height)
    page.insert_image(page.rect, pixmap=pixmap)
    pdf.save(path, garbage=4, deflate=True)
    pdf.close()


def main() -> None:
    _write_policy(HERE / "policy_en.pdf", EN_POLICY, thai=False)
    _write_policy(HERE / "policy_th.pdf", TH_POLICY, thai=True)
    _write_scanned(HERE / "policy_en.pdf", HERE / "scanned_en.pdf")


if __name__ == "__main__":
    main()
