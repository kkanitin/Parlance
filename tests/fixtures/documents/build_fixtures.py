# mypy: disable-error-code="no-untyped-call"
"""Regenerate the synthetic document fixtures in this directory.

    uv run python tests/fixtures/documents/build_fixtures.py

Every text here is synthetic (agent/docs/data-rules.md). In the PDFs, Thai is drawn with
Noto Sans Thai (``fonts/``, SIL Open Font License), embedded in the PDFs, because
PDF base fonts have no Thai glyphs. Tests read the committed files; rerun this
script after changing the content below and commit the results.
"""

import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import docx
import pymupdf
from docx.document import Document as WordDocument

HERE = Path(__file__).resolve().parent
THAI_FONT = HERE / "fonts" / "NotoSansThai-Regular.ttf"
FIXED_DATE = datetime(2026, 1, 1)  # noqa: DTZ001 - a document-metadata date, not a moment in time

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
    _save_pdf(pdf, path)
    pdf.close()


def _save_pdf(pdf: pymupdf.Document, path: Path) -> None:
    """Save without dates or a fresh file id, so a rebuild gives the same bytes."""
    pdf.set_metadata({})
    pdf.save(path, garbage=4, deflate=True, no_new_id=True)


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
    _save_pdf(pdf, path)
    pdf.close()


# --- Page images for OCR: shaped text (HarfBuzz via insert_htmlbox), like a real scan ---

OCR_DPI = 200
_OCR_CSS = (
    "@font-face {font-family: thai; src: url(NotoSansThai-Regular.ttf);}"
    "body {font-family: thai, sans-serif; font-size: 12pt;}"
    "h1 {font-size: 18pt;} h2 {font-size: 14pt;}"
    "td {border: 1px solid black; padding: 4px 8px;} table {border-collapse: collapse;}"
)
ENDORSEMENT_EN = "Endorsement 1 The excess for a young driver is THB 5,000."


def _policy_html(policy: list[tuple[str, object]]) -> str:
    tags = {"title": "h1", "heading": "h2", "body": "p"}
    parts = []
    for kind, value in policy:
        if kind == "table":
            assert isinstance(value, list)
            rows = "".join(
                "<tr>" + "".join(f"<td>{cell}</td>" for cell in row) + "</tr>" for row in value
            )
            parts.append(f"<table>{rows}</table>")
        else:
            parts.append(f"<{tags[kind]}>{value}</{tags[kind]}>")
    return "".join(parts)


def _render_html(html: str, height: float = 320.0) -> pymupdf.Pixmap:
    """The HTML set on a page and rendered in grey at OCR_DPI, cropped to ``height`` pt."""
    pdf = pymupdf.open()
    page = pdf.new_page()
    archive = pymupdf.Archive(str(HERE / "fonts"))
    page.insert_htmlbox(
        pymupdf.Rect(LEFT, 60, 540, 60 + height), html, css=_OCR_CSS, archive=archive
    )
    clip = pymupdf.Rect(LEFT - 20, 40, 560, 80 + height)
    pixmap = page.get_pixmap(dpi=OCR_DPI, clip=clip, colorspace=pymupdf.csGRAY)
    pdf.close()
    return pixmap


def _image_pdf(pixmaps: list[pymupdf.Pixmap], path: Path, text_page: Path | None = None) -> None:
    """A PDF whose pages are images (after a text page from ``text_page``, if given)."""
    pdf = pymupdf.open()
    if text_page is not None:
        with pymupdf.open(text_page) as source:
            pdf.insert_pdf(source)
    for pixmap in pixmaps:
        width, height = pixmap.width * 72 / OCR_DPI, pixmap.height * 72 / OCR_DPI
        page = pdf.new_page(width=width, height=height)
        page.insert_image(page.rect, pixmap=pixmap)
    _save_pdf(pdf, path)
    pdf.close()


def _write_ocr_fixtures() -> None:
    thai = _render_html(_policy_html(TH_POLICY))
    (HERE / "ocr_th.png").write_bytes(thai.tobytes("png"))
    english = _render_html(_policy_html(EN_POLICY))
    (HERE / "ocr_en.jpg").write_bytes(english.tobytes("jpeg", jpg_quality=85))
    _image_pdf([thai], HERE / "scanned_th.pdf")
    endorsement = _render_html(f"<h2>{ENDORSEMENT_EN}</h2>", height=40)
    _image_pdf([endorsement], HERE / "mixed_en.pdf", text_page=HERE / "policy_en.pdf")


@dataclass(frozen=True)
class WordPolicy:
    """The text of a DOCX fixture; the layout is the same in both languages."""

    header: str
    footer: str
    title: str
    part_a: str
    numbered: tuple[str, str]  # auto-numbered by the "List Number" style
    clause_number: str  # typed into the text, not Word numbering
    clause_term: str  # bold run inside the clause
    clause_rest: str
    exclusions: str
    exclusion: str
    schedule: str
    table: tuple[tuple[str, str], ...]
    table_note: str  # one cell merged across both columns
    closing: str


EN_WORD = WordPolicy(
    header="Sample Insurer Co., Ltd.",
    footer="Policy wording, version 1",
    title="Sample Motor Insurance Policy",
    part_a="Part A General Conditions",
    numbered=(
        "The insured must tell the insurer about any change of address.",
        "The insurer may cancel this policy by giving 15 days notice.",
    ),
    clause_number="2.1",
    clause_term="Excess",
    clause_rest=" means the amount the insured pays first.",
    exclusions="Exclusions",
    exclusion="The insurer does not pay for wear and tear.",
    schedule="Schedule of Benefits",
    table=(
        ("Cover", "Limit (THB)"),
        ("Third-party liability", "1,000,000"),
        ("Medical expenses", "50,000"),
    ),
    table_note="Limits apply per accident.",
    closing="This schedule forms part of the policy.",
)

TH_WORD = WordPolicy(
    header="บริษัท ประกันภัยตัวอย่าง จำกัด",
    footer="เงื่อนไขกรมธรรม์ ฉบับที่ ๑",
    title="กรมธรรม์ประกันภัยรถยนต์ตัวอย่าง",
    part_a="หมวด ก เงื่อนไขทั่วไป",
    numbered=(
        "ผู้เอาประกันภัยต้องแจ้งการเปลี่ยนที่อยู่ให้ผู้รับประกันภัยทราบ",
        "ผู้รับประกันภัยอาจบอกเลิกกรมธรรม์นี้โดยแจ้งล่วงหน้า ๑๕ วัน",
    ),
    clause_number="๒.๑",
    clause_term="ความเสียหายส่วนแรก",
    clause_rest=" หมายถึง จำนวนเงินที่ผู้เอาประกันภัยต้องรับผิดชอบเอง",
    exclusions="ข้อยกเว้น",
    exclusion="ผู้รับประกันภัยไม่ชดใช้ความเสื่อมสภาพตามการใช้งาน",
    schedule="ตารางผลประโยชน์",
    table=(
        ("ความคุ้มครอง", "วงเงิน (บาท)"),
        ("ความรับผิดต่อบุคคลภายนอก", "๑,๐๐๐,๐๐๐"),
        ("ค่ารักษาพยาบาล", "๕๐,๐๐๐"),
    ),
    table_note="วงเงินคิดต่ออุบัติเหตุแต่ละครั้ง",
    closing="ตารางนี้เป็นส่วนหนึ่งของกรมธรรม์",
)


def _write_word(path: Path, policy: WordPolicy) -> None:
    document: WordDocument = docx.Document()
    section = document.sections[0]
    section.header.paragraphs[0].text = policy.header
    section.footer.paragraphs[0].text = policy.footer
    document.add_paragraph(policy.title, style="Title")
    document.add_paragraph(policy.part_a, style="Heading 1")
    for text in policy.numbered:
        document.add_paragraph(text, style="List Number")
    clause = document.add_paragraph(f"{policy.clause_number} ")
    clause.add_run(policy.clause_term).bold = True
    clause.add_run(policy.clause_rest)
    document.add_paragraph(policy.exclusions, style="Heading 2")
    document.add_paragraph(policy.exclusion)
    document.add_paragraph("")  # an empty paragraph is kept in place, never a block
    document.add_paragraph(policy.schedule, style="Heading 1")
    table = document.add_table(rows=len(policy.table) + 1, cols=2)
    table.style = "Table Grid"
    for row, (cover, limit) in zip(table.rows, policy.table, strict=False):
        row.cells[0].text = cover
        row.cells[1].text = limit
    note = table.rows[-1].cells[0].merge(table.rows[-1].cells[1])
    note.text = policy.table_note
    document.add_paragraph(policy.closing)
    properties = document.core_properties  # fixed dates: a rebuild changes nothing
    properties.created = properties.modified = FIXED_DATE
    properties.last_modified_by = properties.author = "Parlance fixtures"
    document.save(str(path))
    _fix_zip_dates(path)


def _fix_zip_dates(path: Path) -> None:
    """Rewrite the DOCX package with fixed entry dates (python-docx stamps the clock)."""
    with zipfile.ZipFile(path) as source:
        entries = [(info, source.read(info)) for info in source.infolist()]
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as target:
        for info, data in entries:
            fixed = zipfile.ZipInfo(info.filename, date_time=FIXED_DATE.timetuple()[:6])
            fixed.compress_type = zipfile.ZIP_DEFLATED
            target.writestr(fixed, data)


def main() -> None:
    _write_policy(HERE / "policy_en.pdf", EN_POLICY, thai=False)
    _write_policy(HERE / "policy_th.pdf", TH_POLICY, thai=True)
    _write_scanned(HERE / "policy_en.pdf", HERE / "scanned_en.pdf")
    _write_word(HERE / "policy_en.docx", EN_WORD)
    _write_word(HERE / "policy_th.docx", TH_WORD)
    _write_ocr_fixtures()


if __name__ == "__main__":
    main()
