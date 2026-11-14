"""Native-speaker review round trip and reviewer agreement."""

import csv
from collections import Counter
from pathlib import Path

import pytest
from typer.testing import CliRunner

from parlance.cli import app
from parlance.corpus.build import build_corpus, reviewed_item_ids, write_test_set
from parlance.corpus.manifest import save_manifest
from parlance.corpus.review import (
    ReviewSheetError,
    agreement,
    apply_review,
    export_sheet,
    read_sheet,
    sample_items,
)
from parlance.eval.dataset import EvalItem
from tests.corpus_samples import EN_LINES, GLOSSARY, TH_LINES, manifest_for, reader

# --- review -------------------------------------------------------------------


def _write_sheet(path: Path, rows: list[dict[str, str]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=[
                "id",
                "decision",
                "corrected_reference",
                "corrected_expected_terms",
                "reviewer",
            ],
        )
        writer.writeheader()
        writer.writerows(rows)


def test_review_export_import_round_trip(tmp_path: Path) -> None:
    result = build_corpus(
        manifest_for({"doc-a": "test"}),
        tmp_path,
        GLOSSARY,
        reader({"doc-a_en.pdf": EN_LINES, "doc-a_th.pdf": TH_LINES}),
    )
    export_sheet(result.items, GLOSSARY, tmp_path / "export.csv")
    with (tmp_path / "export.csv").open(encoding="utf-8-sig") as handle:
        exported = list(csv.DictReader(handle))
    row = next(r for r in exported if r["id"] == "doc-a-c03-en-th")
    assert row["expected_terms_text"] == "insurer → ผู้รับประกันภัย; insured → ผู้เอาประกันภัย"
    assert row["decision"] == ""

    _write_sheet(
        tmp_path / "filled.csv",
        [
            {"id": "doc-a-c01-en-th", "decision": "accept", "reviewer": "r1"},
            {"id": "doc-a-c02-en-th", "decision": "reject", "reviewer": "r1"},
            {
                "id": "doc-a-c03-en-th",
                "decision": "fix",
                "corrected_reference": "แก้ไข  แล้ว",
                "corrected_expected_terms": "pub-001",
                "reviewer": "r1",
            },
            {"id": "doc-a-c03-th-en", "decision": "fix", "corrected_expected_terms": "-"},
        ],
    )
    imported = apply_review(result.items, read_sheet(tmp_path / "filled.csv"))
    by_id = {i.id: i for i in imported.items}
    assert imported.rejected == ["doc-a-c02-en-th"]
    assert "doc-a-c02-en-th" not in by_id
    assert by_id["doc-a-c01-en-th"].review_status == "approved"
    fixed = by_id["doc-a-c03-en-th"]
    assert (fixed.review_status, fixed.reference, fixed.expected_terms) == (
        "fixed",
        "แก้ไข แล้ว",
        ["pub-001"],
    )
    assert by_id["doc-a-c03-th-en"].expected_terms == []
    assert by_id["doc-a-c04-i01-en-th"].review_status == "pending"
    assert imported.counts["unreviewed"] == len(result.items) - 4


def test_review_export_shows_context_before(tmp_path: Path) -> None:
    # List items are only meaningful with their governing provision; reviewers must see it.
    item = _items({"doc-a": 1})[0].model_copy(
        update={"context_before": "No person shall, except the following persons:"}
    )
    export_sheet([item], [], tmp_path / "export.csv")
    with (tmp_path / "export.csv").open(encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        row = next(reader)
    assert reader.fieldnames is not None
    assert reader.fieldnames.index("context_before") < reader.fieldnames.index("source")
    assert row["context_before"] == "No person shall, except the following persons:"


def test_review_sheet_rejects_bad_decisions(tmp_path: Path) -> None:
    _write_sheet(tmp_path / "bad.csv", [{"id": "x", "decision": "maybe"}])
    with pytest.raises(ReviewSheetError, match="decision must be one of"):
        read_sheet(tmp_path / "bad.csv")
    _write_sheet(tmp_path / "empty_fix.csv", [{"id": "x", "decision": "fix"}])
    with pytest.raises(ReviewSheetError, match="needs a corrected"):
        read_sheet(tmp_path / "empty_fix.csv")


def test_agreement_kappa(tmp_path: Path) -> None:
    decisions_a = ["accept", "accept", "accept", "reject", "fix", "accept"]
    decisions_b = ["accept", "accept", "fix", "reject", "fix", ""]
    for name, decisions in (("a.csv", decisions_a), ("b.csv", decisions_b)):
        rows = [
            {"id": str(i), "decision": d, "corrected_reference": "แก้" if d == "fix" else ""}
            for i, d in enumerate(decisions)
        ]
        _write_sheet(tmp_path / name, rows)
    result = agreement(read_sheet(tmp_path / "a.csv"), read_sheet(tmp_path / "b.csv"))
    assert result.items == 5
    assert result.percent == pytest.approx(0.8)
    # observed 0.8; expected (3*2 + 1*2 + 1*1) / 25 = 0.36 -> kappa = 0.44 / 0.64
    assert result.kappa == pytest.approx(0.6875)


def _items(doc_sizes: dict[str, int]) -> list[EvalItem]:
    items = []
    for doc_id, count in doc_sizes.items():
        for n in range(count):
            for source_lang, target_lang in (("en", "th"), ("th", "en")):
                items.append(
                    EvalItem(
                        id=f"{doc_id}-s{n:02d}-{source_lang}-{target_lang}",
                        source_lang=source_lang,
                        target_lang=target_lang,
                        domain="insurance",
                        doc_id=doc_id,
                        source="s",
                        reference="r",
                        origin="public",
                        review_status="pending",
                    )
                )
    return items


def test_sample_is_seeded_stratified_and_keeps_order() -> None:
    items = _items({"doc-a": 30, "doc-b": 10})  # 80 items: 4 strata of 30/30/10/10
    sample = sample_items(items, 20, seed=7)
    assert len(sample) == 20
    assert [i.id for i in sample] == [i.id for i in items if i in sample]  # test-set order
    assert sample_items(items, 20, seed=7) == sample
    assert sample_items(items, 20, seed=8) != sample
    # One per stratum, then the other 16 in proportion to the 29/29/9/9 items left
    # (6.1/6.1/1.9/1.9 -> largest remainder gives 6/6/2/2).
    assert Counter((i.pair_label, i.doc_id) for i in sample) == {
        ("en->th", "doc-a"): 7,
        ("th->en", "doc-a"): 7,
        ("en->th", "doc-b"): 3,
        ("th->en", "doc-b"): 3,
    }


def test_sample_covers_every_stratum_even_when_small() -> None:
    items = _items({"doc-a": 50, "doc-b": 1})  # doc-b strata hold 1 item each
    sample = sample_items(items, 10, seed=1)
    assert len(sample) == 10
    assert {(i.pair_label, i.doc_id) for i in sample} == {
        ("en->th", "doc-a"),
        ("th->en", "doc-a"),
        ("en->th", "doc-b"),
        ("th->en", "doc-b"),
    }


def test_sample_rejects_impossible_sizes() -> None:
    items = _items({"doc-a": 2})
    with pytest.raises(ValueError, match="sample size"):
        sample_items(items, 5, seed=1)
    with pytest.raises(ValueError, match="sample size"):
        sample_items(items, 1, seed=1)  # fewer than the 2 strata


def test_review_export_sample_option(tmp_path: Path) -> None:
    items = _items({"doc-a": 10})
    write_test_set(items, tmp_path / "test_set.jsonl")
    (tmp_path / "glossary.csv").write_text(
        "term_id,source_lang,target_lang,domain,source_term,target_term,forbidden_variants,notes\n"
        "g-1,en,th,insurance,insured,ผู้เอาประกันภัย,,\n",
        encoding="utf-8",
    )
    args = [
        "dataset",
        "review-export",
        str(tmp_path / "test_set.jsonl"),
        "--glossary-csv",
        str(tmp_path / "glossary.csv"),
        "--sample",
        "6",
        "--seed",
        "3",
    ]
    first = CliRunner().invoke(app, [*args, "--out", str(tmp_path / "b1.csv")])
    assert first.exit_code == 0, first.output
    assert "6 rows" in first.output
    assert "seed 3" in first.output
    second = CliRunner().invoke(app, [*args, "--out", str(tmp_path / "b2.csv")])
    assert second.exit_code == 0, second.output
    rows = read_sheet(tmp_path / "b1.csv")
    assert len(rows) == 6
    assert [r.item_id for r in rows] == [r.item_id for r in read_sheet(tmp_path / "b2.csv")]


def test_rebuild_refuses_to_discard_review_decisions(tmp_path: Path) -> None:
    result = build_corpus(
        manifest_for({"doc-a": "test"}),
        tmp_path,
        GLOSSARY,
        reader({"doc-a_en.pdf": EN_LINES, "doc-a_th.pdf": TH_LINES}),
    )
    test_set = tmp_path / "test_set.jsonl"
    write_test_set(result.items, test_set)
    assert reviewed_item_ids(test_set) == []
    approved = [result.items[0].model_copy(update={"review_status": "approved"})]
    write_test_set(approved + result.items[1:], test_set)
    assert reviewed_item_ids(test_set) == [result.items[0].id]

    save_manifest(manifest_for({"doc-a": "test"}), tmp_path / "sources.json")
    outcome = CliRunner().invoke(app, ["dataset", "build", str(tmp_path / "sources.json")])
    assert outcome.exit_code == 1
    assert "1 reviewed items" in outcome.output
    assert reviewed_item_ids(test_set) == [result.items[0].id]  # left untouched
