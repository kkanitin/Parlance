"""Intervals and p-values in summary.md, comparisons.json and the contribution table."""

import json
from pathlib import Path
from typing import Any

from parlance.eval.report import (
    CONTRIBUTION_TABLE,
    DIFFERENCE_TABLE,
    SummaryRow,
    comparison_requests,
    render_contributions,
    render_summary,
    summarize,
    write_run,
)
from parlance.eval.runner import ItemResult
from parlance.eval.significance import Comparison, ComparisonRequest, SignificanceConfig
from parlance.models import Mode
from parlance.pipeline.modes import LEAVE_ONE_OUT_MODES
from tests.unit.test_significance import REFERENCES, item, two_modes

MANIFEST: dict[str, Any] = {
    "started_at": "2026-11-07T00:00:00+00:00",
    "dataset": "set.jsonl",
    "dataset_sha256": "0" * 64,
    "items": 6,
    "origins": ["synthetic"],
    "llm_model": "fake/echo",
    "llm_temperature": 0.0,
    "prompt_template": "translate.v1@x",
    "git_sha": "abc",
}


def _comparison(table: str, mode: str, baseline: str, metric: str, **values: Any) -> Comparison:
    defaults: dict[str, Any] = {
        "pair": "en->th",
        "n_paired": 120,
        "delta": 1.8,
        "ci_low": 0.4,
        "ci_high": 3.1,
        "p_value": 0.004,
        "p_adjusted": 0.012,
        "significant": True,
    }
    return Comparison.model_validate(
        {
            "table": table,
            "mode": mode,
            "baseline": baseline,
            "metric": metric,
            **defaults,
            **values,
        }
    )


def _row(mode: str, **values: Any) -> SummaryRow:
    defaults: dict[str, Any] = {
        "pair": "en->th",
        "n": 120,
        "errors": 0,
        "chrf": 50.0,
        "term_accuracy": 0.5,
        "forbidden": 0,
        "memory_hit_rate": None,
        "comet": None,
        "avg_latency_ms": 1000.0,
        "cost_usd": 0.01,
    }
    return SummaryRow.model_validate({"mode": mode, **defaults, **values})


def test_difference_cells_show_interval_marker_and_p_value() -> None:
    rows = [_row("glossary"), _row("full", chrf=51.0)]
    comparisons = [
        _comparison(DIFFERENCE_TABLE, "full", "glossary", "chrf"),
        _comparison(
            DIFFERENCE_TABLE,
            "full",
            "glossary",
            "term_accuracy",
            delta=-4.0,
            ci_low=-12.0,
            ci_high=3.0,
            p_value=0.3,
            p_adjusted=0.6,
            significant=False,
            n_paired=40,
        ),
    ]
    summary = render_summary(rows, MANIFEST, comparisons)
    assert (
        "| Pair | Mode | Δ chrF | Δ Term acc. (pp) | TM hit rate | p chrF | p Term | Paired N |"
        in (summary)
    )
    # The paired delta (+1.8), not the unpaired row difference (+1.0), is shown.
    assert "| en->th | full | +1.8 [+0.4, +3.1] * | -4 [-12, +3] | – | 0.012 | 0.600 | 120 |" in (
        summary
    )
    assert "Holm correction" in summary
    assert "Small sample" in summary  # the term comparison has 40 paired items
    assert "smallest: 40" in summary
    assert "Synthetic smoke set" in summary  # disclaimer is kept


def test_no_small_sample_warning_from_fifty_items() -> None:
    rows = [_row("glossary"), _row("full")]
    comparisons = [_comparison(DIFFERENCE_TABLE, "full", "glossary", "chrf", n_paired=50)]
    assert "Small sample" not in render_summary(rows, MANIFEST, comparisons)


def test_tiny_p_values_render_as_less_than() -> None:
    rows = [_row("glossary"), _row("full")]
    comparisons = [_comparison(DIFFERENCE_TABLE, "full", "glossary", "chrf", p_adjusted=0.0001)]
    assert "| <0.001 | – | 120 |" in render_summary(rows, MANIFEST, comparisons)


def test_contribution_table_shows_intervals() -> None:
    rows = [_row(Mode.FULL.value)] + [_row(m.value) for m in LEAVE_ONE_OUT_MODES]
    comparisons = [
        _comparison(CONTRIBUTION_TABLE, "full", "full-minus-glossary", "chrf"),
        _comparison(
            CONTRIBUTION_TABLE,
            "full",
            "full-minus-glossary",
            "term_accuracy",
            delta=20.0,
            ci_low=10.0,
            ci_high=30.0,
        ),
    ]
    text = "\n".join(render_contributions(rows, comparisons))
    assert "| p chrF | p Term | Paired N |" in text
    assert (
        "| en->th | glossary | +1.8 [+0.4, +3.1] * | +20 [+10, +30] * | +0 | +0.0000 | +0 "
        "| 0 / 0 | 0.012 | 0.012 | 120 |"
    ) in text
    # A feature without comparisons keeps the unpaired delta and dashes.
    assert "| en->th | memory | +0.0 | +0 | +0 | +0.0000 | +0 | 0 / 0 | – | – | – |" in text


def test_comparison_requests_cover_both_tables() -> None:
    rows = [_row("glossary"), _row("plain"), _row("full"), _row("full-minus-memory")]
    assert comparison_requests(rows) == [
        ComparisonRequest(DIFFERENCE_TABLE, "en->th", "plain", "glossary"),
        ComparisonRequest(DIFFERENCE_TABLE, "en->th", "full", "glossary"),
        ComparisonRequest(DIFFERENCE_TABLE, "en->th", "full-minus-memory", "glossary"),
        ComparisonRequest(CONTRIBUTION_TABLE, "en->th", "full", "full-minus-memory"),
    ]


def _ablation_results() -> list[ItemResult]:
    results = two_modes()  # full and glossary, th->en
    results += [
        item(r.item_id, "full-minus-glossary", r.hypothesis, r.reference, hit=1, missed=1)
        for r in results
        if r.mode == "glossary"
    ]
    results[-1] = item("i5", "full-minus-glossary", None, REFERENCES[5])  # one error
    return results


def test_write_run_writes_comparisons_json(tmp_path: Path) -> None:
    config = SignificanceConfig(bootstrap_resamples=200, permutation_trials=500, seed=11)
    rows = write_run(tmp_path, _ablation_results(), MANIFEST, config)
    assert {r.mode for r in rows} == {"full", "glossary", "full-minus-glossary"}
    saved = json.loads((tmp_path / "comparisons.json").read_text(encoding="utf-8"))
    assert saved["significance"]["seed"] == 11
    assert saved["significance"]["permutation_trials"] == 500
    keys = {(c["table"], c["mode"], c["baseline"], c["metric"]) for c in saved["comparisons"]}
    assert ("contribution", "full", "full-minus-glossary", "chrf") in keys
    assert ("difference", "full", "glossary", "term_accuracy") in keys
    contribution = next(
        c for c in saved["comparisons"] if c["table"] == "contribution" and c["metric"] == "chrf"
    )
    assert contribution["n_paired"] == 5  # i5 errored on one side
    assert {"p_value", "p_adjusted", "significant", "ci_low", "ci_high"} <= contribution.keys()
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["significance"] == saved["significance"]
    summary = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert "| th->en | glossary | +" in summary  # contribution row with an interval
    assert "Small sample" in summary


def test_same_seed_gives_identical_outputs(tmp_path: Path) -> None:
    config = SignificanceConfig(bootstrap_resamples=200, permutation_trials=500)
    for name in ("a", "b"):
        write_run(tmp_path / name, _ablation_results(), MANIFEST, config)
    for output in ("comparisons.json", "summary.md"):
        first = (tmp_path / "a" / output).read_text(encoding="utf-8")
        assert first == (tmp_path / "b" / output).read_text(encoding="utf-8")


def test_summary_without_comparisons_is_unchanged() -> None:
    rows = summarize(two_modes())
    summary = render_summary(rows, MANIFEST)
    assert "p chrF" not in summary
    assert "Holm" not in summary
