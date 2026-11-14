from io import BytesIO
from pathlib import Path
from typing import Any

import docx
import pytest
from docx.document import Document as WordDocument
from docx.enum.text import WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from parlance.documents.docx_writer import DocxWriteError, write_docx
from parlance.documents.report import BlockOutcome, build_report
from parlance.documents.translate import TranslatedDocument, translate_document
from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, TranslationRequest
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.pipeline.runner import TranslationPipeline
from parlance.sources.base import Block, Document
from parlance.sources.docx_source import (
    LOCATOR,
    DocxSource,
    open_word,
    paragraph_by_locator,
    paragraph_text,
)
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from tests.fakes import FakeChatModel

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "src" / "parlance" / "prompts"
FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "documents"

# Layout elements that must come through a translation unchanged.
_LAYOUT_TAGS = [qn(f"w:{tag}") for tag in ("pPr", "tblPr", "tblGrid", "trPr", "tcPr", "sectPr")]


def _translate(
    path: Path, source: str, target: str, glossary_terms: list[GlossaryTerm], reply: Any = None
) -> TranslatedDocument:
    pipeline = TranslationPipeline(
        glossary=InMemoryGlossaryRepository(glossary_terms + reverse_terms(glossary_terms)),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=FakeChatModel(reply=reply or (lambda s: f"แปล {s}")),
    )
    request = TranslationRequest(text="", source_lang=source, target_lang=target, mode="full")
    return translate_document(pipeline, DocxSource(path).load(), request)


def _write(path: Path, translated: TranslatedDocument, target: str, tmp_path: Path) -> Path:
    out = tmp_path / f"translated_{path.name}"
    write_docx(path, translated, target, out)
    return out


def _stories(word: WordDocument) -> list[Any]:
    parts = [word.element.body]
    for section in word.sections:
        parts += [section.header._element, section.footer._element]
    return parts


def _layout(word: WordDocument) -> list[list[str]]:
    return [[element.xml for element in story.iter(*_LAYOUT_TAGS)] for story in _stories(word)]


def _counts(word: WordDocument) -> list[tuple[int, int]]:
    return [
        (len(story.findall(f".//{qn('w:p')}")), len(story.findall(f".//{qn('w:tbl')}")))
        for story in _stories(word)
    ]


def test_round_trip_keeps_structure_and_puts_translations_in_place(
    glossary_terms: list[GlossaryTerm], tmp_path: Path
) -> None:
    original = FIXTURES / "policy_en.docx"
    translated = _translate(original, "en", "th", glossary_terms)

    out = _write(original, translated, "th", tmp_path)

    before, after = open_word(original), open_word(out)
    assert _counts(after) == _counts(before)
    assert _layout(after) == _layout(before)  # styles, numbering, tables, sections
    paragraphs = paragraph_by_locator(after)
    for outcome in translated.blocks:
        written = paragraph_text(paragraphs[outcome.block.metadata[LOCATOR]])
        assert written == outcome.text
    assert paragraph_text(paragraphs["body/2"]).startswith("แปล The insured")
    assert paragraph_text(paragraphs["body/9/r1/c1/0"]) == "1,000,000"  # skipped: unchanged
    assert paragraph_text(paragraphs["header:0/0"]) == "แปล Sample Insurer Co., Ltd."
    assert paragraph_text(paragraphs["body/7"]) == ""  # the empty paragraph is still there
    # The output reads back into the same blocks, translated.
    reread = DocxSource(out).load().blocks
    assert [b.metadata for b in reread] == [o.block.metadata for o in translated.blocks]
    assert [b.text for b in reread] == [o.text for o in translated.blocks]


def test_thai_target_gets_a_thai_font_and_english_target_keeps_fonts(
    glossary_terms: list[GlossaryTerm], tmp_path: Path
) -> None:
    to_thai = _write(
        FIXTURES / "policy_en.docx",
        _translate(FIXTURES / "policy_en.docx", "en", "th", glossary_terms),
        "th",
        tmp_path,
    )
    to_english = _write(
        FIXTURES / "policy_th.docx",
        _translate(FIXTURES / "policy_th.docx", "th", "en", glossary_terms, lambda s: "Done."),
        "en",
        tmp_path,
    )

    thai_fonts = {rf.get(qn("w:cs")) for rf in open_word(to_thai).element.body.iter(qn("w:rFonts"))}
    assert thai_fonts == {"Tahoma"}
    assert not list(open_word(to_english).element.body.iter(qn("w:rFonts")))


def test_paragraph_takes_its_dominant_runs_formatting(
    glossary_terms: list[GlossaryTerm], tmp_path: Path
) -> None:
    original = FIXTURES / "policy_en.docx"
    out = _write(original, _translate(original, "en", "th", glossary_terms), "th", tmp_path)

    clause = paragraph_by_locator(open_word(out))["body/4"]
    # "2.1 " + bold "Excess" + a longer plain run: one plain run carries the translation.
    assert [(run.text, run.bold) for run in clause.runs] == [
        ("แปล 2.1 Excess means the amount the insured pays first.", None)
    ]


def _single_run_document(tmp_path: Path, *, bold: bool, size: int | None) -> Path:
    word = docx.Document()
    run = word.add_paragraph().add_run("The insurer pays.")
    run.bold = bold
    if size:
        run.font.size = docx.shared.Pt(size)
    path = tmp_path / "single.docx"
    word.save(str(path))
    return path


def _translated(path: Path, text: str) -> TranslatedDocument:
    blocks = DocxSource(path).load().blocks
    outcomes = [
        BlockOutcome(index=i, block=b, status="translated", text=text) for i, b in enumerate(blocks)
    ]
    report = build_report(outcomes, mode="full", lang_pair="", prompt_version=None, memory_on=False)
    return TranslatedDocument(document=Document(blocks=blocks), blocks=outcomes, report=report)


def test_complex_script_bold_and_size_follow_the_run_for_thai(tmp_path: Path) -> None:
    path = _single_run_document(tmp_path, bold=True, size=14)
    out = tmp_path / "out.docx"

    write_docx(path, _translated(path, "ผู้รับประกันภัยจ่าย"), "th", out)

    r_pr = open_word(out).paragraphs[0].runs[0]._r.rPr
    assert r_pr is not None
    assert r_pr.rFonts is not None
    children = [child.tag.split("}")[1] for child in r_pr]
    assert children == ["rFonts", "b", "bCs", "sz", "szCs"]  # schema order
    assert r_pr.find(qn("w:szCs")).get(qn("w:val")) == "28"
    assert r_pr.rFonts.get(qn("w:cs")) == "Tahoma"


def test_field_results_images_and_page_breaks_survive(tmp_path: Path) -> None:
    word = docx.Document()
    paragraph = word.add_paragraph()
    paragraph.add_run("Page ")
    for kind, child in (("begin", None), (None, "instr"), ("separate", None), (None, "3")):
        run = OxmlElement("w:r")
        if kind:
            char = OxmlElement("w:fldChar")
            char.set(qn("w:fldCharType"), kind)
            run.append(char)
        elif child == "instr":
            code = OxmlElement("w:instrText")
            code.text = " PAGE "
            run.append(code)
        else:
            shown = OxmlElement("w:t")
            shown.text = "3"
            run.append(shown)
        paragraph._p.append(run)
    end = OxmlElement("w:r")
    end_char = OxmlElement("w:fldChar")
    end_char.set(qn("w:fldCharType"), "end")
    end.append(end_char)
    paragraph._p.append(end)
    tail = paragraph.add_run(" of the policy wording")
    tail.add_break(WD_BREAK.PAGE)
    path = tmp_path / "fields.docx"
    word.save(str(path))

    out = tmp_path / "out.docx"
    write_docx(path, _translated(path, "หน้า ของเงื่อนไขกรมธรรม์"), "th", out)

    p = open_word(out).paragraphs[0]._p
    assert len(p.findall(f".//{qn('w:fldChar')}")) == 3
    assert [t.text for t in p.iter(qn("w:t"))] == ["3", "หน้า ของเงื่อนไขกรมธรรม์"]
    assert p.find(f".//{qn('w:br')}").get(qn("w:type")) == "page"


def test_failed_blocks_keep_their_source_text(
    glossary_terms: list[GlossaryTerm], tmp_path: Path
) -> None:
    def reply(text: str) -> str:
        if "Exclusions" in text:
            raise TimeoutError("timed out")
        return f"แปล {text}"

    original = FIXTURES / "policy_en.docx"
    translated = _translate(original, "en", "th", glossary_terms, reply)
    assert translated.report.failed == 1

    out = _write(original, translated, "th", tmp_path)

    assert paragraph_text(paragraph_by_locator(open_word(out))["body/5"]) == "Exclusions"


def test_writing_into_a_different_docx_is_refused(
    glossary_terms: list[GlossaryTerm], tmp_path: Path
) -> None:
    translated = _translate(FIXTURES / "policy_en.docx", "en", "th", glossary_terms)
    with pytest.raises(DocxWriteError, match="does not match"):
        write_docx(FIXTURES / "policy_th.docx", translated, "th", BytesIO())

    no_locator = translated.model_copy(
        update={
            "blocks": [
                translated.blocks[0].model_copy(update={"block": Block(text="Sample Motor")})
            ]
        }
    )
    with pytest.raises(DocxWriteError, match="no DOCX locator"):
        write_docx(FIXTURES / "policy_en.docx", no_locator, "th", BytesIO())
