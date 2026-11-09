"""Results tables as display strings: summary.md and the eval results page share them."""

import json
from pathlib import Path

from parlance.eval.report import (
    SummaryRow,
    contribution_table,
    markdown_table,
    render_summary,
    summary_table,
)
from parlance.eval.significance import Comparison

ROOT = Path(__file__).resolve().parents[2]
ABLATION = ROOT / "docs" / "results" / "2026-11-08-ablation-oic-v0.2"


def _load(run_dir: Path) -> tuple[dict[str, object], list[SummaryRow], list[Comparison]]:
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    rows = [SummaryRow.model_validate(r) for r in manifest["summary"]]
    data = json.loads((run_dir / "comparisons.json").read_text(encoding="utf-8"))
    comparisons = [Comparison.model_validate(c) for c in data["comparisons"]]
    return manifest, rows, comparisons


def test_committed_ablation_summary_is_reproduced_byte_for_byte() -> None:
    """The tables rebuilt from manifest.json and comparisons.json are the committed ones."""
    manifest, rows, comparisons = _load(ABLATION)
    expected = (ABLATION / "summary.md").read_text(encoding="utf-8")
    assert render_summary(rows, manifest, comparisons) == expected


def test_markdown_table_lines_appear_in_the_summary() -> None:
    manifest, rows, comparisons = _load(ABLATION)
    summary = render_summary(rows, manifest, comparisons)
    for line in markdown_table(summary_table(rows)):
        assert line in summary
    table, missing = contribution_table(rows, comparisons)
    assert missing == []
    for line in markdown_table(table):
        assert line in summary
