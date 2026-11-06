from pathlib import Path

import pytest

from parlance.glossary.importer import (
    REVERSE_SUFFIX,
    GlossaryImportError,
    read_glossary_csv,
    reverse_terms,
)
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, LangPair

HEADER = "term_id,source_lang,target_lang,domain,source_term,target_term,forbidden_variants,notes\n"


def _write(tmp_path: Path, body: str, header: str = HEADER) -> Path:
    path = tmp_path / "g.csv"
    path.write_text(header + body, encoding="utf-8")
    return path


def test_fixture_glossary_has_15_synthetic_terms(glossary_terms: list[GlossaryTerm]) -> None:
    assert len(glossary_terms) == 15
    assert all("SYNTHETIC" in t.notes for t in glossary_terms)


def test_pipe_separated_forbidden_variants(glossary_terms: list[GlossaryTerm]) -> None:
    insured = next(t for t in glossary_terms if t.term_id == "ins-001")
    assert insured.forbidden_variants == ["ผู้ถูกประกัน", "ผู้ประกันตน"]
    assert insured.target_locale == "th-TH"
    assert insured.source_locale is None


def test_locale_columns_are_optional(tmp_path: Path) -> None:
    path = _write(tmp_path, "t1,EN,th,insurance,premium,เบี้ยประกันภัย,,\n")
    [term] = read_glossary_csv(path)
    assert term.source_lang == "en"
    assert term.source_locale is None
    assert term.forbidden_variants == []


def test_missing_column_is_reported(tmp_path: Path) -> None:
    path = _write(tmp_path, "", header="term_id,source_lang\n")
    with pytest.raises(GlossaryImportError, match="missing columns"):
        read_glossary_csv(path)


def test_duplicate_term_id_names_the_line(tmp_path: Path) -> None:
    body = "t1,en,th,insurance,a,ก,,\nt1,en,th,insurance,b,ข,,\n"
    with pytest.raises(GlossaryImportError, match=r":3: duplicate term_id t1"):
        read_glossary_csv(_write(tmp_path, body))


def test_reverse_terms_swap_direction_and_drop_forbidden(
    glossary_terms: list[GlossaryTerm],
) -> None:
    reverse = reverse_terms(glossary_terms)
    first = reverse[0]
    assert first.term_id == "ins-001" + REVERSE_SUFFIX
    assert (first.source_lang, first.target_lang) == ("th", "en")
    assert (first.source_term, first.target_term) == ("ผู้เอาประกันภัย", "insured")
    assert first.source_locale == "th-TH"
    assert first.forbidden_variants == []


def test_in_memory_repository_filters_by_pair_locale_and_domain(
    glossary_terms: list[GlossaryTerm], en_th: LangPair, th_en: LangPair
) -> None:
    repo = InMemoryGlossaryRepository(glossary_terms + reverse_terms(glossary_terms))
    assert len(repo.terms_for(en_th, "insurance")) == 15
    assert len(repo.terms_for(th_en, "insurance")) == 15
    assert repo.terms_for(en_th, "banking") == []
    other_locale = en_th.model_copy(update={"target_locale": "th-XX"})
    assert repo.terms_for(other_locale, "insurance") == []  # rows are pinned to th-TH
