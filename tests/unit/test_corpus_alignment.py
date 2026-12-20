"""Extraction checks, clause alignment and the test set / memory build (synthetic text)."""

from pathlib import Path

import pymupdf
import pytest

from parlance.corpus.alignment import (
    FORMATS,
    AlignedSegment,
    align_versions,
    number_overlap,
    parse_document,
    segment_problems,
)
from parlance.corpus.build import build_corpus, write_memory_csv, write_test_set
from parlance.corpus.extraction import extraction_problems, pdf_lines
from parlance.eval.dataset import load_dataset
from parlance.sources.text import clean_text, join_lines
from parlance.translation_memory.importer import read_memory_file
from tests.corpus_samples import EN_LINES, GLOSSARY, TH_LINES, manifest_for, parse, reader

# --- extraction ---------------------------------------------------------------


def test_clean_text_fixes_decomposed_sara_am_and_ligatures() -> None:
    assert clean_text("กํากับ  ﬁre\n") == "กำกับ fire"


@pytest.mark.parametrize(
    ("text", "problem"),
    [
        ("ประกาศคณะกรรมการก ากับ", "detached_thai_vowel_or_mark"),
        ("ผู้เอาประกันภัย", "private_use_glyphs"),
        ("broken � text", "replacement_character"),
    ],
)
def test_extraction_problems_flag_garbled_text(text: str, problem: str) -> None:
    assert problem in extraction_problems(text)


def test_extraction_problems_pass_clean_text() -> None:
    assert extraction_problems("ประกาศคณะกรรมการกำกับ ข้อ ๑ ผู้เอาประกันภัย") == []
    assert extraction_problems("The insured shall notify the insurer.") == []


def test_join_lines_spaces_english_but_not_inside_thai_words() -> None:
    assert join_lines(["The insurer shall", "pay indemnity.", "non-", "life"]) == (
        "The insurer shall pay indemnity. non-life"
    )
    assert join_lines(["ค่าสินไหม", "ทดแทน ", "ภายใน ๑๕ วัน"]) == "ค่าสินไหมทดแทน ภายใน ๑๕ วัน"


# --- alignment ----------------------------------------------------------------


def test_parse_drops_furniture_headings_and_signature() -> None:
    parsed = parse("en", EN_LINES)
    assert [c.label for c in parsed.clauses] == ["c01", "c02", "c03", "c04"]
    text = " ".join(" ".join(c.lines()) for c in parsed.clauses)
    assert "Translation" not in text
    assert "Page" not in text
    assert "General Provisions" not in text
    assert "Notified" not in text
    assert [n for n, _ in parsed.clauses[3].items] == [1, 2]


def test_cross_reference_at_line_start_is_not_a_new_clause() -> None:
    lines = ["Clause 1 First.", "Clause 2 As set out in", "Clause 1 (1) above.", "Clause 3 Third."]
    parsed = parse("en", lines)
    assert [c.label for c in parsed.clauses] == ["c01", "c02", "c03"]
    assert "Clause 1 (1) above." in parsed.clauses[1].intro


def test_inserted_clause_numbering_is_accepted() -> None:
    parsed = parse("th", ["ข้อ ๑ หนึ่ง", "ข้อ ๑/๑ แทรก", "ข้อ ๒ สอง"])
    assert [c.label for c in parsed.clauses] == ["c01", "c01.1", "c02"]


def test_align_pairs_clauses_and_items_by_number() -> None:
    alignment = align_versions({"en": parse("en", EN_LINES), "th": parse("th", TH_LINES)})
    units = [s.unit for s in alignment.segments]
    assert units == ["preamble", "c01", "c02", "c03", "c04-intro", "c04-i01", "c04-i02"]
    by_unit = {s.unit: s for s in alignment.segments}
    assert by_unit["c04-i02"].texts == {
        "en": "(2) the insured has not delivered the documents.",
        "th": "(๒) ผู้เอาประกันภัยยังไม่ได้ส่งเอกสาร",
    }
    assert by_unit["c01"].texts["th"].endswith("ค่าสินไหมทดแทน พ.ศ. ๒๕๖๖")
    assert alignment.warnings == []


def test_align_keeps_whole_clause_when_items_differ() -> None:
    en = parse("en", ["Clause 1 Cases:", "(1) one;", "(2) two."])
    th = parse("th", ["ข้อ ๑ กรณี", "(๑) หนึ่ง และสอง"])
    alignment = align_versions({"en": en, "th": th})
    assert [s.unit for s in alignment.segments] == ["c01"]
    assert "item numbering differs" in alignment.warnings[0]


def test_align_reports_clause_missing_on_one_side() -> None:
    en = parse("en", ["Clause 1 One.", "Clause 2 Two."])
    th = parse("th", ["ข้อ ๑ หนึ่ง"])
    alignment = align_versions({"en": en, "th": th})
    assert [s.unit for s in alignment.segments] == ["c01"]
    assert alignment.warnings == ["clause (2, 0) only in en"]


def test_segment_problems_and_number_overlap() -> None:
    ok = AlignedSegment(
        "c03", {"en": "Pay within 15 days under Clause 4.", "th": "ชำระภายใน ๑๕ วัน ตามข้อ ๔"}
    )
    assert segment_problems(ok) == []
    assert number_overlap(ok) == 1.0
    garbled = AlignedSegment("c01", {"en": "The Insurance Commission", "th": "คณะกรรมการก ากับ"})
    assert "detached_thai_vowel_or_mark:th" in segment_problems(garbled)
    lopsided = AlignedSegment("c02", {"en": "A long English clause " * 10, "th": "สั้นมากเลยนะ"})
    assert any(p.startswith("length_ratio") for p in segment_problems(lopsided))


# --- build --------------------------------------------------------------------


def test_build_makes_both_directions_and_labels_terms(tmp_path: Path) -> None:
    manifest = manifest_for({"doc-a": "test"})
    result = build_corpus(
        manifest, tmp_path, GLOSSARY, reader({"doc-a_en.pdf": EN_LINES, "doc-a_th.pdf": TH_LINES})
    )
    assert result.summary()["items_per_direction"] == {"en->th": 7, "th->en": 7}
    by_id = {i.id: i for i in result.items}
    en_th = by_id["doc-a-c03-en-th"]
    assert en_th.register_id == "formal_written"
    assert en_th.origin == "public"
    assert en_th.review_status == "pending"
    assert en_th.context_before.endswith("following its publication.")
    # "documents" is in the source but its glossary target is not in the reference.
    assert en_th.expected_terms == ["pub-002", "pub-001"]
    th_en = by_id["doc-a-c03-th-en"]
    assert th_en.register_id == "formal"
    assert th_en.expected_terms == ["pub-002~rev", "pub-001~rev"]
    assert by_id["doc-a-preamble-en-th"].context_before == ""


def test_build_memory_skips_test_text_and_round_trips(tmp_path: Path) -> None:
    # doc-b repeats clause 2 of the test document verbatim: that row must not reach memory.
    memory_en = [
        "Clause 1 The insured shall notify the insurer without delay.",
        "Clause 2 This Notification shall take effect from the date following its publication.",
    ]
    memory_th = [
        "ข้อ ๑ ผู้เอาประกันภัยต้องแจ้งให้ผู้รับประกันภัยทราบโดยไม่ชักช้า",
        "ข้อ ๒ ประกาศนี้ให้ใช้บังคับตั้งแต่วันถัดจากวันประกาศเป็นต้นไป",
    ]
    texts = {
        "doc-a_en.pdf": EN_LINES,
        "doc-a_th.pdf": TH_LINES,
        "doc-b_en.pdf": memory_en,
        "doc-b_th.pdf": memory_th,
    }
    result = build_corpus(
        manifest_for({"doc-a": "test", "doc-b": "memory"}), tmp_path, GLOSSARY, reader(texts)
    )
    assert result.memory_dropped_for_leakage == 1
    assert [r["source_text"] for r in result.memory_rows] == [
        "Clause 1 The insured shall notify the insurer without delay."
    ]
    assert all(not i.doc_id.startswith("doc-b") for i in result.items)

    write_memory_csv(result.memory_rows, tmp_path / "memory.csv")
    entries = read_memory_file(tmp_path / "memory.csv")
    assert [(e.origin, e.source_lang, e.target_lang) for e in entries] == [("public", "en", "th")]

    write_test_set(result.items, tmp_path / "test_set.jsonl")
    loaded = load_dataset(tmp_path / "test_set.jsonl")
    assert [i.id for i in loaded] == [i.id for i in result.items]
    assert loaded[0].review_status == "pending"


def test_build_drops_garbled_pairs_and_reports_them(tmp_path: Path) -> None:
    th = [*TH_LINES[:4], "ข้อ ๒ ประกาศนี้ให้ใช้บังคับตั้งแต่วันถัดจากวันประกาศ ก ากับ", *TH_LINES[5:]]
    result = build_corpus(
        manifest_for({"doc-a": "test"}),
        tmp_path,
        GLOSSARY,
        reader({"doc-a_en.pdf": EN_LINES, "doc-a_th.pdf": th}),
    )
    report = result.documents[0]
    assert report.dropped == {"c02": ["detached_thai_vowel_or_mark:th"]}
    assert report.aligned == 7
    assert report.kept == 6
    assert not any("c02" in i.id for i in result.items)


# --- Acts and amending Acts ---------------------------------------------------

ACT_EN = [
    "Unofficial Translation*",
    "LIFE INSURANCE ACT",
    "Section 1",
    "This Act is called the Life Insurance Act.",
    "Section 2.",
    "In this Act, the insured means a person entitled to the sum.",
    "Section 3 (Repealed)",
    "Section 4",
    "The applicant must:",
    "(1) be of legal age;",
    "(2) meet section 3 (1) (A) and (B).",
    "7",
    "Section 5",
    "The Registrar may revoke the license.",
    "Ministerial Regulation",
    "Prescribing the Fees",
    "(1) Application Baht 100,000",
]
ACT_TH = [
    "พระราชบัญญัติประกันชีวิต",
    "มาตรา ๑ พระราชบัญญัตินี้เรียกว่า พระราชบัญญัติประกันชีวิต",
    "มาตรา ๒ ในพระราชบัญญัตินี้ ผู้เอาประกันภัย หมายความว่า ผู้มีสิทธิได้รับเงิน",
    "มาตรา ๓ (ยกเลิก)",
    "มาตรา ๔ ผู้ขอรับใบอนุญาตต้อง",
    "(๑) บรรลุนิติภาวะ",
    "(๒) เป็นไปตามมาตรา ๓",
    "(๑) (ก) และ (ข)",
    "มาตรา ๕ นายทะเบียนมีอำนาจเพิกถอนใบอนุญาต",
    "อัตราค่าธรรมเนียม",
    "(๑) คำขอ ๑๐๐,๐๐๐ บาท",
]


def _act(lang: str, lines: list[str]):  # type: ignore[no-untyped-def]
    return parse_document(lines, FORMATS["act"][lang])


def test_act_format_skips_repealed_and_stops_at_fee_schedule() -> None:
    alignment = align_versions({"en": _act("en", ACT_EN), "th": _act("th", ACT_TH)})
    units = [s.unit for s in alignment.segments]
    assert units == ["preamble", "s01", "s02", "s04-intro", "s04-i01", "s04-i02", "s05"]
    assert "s03: repealed placeholder skipped" in alignment.warnings
    by_unit = {s.unit: s for s in alignment.segments}
    # "(๑) (ก) และ (ข)" wrapped onto a new line is a cross-reference, not a new item (1).
    assert by_unit["s04-i02"].texts["th"] == "(๒) เป็นไปตามมาตรา ๓ (๑) (ก) และ (ข)"
    assert "Baht" not in by_unit["s05"].texts["en"]
    assert "บาท" not in by_unit["s05"].texts["th"]


def test_act_numbering_tolerates_a_lost_section_but_not_back_references() -> None:
    lines = ["มาตรา ๑ หนึ่ง", "มาตรา ๓ สาม", "มาตรา ๒ ตามที่อ้างถึง", "มาตรา ๓/๑ แทรก", "มาตรา ๙ ไกล"]
    parsed = _act("th", lines)
    assert [c.label for c in parsed.clauses] == ["s01", "s03", "s03.1"]


def test_amendment_format_keeps_only_quoted_sections() -> None:
    amendment_en = [
        "The Life Insurance Act (No. 4)",
        "Section 1",
        "This Act is called the Life Insurance Act (No. 4).",
        "Section 3",
        "The following provision will be added as section 2/1 of the Life Insurance Act.",
        '"Section 2/1',
        'Any action taken by electronic means must comply with the law."',
        "Section 4",
        "The provision in section 5 will be repealed and superseded by the following provision.",
        "“Section 5",
        "The Registrar may suspend the license.”",
        "Countersigned by",
    ]
    consolidated_th = [
        "มาตรา ๑ หนึ่ง",
        "มาตรา ๒ สอง",
        "มาตรา ๒/๑ การดำเนินการโดยวิธีการทางอิเล็กทรอนิกส์ต้องเป็นไปตามกฎหมาย",
        "มาตรา ๓ สาม",
        "มาตรา ๔ สี่",
        "มาตรา ๕ นายทะเบียนมีอำนาจสั่งพักใช้ใบอนุญาต",
    ]
    alignment = align_versions(
        {
            "en": parse_document(amendment_en, FORMATS["amendment"]["en"]),
            "th": parse_document(consolidated_th, FORMATS["amendment"]["th"]),
        }
    )
    by_unit = {s.unit: s.texts for s in alignment.segments}
    assert list(by_unit) == ["s02.1", "s05"]  # no Thai preamble lines -> no preamble pair
    assert by_unit["s05"] == {
        "en": "Section 5 The Registrar may suspend the license.",
        "th": "มาตรา ๕ นายทะเบียนมีอำนาจสั่งพักใช้ใบอนุญาต",
    }
    assert by_unit["s02.1"]["en"].endswith("comply with the law.")


def test_build_applies_manifest_exclusions(tmp_path: Path) -> None:
    manifest = manifest_for({"doc-a": "test"})
    manifest.documents[0].format = "act"
    manifest.documents[0].exclude_units = {"s04": "amended later", "preamble": "title page"}
    result = build_corpus(
        manifest, tmp_path, GLOSSARY, reader({"doc-a_en.pdf": ACT_EN, "doc-a_th.pdf": ACT_TH})
    )
    report = result.documents[0]
    assert report.dropped["s04-i01"] == ["excluded: amended later"]
    assert report.dropped["preamble"] == ["excluded: title page"]
    assert {i.id.rsplit("-", 2)[0] for i in result.items} == {
        "doc-a-s01",
        "doc-a-s02",
        "doc-a-s05",
    }


def test_pdf_lines_filters_small_and_coloured_spans(tmp_path: Path) -> None:
    path = tmp_path / "sample.pdf"
    pdf = pymupdf.open()  # type: ignore[no-untyped-call]
    page = pdf.new_page()
    page.insert_text((72, 72), "Section 9 Body text", fontsize=11)
    page.insert_text((150, 72), "8", fontsize=6)  # footnote marker on the same line
    page.insert_text((72, 100), "Linked regulation title", fontsize=11, color=(0, 0, 1))
    page.insert_text((72, 700), "8 Section 9 was amended.", fontsize=8)  # footnote
    pdf.save(path)  # type: ignore[no-untyped-call]
    pdf.close()  # type: ignore[no-untyped-call]

    everything = " ".join(pdf_lines(path))
    assert "Linked regulation" in everything
    assert "was amended" in everything
    body = pdf_lines(path, min_font_size=10, text_colors=[0])
    assert [line.strip() for line in body] == ["Section 9 Body text"]
