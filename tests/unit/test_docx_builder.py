from pathlib import Path

from docx.oxml.ns import qn

from parlance.documents.docx_builder import build_docx
from parlance.profiles import get_profile
from parlance.sources.base import Block, Document
from parlance.sources.document import DocumentSource
from parlance.sources.docx_source import DocxSource, open_word

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "documents"


def _cell(text: str, table: int, row: int, col: int, **spans: int) -> Block:
    metadata = {"table": str(table), "row": str(row), "col": str(col)}
    metadata |= {key: str(value) for key, value in spans.items()}
    return Block(kind="table_cell", text=text, metadata=metadata)


# What the Docling path gives for a policy PDF (see tests/integration).
STRUCTURED = Document(
    blocks=[
        Block(kind="title", text="Sample Motor Insurance Policy"),
        Block(kind="heading", text="Part A General Conditions"),
        Block(kind="clause", text="1.1 The insured must tell the insurer."),
        Block(kind="clause", text="1.2 The insurer may cancel this policy."),
        Block(kind="list_item", text="a bulleted note"),
        Block(kind="heading", text="Schedule of Benefits"),
        _cell("Cover", 0, 0, 0),
        _cell("Limit (THB)", 0, 0, 1),
        _cell("Medical expenses", 0, 1, 0),
        _cell("50,000", 0, 1, 1),
        _cell("Limits apply per accident.", 0, 2, 0, col_span=2),
        Block(kind="caption", text="Table 1"),
        _cell("Second", 1, 0, 0),
        Block(kind="paragraph", text="This schedule forms part of the policy."),
    ]
)


def _rebuild(document: Document, language: str, tmp_path: Path) -> Path:
    path = tmp_path / "rebuilt.docx"
    build_docx(document, get_profile(language)).save(str(path))
    return path


def test_structure_comes_back_in_reading_order_with_styles(tmp_path: Path) -> None:
    path = _rebuild(STRUCTURED, "en", tmp_path)

    blocks = DocxSource(path).load().blocks

    assert [(b.kind, b.text) for b in blocks] == [
        ("title", "Sample Motor Insurance Policy"),
        ("heading", "Part A General Conditions"),
        ("clause", "1.1 The insured must tell the insurer."),
        ("clause", "1.2 The insurer may cancel this policy."),
        ("list_item", "a bulleted note"),
        ("heading", "Schedule of Benefits"),
        ("table_cell", "Cover"),
        ("table_cell", "Limit (THB)"),
        ("table_cell", "Medical expenses"),
        ("table_cell", "50,000"),
        ("table_cell", "Limits apply per accident."),
        ("paragraph", "Table 1"),  # Caption style, read back as a paragraph
        ("table_cell", "Second"),
        ("paragraph", "This schedule forms part of the policy."),
    ]
    word = open_word(path)
    assert len(word.tables) == 2
    first = word.tables[0]
    assert (len(first.rows), len(first.columns)) == (3, 2)
    assert first.style is not None
    assert first.style.name == "Table Grid"
    merged = first.rows[2]._tr.tc_lst
    assert len(merged) == 1
    assert merged[0].grid_span == 2


def test_thai_source_text_gets_a_thai_font(tmp_path: Path) -> None:
    document = Document(
        blocks=[
            Block(kind="heading", text="ตารางผลประโยชน์"),
            _cell("ค่ารักษาพยาบาล", 0, 0, 0),
        ]
    )

    word = open_word(_rebuild(document, "th", tmp_path))

    fonts = [rf.get(qn("w:cs")) for rf in word.element.body.iter(qn("w:rFonts"))]
    assert fonts == ["Tahoma", "Tahoma"]


def test_a_text_pdf_without_docling_becomes_a_docx_with_its_clauses(tmp_path: Path) -> None:
    document = DocumentSource(FIXTURES / "policy_en.pdf", prefer_docling=False).load()

    blocks = DocxSource(_rebuild(document, "en", tmp_path)).load().blocks

    assert [b.text for b in blocks] == [b.text for b in document.blocks]
    assert [b.kind for b in blocks].count("clause") == 2
