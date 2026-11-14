"""The real Docling path on the committed fixture PDFs.

Needs the ``docs`` extra and Docling's layout and table models, so it is not run by
default or in CI. Docling downloads the models on first use; to use a prefetched copy
(e.g. where Hugging Face cannot create symlinks, as on Windows without developer mode):

    uv sync --extra docs
    uv run docling-tools models download layout tableformer -o <dir>
    DOCLING_ARTIFACTS_PATH=<dir> uv run pytest -m docling
"""

import unicodedata
from pathlib import Path

import pytest

from parlance.sources.document import DocumentSource

pytest.importorskip("docling", reason="needs the docs extra: uv sync --extra docs")

pytestmark = pytest.mark.docling

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "documents"


def test_docling_recovers_english_structure() -> None:
    doc = DocumentSource(FIXTURES / "policy_en.pdf").load()

    assert [(b.kind, b.text) for b in doc.blocks if b.kind != "table_cell"] == [
        ("heading", "Sample Motor Insurance Policy"),
        ("heading", "Part A General Conditions"),
        ("clause", "1.1 The insured must tell the insurer about any change of address."),
        ("clause", "1.2 The insurer may cancel this policy by giving 15 days notice."),
        ("heading", "Schedule of Benefits"),
        ("paragraph", "This schedule forms part of the policy."),
    ]
    clause = doc.blocks[2]
    assert clause.path == ["Part A General Conditions"]

    cells = [(b.metadata["row"], b.metadata["col"], b.text) for b in doc.blocks[5:-1]]
    assert cells == [
        ("0", "0", "Cover"),
        ("0", "1", "Limit (THB)"),
        ("1", "0", "Third-party liability"),
        ("1", "1", "1,000,000"),
        ("2", "0", "Medical expenses"),
        ("2", "1", "50,000"),
    ]
    assert all(
        b.kind == "table_cell" and b.path == ["Schedule of Benefits"] for b in doc.blocks[5:-1]
    )


def test_docling_keeps_thai_words_whole() -> None:
    doc = DocumentSource(FIXTURES / "policy_th.pdf").load()
    texts = [b.text for b in doc.blocks]

    # No block is a stray combining mark (tone mark or upper vowel split off its word).
    assert not [t for t in texts if all(unicodedata.category(c) == "Mn" for c in t)]
    assert "กรมธรรม์ประกันภัยรถยนต์ตัวอย่าง" in texts
    assert "ตารางนี้เป็นส่วนหนึ่งของกรมธรรม์" in texts
    cells = [b.text for b in doc.blocks if b.kind == "table_cell"]
    assert cells == [
        "ความคุ้มครอง",
        "วงเงิน (บาท)",
        "ความรับผิดต่อบุคคลภายนอก",
        "๑,๐๐๐,๐๐๐",
        "ค่ารักษาพยาบาล",
        "๕๐,๐๐๐",
    ]


def test_a_text_pdf_is_rebuilt_as_a_docx_with_headings_clauses_and_tables(
    tmp_path: Path,
) -> None:
    from parlance.documents.docx_builder import build_docx  # noqa: PLC0415
    from parlance.profiles import get_profile  # noqa: PLC0415
    from parlance.sources.docx_source import DocxSource, open_word  # noqa: PLC0415

    for name, language in (("policy_en.pdf", "en"), ("policy_th.pdf", "th")):
        document = DocumentSource(FIXTURES / name).load()
        path = tmp_path / f"{name}.docx"
        build_docx(document, get_profile(language)).save(str(path))

        blocks = DocxSource(path).load().blocks
        assert [b.text for b in blocks] == [b.text for b in document.blocks]
        kinds = [b.kind for b in blocks]
        assert kinds[:2] == ["heading", "heading"]
        assert kinds[-7:] == ["table_cell"] * 6 + ["paragraph"]
        table = open_word(path).tables[0]
        assert (len(table.rows), len(table.columns)) == (3, 2)
        clauses = [b.text for b in blocks if b.kind == "clause"]
        if language == "en":
            assert kinds[2:5] == ["clause", "clause", "heading"]
        else:
            # Docling's layout model joins the two Thai clauses into one item; both
            # survive, in order, with their numbers.
            assert len(clauses) == 1
            assert clauses[0].startswith("๑.๑ ")
            assert " ๑.๒ " in clauses[0]
