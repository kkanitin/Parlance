"""Sources paired by sentence id, one file per language (FLEURS text, PAR-112)."""

from pathlib import Path

import pytest

from parlance.corpus.build import build_corpus
from parlance.corpus.manifest import CorpusManifest
from parlance.corpus.sentence_pairs import align_by_id, has_document_context, read_fleurs_text
from parlance.models import GlossaryTerm


def _tsv(rows: list[tuple[str, str]]) -> str:
    # id, audio file, raw transcription, normalized transcription, ... (FLEURS layout)
    return "".join(f"{i}\t{i}-a.wav\t{text}\t{text.lower()}\tx\t1\tMALE\n" for i, text in rows)


def _write(folder: Path, name: str, rows: list[tuple[str, str]]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(_tsv(rows), encoding="utf-8")


def test_reader_takes_the_first_recording_of_each_sentence(tmp_path: Path) -> None:
    _write(
        tmp_path, "vi.tsv", [("7", "Câu thứ bảy."), ("7", "Câu thứ bảy (lần hai)."), ("3", "Ba.")]
    )
    assert read_fleurs_text(tmp_path / "vi.tsv") == {"7": "Câu thứ bảy.", "3": "Ba."}


def test_join_keeps_shared_ids_in_numeric_order_and_reports_the_rest() -> None:
    alignment = align_by_id(
        {
            "en": {"10": "Ten.", "9": "Nine.", "100": "Hundred.", "5": "Five."},
            "vi": {"100": "Một trăm.", "9": "Chín.", "10": "Mười.", "6": "Sáu."},
        }
    )
    assert [s.unit for s in alignment.segments] == ["s9", "s10", "s100"]
    assert alignment.segments[0].texts == {"en": "Nine.", "vi": "Chín."}
    assert alignment.unpaired == {"en": ["5"], "vi": ["6"]}


def test_join_needs_two_languages() -> None:
    with pytest.raises(ValueError, match="two languages"):
        align_by_id({"en": {"1": "One."}})


def test_only_running_text_formats_have_document_context() -> None:
    assert has_document_context("act")
    assert has_document_context("jlt")
    assert not has_document_context("fleurs")


def _manifest() -> CorpusManifest:
    def files(split: str) -> list[dict[str, object]]:
        return [
            {
                "lang": lang,
                "url": f"https://example.org/{lang}.{split}.tsv",
                "raw_path": f"fleurs-text/{lang}.{split}.tsv",
                "official": lang == "en",
            }
            for lang in ("en", "vi")
        ]

    def document(doc_id: str, split: str) -> dict[str, object]:
        return {
            "doc_id": doc_id,
            "title": doc_id,
            "publisher": "test",
            "published": "2022",
            "licence": "CC BY-SA 4.0",
            "split": split,
            "retrieved": "2026-11-10",
            "format": "fleurs",
            "files": files(split),
        }

    return CorpusManifest.model_validate(
        {
            "dataset": "fleurs-vi-en",
            "version": "0.1",
            "domain": "general",
            "languages": ["en", "vi"],
            "documents": [document("fleurs-test", "test"), document("fleurs-dev", "memory")],
            "review": {"level": "unreviewed", "note": "test"},
        }
    )


def test_build_pairs_by_id_without_context_and_keeps_memory_apart(tmp_path: Path) -> None:
    raw = tmp_path / "fleurs-text"
    _write(
        raw,
        "en.test.tsv",
        [
            ("1", "The pyramid is very old."),
            ("2", "The city has a new airport."),
            ("4", "Only English."),
        ],
    )
    _write(raw, "vi.test.tsv", [("2", "Thành phố có sân bay mới."), ("1", "Kim tự tháp rất cổ.")])
    _write(raw, "en.memory.tsv", [("8", "Students travel by train.")])
    _write(raw, "vi.memory.tsv", [("8", "Học sinh đi tàu hỏa.")])
    glossary = [
        GlossaryTerm(
            term_id="fleurs-vi-001",
            source_lang="en",
            target_lang="vi",
            domain="general",
            source_term="pyramid",
            target_term="kim tự tháp",
        )
    ]

    result = build_corpus(_manifest(), tmp_path, glossary)

    assert [i.id for i in result.items] == [
        "fleurs-test-s1-en-vi",
        "fleurs-test-s2-en-vi",
        "fleurs-test-s1-vi-en",
        "fleurs-test-s2-vi-en",
    ]
    assert all(i.context_before == "" for i in result.items)  # unrelated sentences
    assert {i.domain for i in result.items} == {"general"}
    assert result.items[0].reference == "Kim tự tháp rất cổ."
    assert result.items[0].expected_terms == ["fleurs-vi-001"]
    assert result.items[2].expected_terms == ["fleurs-vi-001~rev"]
    assert result.items[1].expected_terms == []
    test_report = result.documents[0]
    assert test_report.warnings == ["1 sentence ids only in the en file: 4"]
    assert [row["source_text"] for row in result.memory_rows] == ["Students travel by train."]
