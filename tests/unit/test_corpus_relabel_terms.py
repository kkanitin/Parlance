"""Relabelling expected terms by the source-only rule (PAR-200) through the review path."""

import csv
from pathlib import Path

import pytest
from typer.testing import CliRunner

from parlance.cli import app
from parlance.corpus.build import TermLabeller, TermRule, build_corpus, write_test_set
from parlance.corpus.review import apply_review, read_sheet, write_relabel_sheet
from parlance.eval.dataset import EvalItem, load_dataset
from parlance.glossary.importer import REQUIRED_COLUMNS, reverse_terms
from tests.corpus_samples import EN_LINES, GLOSSARY, TH_LINES, manifest_for, reader

# Clause 3 and 4 (2) say "documents" in English, but the Thai reference has เอกสาร, not
# the glossary's เอกสารหลักฐาน: the build's rule leaves pub-003 out, the source rule keeps it.
GAINS_DOCUMENTS = {"doc-a-c03-en-th", "doc-a-c04-i02-en-th"}


def _items(tmp_path: Path) -> list[EvalItem]:
    return build_corpus(
        manifest_for({"doc-a": "test"}),
        tmp_path,
        GLOSSARY,
        reader({"doc-a_en.pdf": EN_LINES, "doc-a_th.pdf": TH_LINES}),
    ).items


def _labels(items: list[EvalItem], rule: TermRule) -> dict[str, list[str]]:
    labeller = TermLabeller(GLOSSARY, "insurance", rule)
    return {
        i.id: labeller.label(i.source_lang, i.target_lang, i.source, i.reference) for i in items
    }


def test_source_rule_labels_a_term_the_reference_does_not_use(tmp_path: Path) -> None:
    items = _items(tmp_path)
    by_id = {i.id: i for i in items}
    assert all("pub-003" not in by_id[i].expected_terms for i in GAINS_DOCUMENTS)

    labels = _labels(items, "source")

    assert labels["doc-a-c03-en-th"] == ["pub-002", "pub-001", "pub-003"]
    assert labels["doc-a-c04-i02-en-th"] == ["pub-001", "pub-003"]
    # Every other item keeps the labels the build gave it: the reference agreed there.
    changed = {i.id for i in items if labels[i.id] != i.expected_terms}
    assert changed == GAINS_DOCUMENTS


def test_source_and_reference_rule_is_the_build_rule(tmp_path: Path) -> None:
    items = _items(tmp_path)
    labels = _labels(items, "source-and-reference")
    assert all(labels[i.id] == i.expected_terms for i in items)


def test_relabel_sheet_imports_through_the_review_path(tmp_path: Path) -> None:
    items = _items(tmp_path)
    sheet = tmp_path / "relabel.csv"

    written = write_relabel_sheet(
        items,
        _labels(items, "source"),
        GLOSSARY + reverse_terms(GLOSSARY),
        sheet,
        reviewer="rule:source",
        rule="source",
    )

    assert written == len(GAINS_DOCUMENTS)
    with sheet.open(encoding="utf-8-sig") as handle:
        rows = {r["id"]: r for r in csv.DictReader(handle)}
    row = rows["doc-a-c04-i02-en-th"]
    assert (row["decision"], row["corrected_expected_terms"], row["reviewer"]) == (
        "fix",
        "pub-001|pub-003",
        "rule:source",
    )
    assert row["comment"] == "rule source: added pub-003"
    assert row["expected_terms_text"] == "insured → ผู้เอาประกันภัย; documents → เอกสารหลักฐาน"

    imported = apply_review(items, read_sheet(sheet))
    by_id = {i.id: i for i in imported.items}
    assert by_id["doc-a-c04-i02-en-th"].expected_terms == ["pub-001", "pub-003"]
    assert by_id["doc-a-c04-i02-en-th"].review_status == "fixed"
    assert imported.counts["unreviewed"] == len(items) - len(GAINS_DOCUMENTS)


def test_relabel_sheet_writes_a_dash_when_every_label_goes(tmp_path: Path) -> None:
    item = _items(tmp_path)[0].model_copy(update={"expected_terms": ["pub-001"]})
    sheet = tmp_path / "relabel.csv"
    write_relabel_sheet([item], {item.id: []}, GLOSSARY, sheet, reviewer="r", rule="source")
    (row,) = read_sheet(sheet)
    assert row.corrected_expected_terms == []


def test_relabel_terms_cli(tmp_path: Path) -> None:
    test_set = tmp_path / "test_set.jsonl"
    write_test_set(_items(tmp_path), test_set)
    glossary = tmp_path / "glossary.csv"
    with glossary.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(REQUIRED_COLUMNS)
        for t in GLOSSARY:
            row = (t.term_id, t.source_lang, t.target_lang, t.domain, t.source_term, t.target_term)
            writer.writerow([*row, "", ""])
    sheet = tmp_path / "relabel.csv"
    args = ["dataset", "relabel-terms", str(test_set), "--glossary-csv", str(glossary)]
    args += ["--out", str(sheet), "--reviewer", "rule:source"]

    result = CliRunner().invoke(app, args)

    assert result.exit_code == 0, result.output
    assert "Wrote 2 rows" in result.output
    assert {r.item_id for r in read_sheet(sheet)} == GAINS_DOCUMENTS
    # The test set itself is untouched until review-import.
    assert load_dataset(test_set) == _items(tmp_path)
    refused = CliRunner().invoke(app, args)
    assert refused.exit_code == 1
    assert "exists" in refused.output


@pytest.mark.parametrize("rule", ["reference", ""])
def test_relabel_terms_refuses_an_unknown_rule(tmp_path: Path, rule: str) -> None:
    test_set = tmp_path / "test_set.jsonl"
    write_test_set(_items(tmp_path), test_set)
    result = CliRunner().invoke(
        app,
        [
            *("dataset", "relabel-terms", str(test_set), "--glossary-csv", str(test_set)),
            *("--out", str(tmp_path / "x.csv"), "--reviewer", "r", "--rule", rule),
        ],
    )
    assert result.exit_code == 1
