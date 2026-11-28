"""Invariants of every published public test set (data/public/v*). Offline: files only."""

import hashlib
from pathlib import Path

import pytest

from parlance.config import PROJECT_ROOT
from parlance.corpus.manifest import load_manifest
from parlance.eval.dataset import label_problems, load_dataset
from parlance.eval.dataset_reviews import DATASET_REVIEWS
from parlance.glossary.importer import read_glossary_csv, reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import LangPair
from parlance.profiles import get_profile
from parlance.translation_memory.embedder import HashingEmbedder
from parlance.translation_memory.importer import read_memory_file, reverse_entries
from parlance.translation_memory.repository import InMemoryTranslationMemoryRepository

# One folder per dataset version: v0.1, v0.2, v0.3 (Thai, oic-insurance-acts), ja-v0.1 (Japanese),
# vi-v0.1 (Vietnamese, general domain), th-fleurs-v0.1 (Thai, general domain).
DATASETS = sorted(p.parent for p in (PROJECT_ROOT / "data" / "public").glob("*/test_set.jsonl"))


def test_published_versions_are_found() -> None:
    names = {d.name for d in DATASETS}
    assert {"v0.1", "v0.2", "v0.3", "ja-v0.1", "vi-v0.1", "th-fleurs-v0.1"} <= names


@pytest.fixture(scope="module", params=DATASETS, ids=[d.name for d in DATASETS])
def files(request: pytest.FixtureRequest) -> dict[str, Path]:
    dataset: Path = request.param
    return {
        "manifest": dataset / "sources.json",
        "test_set": dataset / "test_set.jsonl",
        "glossary": dataset / "glossary.csv",
        "memory": dataset / "translation_memory.csv",
    }


# Released versions are frozen: results citing them must stay reproducible. Hashes are of
# the committed (LF) bytes, so a CRLF checkout on Windows still matches.
FROZEN_SHA256 = {
    "v0.1": {
        "build_report.json": "6b2650a71414e2f899b50ce4dbc621c892995273bcf6f5ac9826edde38e8243b",
        "glossary.csv": "127637152b1ccdf219b165c42c0dc14a76f63ac8ec0d6d206c7bf9d6aee77a03",
        "README.md": "fc0265b4d160b7f5aaff5a4fc6c912a37c57fe91a732f9bbc2c5730fad0483d5",
        "sources.json": "a33f737238e7fe40bc4b23263c40d404c29304b24e55dce3227ba888795ab72b",
        "test_set.jsonl": "667fe01e6be63a2dff88968c04798df4f0641f5a41fb7d87cae8e5fa4cb37ba3",
        "translation_memory.csv": (
            "ca2f09cc2aaddbc8dfe21190f03a9f8e14b5f06fee93a85b7a48dcc714954772"
        ),
    },
}


@pytest.mark.parametrize("version", sorted(FROZEN_SHA256))
def test_released_versions_are_unchanged(version: str) -> None:
    folder = PROJECT_ROOT / "data" / "public" / version
    actual = {
        p.name: hashlib.sha256(p.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        for p in folder.iterdir()
        if p.is_file()
    }
    assert actual == FROZEN_SHA256[version]


def test_manifest_version_matches_the_folder(files: dict[str, Path]) -> None:
    manifest = load_manifest(files["manifest"])
    folder = files["manifest"].parent.name
    assert folder.endswith(f"v{manifest.version}"), folder


# Versions published before their review finished (Thai v0.1), keyed by dataset@version.
# Every other version is fully reviewed, or says in its manifest that it is not.
REVIEW_UNFINISHED = {"oic-insurance-acts@0.1"}


def _key(files: dict[str, Path]) -> str:
    manifest = load_manifest(files["manifest"])
    return f"{manifest.dataset}@{manifest.version}"


def test_items_are_public_both_directions_and_reviewed(files: dict[str, Path]) -> None:
    items = load_dataset(files["test_set"])
    assert {i.origin for i in items} == {"public"}
    manifest = load_manifest(files["manifest"])
    first, second = manifest.languages
    directions = (f"{first}->{second}", f"{second}->{first}")
    per_direction = {d: sum(1 for i in items if i.pair_label == d) for d in directions}
    assert min(per_direction.values()) >= 200, per_direction  # target documented in README
    review = manifest.review
    if _key(files) in REVIEW_UNFINISHED or (review and review.level == "unreviewed"):
        assert {i.review_status for i in items} <= {"pending", "approved", "fixed"}
    else:
        pending = [i.id for i in items if i.review_status not in ("approved", "fixed")]
        assert pending == [], pending[:5]
    manifest = load_manifest(files["manifest"])
    test_docs = {d.doc_id for d in manifest.documents_in("test")}
    assert {i.doc_id for i in items} <= test_docs
    assert len({i.id for i in items}) == len(items)


def test_review_in_manifest_matches_what_results_show(files: dict[str, Path]) -> None:
    """A stated review level is the one results pages and summaries show (never "native"
    unless the manifest says so)."""
    manifest = load_manifest(files["manifest"])
    known = DATASET_REVIEWS.get(_key(files))
    if manifest.review is None:
        assert known is None or known[0] != "native-reviewed"
        return
    assert known is not None, f"add {_key(files)} to eval.runs.DATASET_REVIEWS"
    assert known[0] == manifest.review.level


def test_every_expected_term_is_in_the_glossary(files: dict[str, Path]) -> None:
    items = load_dataset(files["test_set"])
    terms = read_glossary_csv(files["glossary"])
    assert label_problems(items, terms + reverse_terms(terms)) == []
    assert any(i.expected_terms for i in items)


def test_memory_comes_from_memory_documents_only_and_does_not_leak(
    files: dict[str, Path],
) -> None:
    entries = read_memory_file(files["memory"])
    assert entries
    assert {e.origin for e in entries} == {"public"}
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
    manifest = load_manifest(files["manifest"])
    first, second = manifest.languages
    pair = LangPair(
        source_lang=first,
        target_lang=second,
        source_locale=get_profile(first).default_locale,
        target_locale=get_profile(second).default_locale,
    )
    assert glossary.terms_for(pair, manifest.domain)
    entries = read_memory_file(files["memory"])
    memory = InMemoryTranslationMemoryRepository(
        HashingEmbedder(), entries + reverse_entries(entries)
    )
    assert memory.snapshot()["rows"] == 2 * len(entries)
