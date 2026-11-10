"""Pre-aligned (interleaved) sources for the corpus builder (PAR-73). Offline: tmp files."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from parlance.config import PROJECT_ROOT
from parlance.corpus.alignment import AlignedSegment
from parlance.corpus.build import build_corpus
from parlance.corpus.interleaved import (
    INTERLEAVED_FORMATS,
    InterleavedFileError,
    align_interleaved,
    interleaved_problems,
    read_interleaved,
)
from parlance.corpus.manifest import (
    CorpusManifest,
    SourceDocument,
    SourceFile,
    load_manifest,
    save_manifest,
)
from parlance.models import GlossaryTerm

JLT = INTERLEAVED_FORMATS["jlt"]

# A synthetic Act in the Japanese Law Translation layout: Japanese line, then English.
LINES = [
    "保険法",
    "Insurance Act",
    "第一章　総則（第一条・第二条）",
    "Chapter I General Provisions (Article 1 and Article 2)",
    "附　則",
    "Supplementary Provisions",  # table of contents: before the first article
    "第一章　総則",
    "Chapter I General Provisions",
    "（趣旨）",
    "(Purpose)",
    "第一条　保険者は、被保険者に対し保険給付を行う義務を負う。",
    "Article 1  The insurer is obliged to make a payment of insurance proceeds to the insured.",
    "第二条の二　保険契約者は、保険料を支払う義務を負う。",
    "Article 2-2  (1) The policyholder is obliged to pay the premium.",
    "２　被保険者は、保険事故の発生を通知しなければならない。",
    "(2) The insured must give notice of the occurrence of the insured event.",
    "３　被保険者は、その旨を通知しなければならない。",
    "(3) The insurer and the insured must give notice to that effect.",
    "附　則",
    "Supplementary Provisions",
    "第一条　この法律は、公布の日から施行する。",
    "Article 1  This Act comes into effect as of the date of promulgation.",
    "附　則　〔令和元年法律第一号〕",
    "Supplementary Provisions  [Act No. 1 of 2019]",
    "第一条　この法律は、公布の日から起算して一年を経過した日から施行する。",
    "Article 1  This Act comes into effect as of the day on which one year has elapsed.",
]


def _file(**kwargs: object) -> SourceFile:
    data: dict[str, object] = {
        "lang": "ja",
        "url": "https://example.org/act_je.txt",
        "raw_path": "jlt/act_je.txt",
        "official": True,
        "alternates_with": {"lang": "en", "official": False},
    }
    data.update(kwargs)
    return SourceFile.model_validate(data)


def _write(tmp_path: Path, lines: list[str], bom: bool = True) -> Path:
    path = tmp_path / "jlt" / "act_je.txt"
    path.parent.mkdir(parents=True, exist_ok=True)
    text = ("﻿" if bom else "") + "\r\n".join(lines) + "\r\n"
    path.write_bytes(text.encode("utf-8"))
    return path


def test_pairs_are_read_with_bom_crlf_and_blank_lines(tmp_path: Path) -> None:
    path = _write(tmp_path, ["保険法", "", "Insurance Act", "  ", "第一条", "Article 1"])
    assert read_interleaved(path) == [("保険法", "Insurance Act"), ("第一条", "Article 1")]


def test_odd_line_count_is_an_error_not_a_shifted_pairing(tmp_path: Path) -> None:
    path = _write(tmp_path, LINES[:-1])
    with pytest.raises(InterleavedFileError, match="odd number"):
        read_interleaved(path)


def test_units_follow_articles_and_supplementary_provisions(tmp_path: Path) -> None:
    pairs = read_interleaved(_write(tmp_path, LINES))
    result = align_interleaved(pairs, _file(), JLT)
    units = [s.unit for s in result.segments]
    assert units == [
        "head-01",  # title
        "head-05",  # caption before Article 1
        "a001-01",
        "a002.2-01",
        "a002.2-02",
        "a002.2-03",
        "sp1-a001-01",
        "sp2-a001-01",
    ]
    # Headings, the table of contents and the supplementary-provisions markers.
    assert result.headings == ["head-02", "head-03", "head-04", "sp1-head-01", "sp2-head-01"]
    segment = result.segments[3]
    assert segment.texts == {
        "ja": "第二条の二　保険契約者は、保険料を支払う義務を負う。",
        "en": "Article 2-2  (1) The policyholder is obliged to pay the premium.",
    }


def test_headings_are_dropped(tmp_path: Path) -> None:
    result = align_interleaved(read_interleaved(_write(tmp_path, LINES)), _file(), JLT)
    kept = {s.texts["en"] for s in result.segments}
    assert not any(text.startswith(("Chapter", "Supplementary")) for text in kept)
    assert len(result.headings) == 5


def test_article_range_keeps_only_those_articles_of_the_main_text(tmp_path: Path) -> None:
    pairs = read_interleaved(_write(tmp_path, LINES))
    result = align_interleaved(pairs, _file(articles=(2, 2)), JLT)
    assert [s.unit for s in result.segments] == ["a002.2-01", "a002.2-02", "a002.2-03"]
    assert "sp1-a001-01" in result.outside_articles


def test_numbering_that_goes_backwards_never_reuses_a_unit(tmp_path: Path) -> None:
    repeated = LINES[:12] + LINES[10:12]  # Article 1 again, without a supplementary marker
    with pytest.raises(InterleavedFileError, match="a001-01 occurs twice"):
        align_interleaved(read_interleaved(_write(tmp_path, repeated)), _file(), JLT)


def test_length_check_is_scaled_by_each_language() -> None:
    # Japanese needs far fewer characters than English: a normal pair passes...
    ja = "保険契約者は、保険料を支払う義務を負う。"
    en = "The policyholder is obliged to pay the premium under the insurance policy."
    assert interleaved_problems(AlignedSegment("a001-01", {"ja": ja, "en": en})) == []
    # ...but a pair whose English is many times too long (a shifted line) does not.
    shifted = AlignedSegment("a001-02", {"ja": ja, "en": en * 6})
    assert any(p.startswith("scaled_length_ratio") for p in interleaved_problems(shifted))


def test_manifest_needs_one_interleaved_file_for_format_jlt() -> None:
    base = {
        "doc_id": "act",
        "title": "Act",
        "publisher": "MoJ",
        "published": "2008",
        "licence": "PDL1.0",
        "split": "test",
        "retrieved": "2026-11-10",
    }
    document = SourceDocument.model_validate({**base, "format": "jlt", "files": [_file()]})
    assert document.languages == {"ja", "en"}
    with pytest.raises(ValidationError, match="needs one interleaved file"):
        SourceDocument.model_validate({**base, "format": "act", "files": [_file()]})
    plain = _file(alternates_with=None)
    with pytest.raises(ValidationError, match="needs one interleaved file"):
        SourceDocument.model_validate({**base, "format": "jlt", "files": [plain]})


def test_older_manifests_are_saved_unchanged(tmp_path: Path) -> None:
    for version in ("v0.1", "v0.2"):
        source = PROJECT_ROOT / "data" / "public" / version / "sources.json"
        saved = tmp_path / f"{version}.json"
        save_manifest(load_manifest(source), saved)
        assert saved.read_bytes() == source.read_bytes().replace(b"\r\n", b"\n")


def _term(term_id: str, source_term: str, target_term: str) -> GlossaryTerm:
    return GlossaryTerm(
        term_id=term_id,
        source_lang="en",
        target_lang="ja",
        domain="insurance",
        source_term=source_term,
        target_term=target_term,
    )


def test_build_labels_terms_with_the_eval_post_check(tmp_path: Path) -> None:
    raw = tmp_path / "raw"
    _write(raw, LINES)
    manifest = CorpusManifest.model_validate(
        {
            "dataset": "synthetic-jlt",
            "version": "0.1",
            "domain": "insurance",
            "languages": ["en", "ja"],
            "documents": [
                {
                    "doc_id": "act",
                    "title": "Act",
                    "publisher": "MoJ",
                    "published": "2008",
                    "licence": "PDL1.0",
                    "split": "test",
                    "retrieved": "2026-11-10",
                    "format": "jlt",
                    "files": [_file().model_dump(mode="json")],
                    "exclude_units": {"sp1": "transitional", "sp2": "transitional"},
                }
            ],
        }
    )
    insurer = _term("t-insurer", "insurer", "保険者")
    insured = _term("t-insured", "insured", "被保険者")
    insurance_event = _term("t-event", "insured event", "保険事故")
    result = build_corpus(manifest, raw, [insurer, insured, insurance_event])
    by_id = {item.id: item for item in result.items}
    assert len(by_id) == len(result.items)  # unique ids
    assert {i.doc_id for i in result.items} == {"act"}
    article_1 = by_id["act-a001-01-en-ja"]
    assert article_1.expected_terms == ["t-insurer", "t-insured"]
    # "insured" in "insured event" is claimed by the longer term on both sides.
    notice = by_id["act-a002.2-02-en-ja"]
    assert notice.expected_terms == ["t-insured", "t-event"]
    # 保険者 only inside 被保険者 in the reference: "insurer" is not expected there.
    assert by_id["act-a002.2-03-en-ja"].expected_terms == ["t-insured"]
    assert not any(i.id.startswith("act-sp") for i in result.items)
