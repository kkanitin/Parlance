"""Invariants of the published public test set (data/public/v0.1). Offline: files only."""

from pathlib import Path

import pytest

from parlance.config import PROJECT_ROOT
from parlance.corpus.manifest import load_manifest
from parlance.eval.dataset import label_problems, load_dataset
from parlance.glossary.importer import read_glossary_csv, reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import LangPair
from parlance.profiles import get_profile
from parlance.translation_memory.embedder import HashingEmbedder
from parlance.translation_memory.importer import read_memory_file, reverse_entries
from parlance.translation_memory.repository import InMemoryTranslationMemoryRepository

DATASET = PROJECT_ROOT / "data" / "public" / "v0.1"


@pytest.fixture(scope="module")
def files() -> dict[str, Path]:
    return {
        "manifest": DATASET / "sources.json",
        "test_set": DATASET / "test_set.jsonl",
        "glossary": DATASET / "glossary.csv",
        "memory": DATASET / "translation_memory.csv",
    }


def test_items_are_public_both_directions_and_pending_review(files: dict[str, Path]) -> None:
    items = load_dataset(files["test_set"])
    assert {i.origin for i in items} == {"public"}
    per_direction = {d: sum(1 for i in items if i.pair_label == d) for d in ("en->th", "th->en")}
    assert min(per_direction.values()) >= 200, per_direction  # target documented in README
    assert {i.review_status for i in items} <= {"pending", "approved", "fixed"}
    manifest = load_manifest(files["manifest"])
    test_docs = {d.doc_id for d in manifest.documents_in("test")}
    assert {i.doc_id for i in items} <= test_docs


def test_every_expected_term_is_in_the_glossary(files: dict[str, Path]) -> None:
    items = load_dataset(files["test_set"])
    terms = read_glossary_csv(files["glossary"])
    assert label_problems(items, terms + reverse_terms(terms)) == []
    assert any(i.expected_terms for i in items)


def test_memory_comes_from_memory_documents_only_and_does_not_leak(
    files: dict[str, Path],
) -> None:
    entries = read_memory_file(files["memory"])
    assert entries and {e.origin for e in entries} == {"public"}
    items = load_dataset(files["test_set"])
    # LEAKAGE_RULE: no memory text (either side, either direction) inside a test text.
    for entry in entries + reverse_entries(entries):
        source, target = get_profile(entry.source_lang), get_profile(entry.target_lang)
        entry_source = source.normalize(entry.source_text)
        entry_target = target.normalize(entry.target_text)
        for item in items:
            if item.source_lang == entry.source_lang:
                assert entry_source not in source.normalize(item.source), item.id
            if item.target_lang == entry.target_lang:
                assert entry_target not in target.normalize(item.reference), item.id


def test_files_load_into_the_in_memory_back_ends(files: dict[str, Path]) -> None:
    terms = read_glossary_csv(files["glossary"])
    glossary = InMemoryGlossaryRepository(terms + reverse_terms(terms))
    pair = LangPair(
        source_lang="en", target_lang="th", source_locale="en-GB", target_locale="th-TH"
    )
    assert glossary.terms_for(pair, "insurance")
    entries = read_memory_file(files["memory"])
    memory = InMemoryTranslationMemoryRepository(
        HashingEmbedder(), entries + reverse_entries(entries)
    )
    assert memory.snapshot()["rows"] == 2 * len(entries)
