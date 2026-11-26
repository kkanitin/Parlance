"""Fact check measurement: seeded errors, labels and the eval-facts command (PAR-159)."""

import csv
import json
import random
from pathlib import Path

import pytest
from typer.testing import CliRunner

from parlance import cli
from parlance.fact_check import check_facts
from parlance.fact_check.measurement import (
    LABELLED_BY,
    REASON_SEPARATOR,
    ErrorKind,
    FactCheckResults,
    Item,
    LabelError,
    measure,
    render_tables,
    seed_error,
)
from parlance.profiles import get_profile

DATASET = "tiny"
PASSING = Item(
    id="a-en-th",
    source_lang="en",
    target_lang="th",
    source="Section 12 A fine not exceeding 100,000 baht.",
    reference="มาตรา ๑๒ ปรับไม่เกิน ๑๐๐,๐๐๐ บาท",
)
FLAGGED = Item(
    id="b-en-th",
    source_lang="en",
    target_lang="th",
    source="Section 7",
    reference="มาตรา ๘",
)
FLAGGED_REASONS = REASON_SEPARATOR.join(
    [
        "7 is in the source but not in the translation",
        "8 is in the translation but not in the source",
    ]
)


def _ok(item: Item, reference: str) -> bool:
    source, target = get_profile(item.source_lang), get_profile(item.target_lang)
    return check_facts(item.source, reference, source, target).ok


def _seed(item: Item, kind: ErrorKind) -> str | None:
    seeded = seed_error(item, kind, random.Random(0))  # noqa: S311
    return None if seeded is None else seeded[0]


# --- seeded errors ---------------------------------------------------------------------


def test_wrong_digit_changes_one_digit_in_its_own_script() -> None:
    assert _ok(PASSING, PASSING.reference)
    changed = _seed(PASSING, "wrong-digit")
    assert changed is not None
    differences = [(a, b) for a, b in zip(PASSING.reference, changed, strict=True) if a != b]
    assert len(differences) == 1
    before, after = differences[0]
    assert "๐" <= before <= "๙"
    assert "๐" <= after <= "๙"
    assert not _ok(PASSING, changed)


def test_buddhist_era_year_becomes_the_common_era_year_with_its_marker_kept() -> None:
    item = Item(
        id="act",
        source_lang="en",
        target_lang="th",
        source='This Act is called the "Life Insurance Act, B.E. 2535 (1992)."',
        reference="พระราชบัญญัตินี้เรียกว่า “พระราชบัญญัติประกันชีวิต พ.ศ. ๒๕๓๕”",
    )
    assert _ok(item, item.reference)
    changed = _seed(item, "be-year-unconverted")
    assert changed == "พระราชบัญญัตินี้เรียกว่า “พระราชบัญญัติประกันชีวิต พ.ศ. ๑๙๙๒”"
    assert not _ok(item, changed)


def test_buddhist_era_year_in_a_date_is_caught_by_the_calendar_rule() -> None:
    item = Item(
        id="date",
        source_lang="en",
        target_lang="th",
        source="on 14 April 1967",
        reference="เมื่อวันที่ ๑๔ เมษายน ๒๕๑๐",
    )
    changed = _seed(item, "be-year-unconverted")
    assert changed == "เมื่อวันที่ ๑๔ เมษายน ๑๙๖๗"
    report = check_facts(item.source, changed, get_profile("en"), get_profile("th"))
    assert [issue.kind for issue in report.issues] == ["calendar"]


def test_buddhist_era_year_needs_a_thai_reference() -> None:
    item = Item(
        id="th-en",
        source_lang="th",
        target_lang="en",
        source="พ.ศ. ๒๕๓๕",
        reference="B.E. 2535 (1992)",
    )
    assert _seed(item, "be-year-unconverted") is None


def test_dropped_amount_cuts_the_amount() -> None:
    changed = _seed(PASSING, "dropped-amount")
    assert changed is not None
    assert "๑๐๐,๐๐๐" not in changed
    assert "มาตรา ๑๒" in changed
    assert not _ok(PASSING, changed)
    assert _seed(FLAGGED, "dropped-amount") is None


# --- measure ---------------------------------------------------------------------------


def _write_set(root: Path, items: list[Item]) -> None:
    folder = root / DATASET
    folder.mkdir(parents=True)
    lines = [json.dumps(item.model_dump(), ensure_ascii=False) for item in items]
    (folder / "test_set.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")


def _write_labels(path: Path, rows: list[dict[str, str]]) -> Path:
    fields = ["dataset", "item_id", "reasons", "label", "labelled_by", "note"]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    return path


def _label(**changes: str) -> dict[str, str]:
    row = {
        "dataset": DATASET,
        "item_id": FLAGGED.id,
        "reasons": FLAGGED_REASONS,
        "label": "reference-error",
        "labelled_by": LABELLED_BY,
        "note": "section number changed",
    }
    return row | changes


def _measure(tmp_path: Path, labels: list[dict[str, str]]) -> FactCheckResults:
    _write_set(tmp_path / "data", [PASSING, FLAGGED])
    path = _write_labels(tmp_path / "labels.csv", labels)
    return measure(tmp_path / "data", path, datasets=(DATASET,))


def test_measure_counts_flags_by_label_and_seeds_only_passing_items(tmp_path: Path) -> None:
    results = _measure(tmp_path, [_label()])
    [direction] = results.directions
    assert (direction.items, direction.flagged, direction.reference_errors) == (2, 1, 1)
    assert direction.false_positives == 0
    assert direction.false_positive_issues == {}
    [flagged] = results.flagged
    assert flagged.item_id == FLAGGED.id
    assert flagged.issue_kinds == ["missing", "extra"]
    seeded = {s.error_kind: s for s in results.seeded}
    assert (seeded["wrong-digit"].eligible, seeded["wrong-digit"].caught) == (1, 1)
    assert seeded["be-year-unconverted"].eligible == 0
    tables = render_tables(results)
    assert "| tiny | en→th | 2 | 2 | 1 | 0/2 (0.0%) | 1 |" in tables
    assert "| tiny | 1/1 (100.0%) | n/a | 1/1 (100.0%) |" in tables


def test_measure_counts_false_positive_issues(tmp_path: Path) -> None:
    results = _measure(tmp_path, [_label(label="false-positive")])
    assert results.directions[0].false_positive_issues == {"extra": 1, "missing": 1}
    assert "**not met**" in render_tables(results)  # 1 of 2 items is 50%


@pytest.mark.parametrize(
    ("labels", "message"),
    [
        ([], "has no label"),
        ([_label(reasons="old reasons")], "not the current ones"),
        ([_label(), _label(item_id="a-en-th")], "not flagged"),
        ([_label(labelled_by="a native speaker")], "labelled_by"),
        ([_label(label="maybe")], "unknown label"),
        ([_label(), _label()], "labelled twice"),
    ],
)
def test_labels_must_match_the_flags(
    tmp_path: Path, labels: list[dict[str, str]], message: str
) -> None:
    with pytest.raises(LabelError, match=message):
        _measure(tmp_path, labels)


def test_eval_facts_command_writes_results(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("parlance.fact_check.measurement.DATASETS", (DATASET,))
    _write_set(tmp_path / "data", [PASSING, FLAGGED])
    labels = _write_labels(tmp_path / "labels.csv", [_label()])
    out = tmp_path / "out"
    args = ["eval-facts", "--out", str(out), "--labels", str(labels)]
    result = CliRunner().invoke(cli.app, [*args, "--data-root", str(tmp_path / "data")])
    assert result.exit_code == 0, result.output
    assert "| tiny | en→th |" in result.output
    written = FactCheckResults.model_validate_json((out / "results.json").read_text("utf-8"))
    assert written.flagged[0].label == "reference-error"


def test_eval_facts_command_fails_on_stale_labels(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("parlance.fact_check.measurement.DATASETS", (DATASET,))
    _write_set(tmp_path / "data", [PASSING, FLAGGED])
    labels = _write_labels(tmp_path / "labels.csv", [])
    args = ["eval-facts", "--out", str(tmp_path / "out"), "--labels", str(labels)]
    result = CliRunner().invoke(cli.app, [*args, "--data-root", str(tmp_path / "data")])
    assert result.exit_code == 1
    assert "has no label" in result.output
    assert not (tmp_path / "out").exists()
