"""The committed glossary extraction measurement (PAR-70) matches a fresh offline run."""

import csv
from pathlib import Path

from parlance.glossary.extraction_eval import (
    LABELS_FILE,
    RESULTS_FILE,
    ExtractionResults,
    measure,
    render_tables,
)

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "docs" / "results" / "2026-11-25-glossary-extraction-public"


def _committed() -> ExtractionResults:
    return ExtractionResults.model_validate_json(
        (RESULTS / RESULTS_FILE).read_text(encoding="utf-8")
    )


def test_committed_results_match_a_fresh_run() -> None:
    fresh = measure(ROOT / "data" / "public", RESULTS / LABELS_FILE)
    assert fresh.model_dump() == _committed().model_dump()


def test_pair_counts_match_the_feasibility_check() -> None:
    # PAR-70's feasibility table: the same pairs, one direction, duplicates removed.
    counts = {(d.dataset, d.source_lang): d.pairs for d in _committed().directions}
    assert counts == {
        ("v0.2", "en"): 369,
        ("v0.2", "th"): 369,
        ("ja-v0.1", "en"): 694,
        ("vi-v0.1", "en"): 496,
        ("th-fleurs-v0.1", "en"): 497,
    }


def test_summary_shows_the_committed_tables_and_the_caveats() -> None:
    summary = (RESULTS / "summary.md").read_text(encoding="utf-8")
    assert render_tables(_committed()) in summary
    prose = " ".join(" ".join(line.removeprefix(">").split()) for line in summary.splitlines())
    assert "none is native-reviewed" in prose
    assert "by an LLM (Claude Opus 5.5), not a native speaker" in prose
    assert "v0.2 is not held out" in prose
    # No manifest.json: the eval results page would list the folder as an eval run.
    assert not (RESULTS / "manifest.json").exists()


def test_labels_name_an_llm_labeller() -> None:
    with (RESULTS / LABELS_FILE).open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 50
    assert {row["labelled_by"] for row in rows} == {
        "an LLM (Claude Opus 5.5), not a native speaker"
    }
