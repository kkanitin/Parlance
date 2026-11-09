from pathlib import Path

import docx
import pytest
from docx.document import Document as WordDocument
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph

from parlance.sources.base import DocumentSourceError
from parlance.sources.document import DocumentSource
from parlance.sources.docx_source import (
    LOCATOR,
    DocxSource,
    open_word,
    paragraph_by_locator,
    paragraph_text,
    read_blocks,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "documents"

TITLE = "Sample Motor Insurance Policy"
PART_A = [TITLE, "Part A General Conditions"]
EXCLUSIONS = [*PART_A, "Exclusions"]
SCHEDULE = [TITLE, "Schedule of Benefits"]


def test_english_fixture_loads_into_blocks_with_locators() -> None:
    doc = DocxSource(FIXTURES / "policy_en.docx").load()

    assert doc.source_name == "policy_en.docx"
    assert [(b.kind, b.text, b.path, b.metadata[LOCATOR]) for b in doc.blocks] == [
        ("title", TITLE, [TITLE], "body/0"),
        ("heading", "Part A General Conditions", PART_A, "body/1"),
        # Word numbering: the "1." is drawn by Word, not part of the text.
        (
            "list_item",
            "The insured must tell the insurer about any change of address.",
            PART_A,
            "body/2",
        ),
        (
            "list_item",
            "The insurer may cancel this policy by giving 15 days notice.",
            PART_A,
            "body/3",
        ),
        ("clause", "2.1 Excess means the amount the insured pays first.", PART_A, "body/4"),
        ("heading", "Exclusions", EXCLUSIONS, "body/5"),
        ("paragraph", "The insurer does not pay for wear and tear.", EXCLUSIONS, "body/6"),
        # body/7 is an empty paragraph: no block, but it keeps its index.
        ("heading", "Schedule of Benefits", SCHEDULE, "body/8"),
        ("table_cell", "Cover", SCHEDULE, "body/9/r0/c0/0"),
        ("table_cell", "Limit (THB)", SCHEDULE, "body/9/r0/c1/0"),
        ("table_cell", "Third-party liability", SCHEDULE, "body/9/r1/c0/0"),
        ("table_cell", "1,000,000", SCHEDULE, "body/9/r1/c1/0"),
        ("table_cell", "Medical expenses", SCHEDULE, "body/9/r2/c0/0"),
        ("table_cell", "50,000", SCHEDULE, "body/9/r2/c1/0"),
        # Merged across both columns: one cell.
        ("table_cell", "Limits apply per accident.", SCHEDULE, "body/9/r3/c0/0"),
        ("paragraph", "This schedule forms part of the policy.", SCHEDULE, "body/10"),
        ("paragraph", "Sample Insurer Co., Ltd.", [], "header:0/0"),
        ("paragraph", "Policy wording, version 1", [], "footer:0/0"),
    ]
    cells = [b.metadata for b in doc.blocks if b.kind == "table_cell"]
    assert [(m["table"], m["row"], m["col"]) for m in cells] == [
        ("0", "0", "0"),
        ("0", "0", "1"),
        ("0", "1", "0"),
        ("0", "1", "1"),
        ("0", "2", "0"),
        ("0", "2", "1"),
        ("0", "3", "0"),
    ]


def test_thai_fixture_has_the_same_structure_and_exact_text() -> None:
    english = DocxSource(FIXTURES / "policy_en.docx").load().blocks
    thai = DocxSource(FIXTURES / "policy_th.docx").load().blocks

    assert [(b.kind, b.metadata) for b in thai] == [(b.kind, b.metadata) for b in english]
    assert thai[0].text == "กรมธรรม์ประกันภัยรถยนต์ตัวอย่าง"
    # Thai digits count as a typed clause number.
    assert thai[4].kind == "clause"
    assert thai[4].text == "๒.๑ ความเสียหายส่วนแรก หมายถึง จำนวนเงินที่ผู้เอาประกันภัยต้องรับผิดชอบเอง"
    assert thai[11].text == "๑,๐๐๐,๐๐๐"


def test_every_locator_finds_its_paragraph_again() -> None:
    for name in ("policy_en.docx", "policy_th.docx"):
        word = open_word(FIXTURES / name)
        blocks = read_blocks(word)
        paragraphs = paragraph_by_locator(word)
        assert [paragraph_text(paragraphs[b.metadata[LOCATOR]]) for b in blocks] == [
            b.text for b in blocks
        ]


def test_document_source_reads_docx_without_docling() -> None:
    doc = DocumentSource(FIXTURES / "policy_en.docx").load()
    assert doc.blocks[0].metadata[LOCATOR] == "body/0"


def test_a_file_that_is_not_a_docx_is_a_clear_error(tmp_path: Path) -> None:
    path = tmp_path / "policy.docx"
    path.write_bytes(b"not a zip file")
    with pytest.raises(DocumentSourceError, match="not a readable DOCX"):
        DocxSource(path).load()


# --- Edge cases built in place ---------------------------------------------------------


def _save_and_read(word: WordDocument, tmp_path: Path) -> list[tuple[str, str]]:
    path = tmp_path / "case.docx"
    word.save(str(path))
    return [(b.metadata[LOCATOR], b.text) for b in DocxSource(path).load().blocks]


def _add_field(paragraph: Paragraph, instruction: str, result: str) -> None:
    def run_with(child: object) -> None:
        run = OxmlElement("w:r")
        run.append(child)
        paragraph._p.append(run)

    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    run_with(begin)
    code = OxmlElement("w:instrText")
    code.text = instruction
    run_with(code)
    separate = OxmlElement("w:fldChar")
    separate.set(qn("w:fldCharType"), "separate")
    run_with(separate)
    shown = OxmlElement("w:t")
    shown.text = result
    run_with(shown)
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run_with(end)


def test_field_results_are_not_text_but_hyperlinks_are(tmp_path: Path) -> None:
    word = docx.Document()
    footer = word.sections[0].footer.paragraphs[0]
    footer.text = "Page "
    _add_field(footer, " PAGE ", "3")
    footer.add_run(" of the policy")

    body = word.add_paragraph("See ")
    link = OxmlElement("w:hyperlink")
    link_run = OxmlElement("w:r")
    link_text = OxmlElement("w:t")
    link_text.text = "the website"
    link_run.append(link_text)
    link.append(link_run)
    body._p.append(link)
    body.add_run("\tfor details.")

    assert _save_and_read(word, tmp_path) == [
        ("body/0", "See the website for details."),
        ("footer:0/0", "Page of the policy"),
    ]


def test_merged_and_nested_cells_appear_once_with_their_own_locators(tmp_path: Path) -> None:
    word = docx.Document()
    table = word.add_table(rows=2, cols=2)
    merged = table.cell(0, 0).merge(table.cell(1, 0))  # merged downwards
    merged.text = "Cover"
    table.cell(0, 1).text = "Top right"
    inner = table.cell(1, 1).add_table(rows=1, cols=1)
    inner.cell(0, 0).text = "Nested"

    assert _save_and_read(word, tmp_path) == [
        ("body/0/r0/c0/0", "Cover"),
        ("body/0/r0/c1/0", "Top right"),
        # r1/c0 continues the merged cell: skipped. Cell r1/c1 holds an empty
        # paragraph (index 0) and then the nested table (index 1).
        ("body/0/r1/c1/1/r0/c0/0", "Nested"),
    ]


def test_linked_headers_are_read_once_and_first_page_headers_when_on(tmp_path: Path) -> None:
    word = docx.Document()
    word.add_paragraph("Body")
    first = word.sections[0]
    first.header.paragraphs[0].text = "Running header"
    first.different_first_page_header_footer = True
    first.first_page_header.paragraphs[0].text = "Cover page header"
    second = word.add_section()
    assert second.header.is_linked_to_previous

    assert _save_and_read(word, tmp_path) == [
        ("body/0", "Body"),
        ("header:0/0", "Running header"),
        ("first_page_header:0/0", "Cover page header"),
    ]
