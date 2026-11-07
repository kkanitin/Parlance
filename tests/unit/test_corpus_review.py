"""Native-speaker review round trip and reviewer agreement."""

import csv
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
)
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
    assert imported.rejected == ["doc-a-c02-en-th"] and "doc-a-c02-en-th" not in by_id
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
