"""The committed fact check measurement (PAR-159) matches a fresh offline run."""

import csv
from pathlib import Path

from parlance.fact_check.measurement import (
    LABELLED_BY,
    LABELS_FILE,
    RESULTS_FILE,
    FactCheckResults,
    catch_within_target,
    false_positives_within_target,
    measure,
    render_tables,
)

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "docs" / "results" / "2026-11-25-fact-check-public"


def _committed() -> FactCheckResults:
    return FactCheckResults.model_validate_json(
        (RESULTS / RESULTS_FILE).read_text(encoding="utf-8")
    )


def test_committed_results_match_a_fresh_run() -> None:
    fresh = measure(ROOT / "data" / "public", RESULTS / LABELS_FILE)
    assert fresh.model_dump() == _committed().model_dump()


def test_every_public_test_set_and_direction_is_measured() -> None:
    directions = {(d.dataset, d.source_lang, d.target_lang) for d in _committed().directions}
    assert directions == {
        ("v0.1", "en", "th"),
        ("v0.1", "th", "en"),
        ("v0.2", "en", "th"),
        ("v0.2", "th", "en"),
        ("ja-v0.1", "en", "ja"),
        ("ja-v0.1", "ja", "en"),
        ("vi-v0.1", "en", "vi"),
        ("vi-v0.1", "vi", "en"),
        ("th-fleurs-v0.1", "en", "th"),
        ("th-fleurs-v0.1", "th", "en"),
    }


def test_summary_shows_the_committed_tables_and_the_caveats() -> None:
    results = _committed()
    summary = (RESULTS / "summary.md").read_text(encoding="utf-8")
    assert render_tables(results) in summary
    prose = " ".join(" ".join(line.removeprefix(">").split()) for line in summary.splitlines())
    assert "LLM-reviewed, not native" in prose
    assert "are **unreviewed**" in prose
    assert "by an LLM (Claude Opus 5.5), not a native speaker" in prose
    assert "none of the sets is held out" in prose
    assert false_positives_within_target(results)
    assert catch_within_target(results)
    assert "Both targets are met" in prose
    # No manifest.json: the eval results page would list the folder as an eval run.
    assert not (RESULTS / "manifest.json").exists()


def test_labels_name_an_llm_labeller() -> None:
    with (RESULTS / LABELS_FILE).open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == len(_committed().flagged)
    assert {row["labelled_by"] for row in rows} == {LABELLED_BY}
    assert all(row["note"] for row in rows)
