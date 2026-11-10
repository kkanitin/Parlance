"""Needs-review flagging in eval (PAR-67): flag rate vs bad items caught per threshold."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from parlance.cli import app
from parlance.eval.flagging import (
    SIGNALS,
    SIGNALS_AND_QUALITY,
    flagging_rows,
    held_out_rows,
    quality_coverage,
    render_flagging,
)
from parlance.eval.report import write_run
from parlance.eval.runner import ItemResult
from parlance.models import SegmentSignals, TermReport, TranslationResult, Usage

GOOD = "The insured must pay the premium within thirty days."
WRONG = "Something else entirely about a cat."


def _item(
    item_id: str,
    hypothesis: str | None = GOOD,
    *,
    quality: float | None = None,
    memory: float | None = None,
    segment_missed: list[str] | None = None,
    expected_missed: list[str] | None = None,
    mode: str = "full",
    with_signals: bool = True,
) -> ItemResult:
    signal = SegmentSignals(
        index=0,
        source="s",
        translation=hypothesis,
        terms=TermReport(missed=segment_missed or []),
        quality_score=quality,
        memory_best_score=memory,
    )
    result = (
        None
        if hypothesis is None
        else TranslationResult(
            text=hypothesis,
            mode=mode,
            lang_pair="en-GB->th-TH",
            domain="insurance",
            register_id=None,
            model="fake",
            prompt_version=None,
            latency_ms=1,
            usage=Usage(),
            segments=1,
            terms=TermReport(missed=segment_missed or []),
            segment_signals=[signal] if with_signals else [],
        )
    )
    return ItemResult(
        item_id=item_id,
        mode=mode,
        pair="en->th",
        doc_id="d",
        origin="public",
        source="s",
        reference=GOOD,
        hypothesis=hypothesis,
        expected_terms=TermReport(missed=expected_missed or []),
        result=result,
        error=None if hypothesis is not None else "ModelCallError: boom",
    )


RESULTS = [
    _item("good-judged", quality=0.95),  # good; QE clears it
    _item("good-memory", memory=0.97),  # good; a near-verbatim memory match clears it
    _item("bad-chrf", WRONG, quality=0.3),  # chrF-bad; only the QE catches it
    _item("bad-chrf-fooled", WRONG, quality=0.9),  # chrF-bad; the QE misses it
    _item("bad-term", segment_missed=["ins-1"], expected_missed=["ins-1"], quality=0.99),
    _item("errored", None),
    _item("old", with_signals=False),
]


def _row(config: str, threshold: float):  # type: ignore[no-untyped-def]
    [row] = [
        r
        for r in flagging_rows(RESULTS, [threshold])
        if r.config == config and r.threshold == threshold
    ]
    return row


def test_items_without_signals_or_output_are_left_out() -> None:
    assert _row(SIGNALS, 0.7).items == 5


def test_signals_only_flags_every_item_without_a_signal() -> None:
    row = _row(SIGNALS, 0.7)
    # Only the memory match clears an item: 4 of 5 flagged, every bad item caught.
    assert (row.flagged, row.bad, row.caught) == (4, 3, 3)
    assert (row.bad_chrf, row.caught_chrf, row.bad_term, row.caught_term) == (2, 2, 1, 1)
    assert row.flag_rate == pytest.approx(0.8)
    assert row.missed_share == 0.0


def test_quality_estimate_lowers_the_review_rate_and_may_miss() -> None:
    row = _row(SIGNALS_AND_QUALITY, 0.7)
    # Flagged: bad-chrf (0.3) and bad-term (hard rule); bad-chrf-fooled slips through.
    assert (row.flagged, row.caught, row.caught_chrf, row.caught_term) == (2, 2, 1, 1)
    assert row.recall == pytest.approx(2 / 3)
    assert row.recall_chrf == 0.5
    assert row.missed_share == pytest.approx(1 / 3)  # 1 bad among 3 unflagged


def test_higher_threshold_flags_more() -> None:
    # 0.95: the fooled item (0.9) is flagged too; good-judged sits at the threshold.
    assert _row(SIGNALS_AND_QUALITY, 0.95).flagged == 3
    assert _row(SIGNALS_AND_QUALITY, 0.96).flagged == 4
    assert _row(SIGNALS_AND_QUALITY, 0.5).flagged == 2


def test_quality_configuration_only_when_the_run_has_estimates() -> None:
    plain = [_item("a"), _item("b", WRONG)]
    assert {r.config for r in flagging_rows(plain)} == {SIGNALS}


def test_rows_are_per_mode() -> None:
    results = [_item("a", mode="full"), _item("a", mode="glossary")]
    assert [r.mode for r in flagging_rows(results, [0.7])] == ["full", "glossary"]


def test_rows_are_per_pair_then_all_pairs() -> None:
    reverse = _item("r", WRONG).model_copy(update={"pair": "th->en"})
    rows = flagging_rows([_item("a"), reverse], [0.7])
    assert [(r.pair, r.items, r.bad) for r in rows] == [
        ("en->th", 1, 0),
        ("th->en", 1, 1),
        ("all", 2, 1),
    ]


def test_quality_coverage_counts_scored_segments() -> None:
    [coverage] = quality_coverage(RESULTS)
    assert (coverage.mode, coverage.scored, coverage.segments) == ("full", 4, 5)
    assert quality_coverage([_item("a")]) == []  # no estimate at all: no line
    text = "\n".join(render_flagging(flagging_rows(RESULTS, [0.7]), coverage=[coverage]))
    assert "Quality estimate present for 4 of 5 translated segments in `full`" in text


def test_bad_chrf_cut_off_is_configurable() -> None:
    [row] = flagging_rows([_item("x", WRONG)], [0.7], bad_chrf_below=0.0)
    assert row.bad == 0


def test_held_out_picks_the_cheapest_threshold_that_reaches_the_target() -> None:
    tune = {"good-judged", "bad-chrf", "bad-term"}
    rows = held_out_rows(RESULTS, tune, [0.5, 0.7, 0.95], target_recall=1.0)
    quality = next(r for r in rows if r.config == SIGNALS_AND_QUALITY)
    assert quality.threshold == 0.5  # catches both tuning bad items, flags the fewest
    assert quality.tune is not None and quality.tune.flagged == 2
    assert quality.test is not None and quality.test.items == 2  # good-memory, fooled
    assert (quality.test.bad, quality.test.caught) == (1, 0)
    unreachable = held_out_rows(RESULTS, {"good-judged"}, [0.5], target_recall=1.0)
    assert all(r.threshold is None for r in unreachable)  # no bad item to catch


def test_render_is_empty_without_rows_and_states_the_definition() -> None:
    assert render_flagging([]) == []
    text = "\n".join(render_flagging(flagging_rows(RESULTS, [0.7])))
    assert "## Needs-review flagging" in text
    row = (
        "| full | en->th | signals | 0.70 | 4/5 (80%) | 3/3 (100%) | 2/2 (100%) | 1/1 (100%) | 0% |"
    )
    assert row in text
    assert "sentence chrF below 60" in text


def test_write_run_adds_the_section_and_manifest_rows(tmp_path: Path) -> None:
    manifest = {
        "started_at": "2026-11-10T00:00:00+00:00",
        "dataset": "x.jsonl",
        "dataset_sha256": "0" * 64,
        "items": 5,
        "origins": ["public"],
        "llm_model": "fake",
        "llm_temperature": 0.0,
        "prompt_template": None,
        "git_sha": None,
    }
    write_run(tmp_path, RESULTS, manifest)
    assert "## Needs-review flagging" in (tmp_path / "summary.md").read_text(encoding="utf-8")
    stored = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert stored["flagging"]["bad_chrf_below"] == 60.0
    assert len(stored["flagging"]["rows"]) == 12  # 2 configurations x 6 thresholds


def test_cli_recomputes_from_results_and_writes_files(tmp_path: Path) -> None:
    run = tmp_path / "run"
    run.mkdir()
    (run / "results.jsonl").write_text(
        "".join(r.model_dump_json() + "\n" for r in RESULTS), encoding="utf-8"
    )
    tune_set = tmp_path / "tune.jsonl"
    tune_set.write_text(
        json.dumps(
            {
                "id": "bad-chrf",
                "source_lang": "en",
                "target_lang": "th",
                "domain": "insurance",
                "doc_id": "d",
                "source": "s",
                "reference": GOOD,
                "origin": "public",
            }
        )
        + "\n",
        encoding="utf-8",
    )
    out = CliRunner().invoke(
        app,
        ["eval-flagging", str(run), "--thresholds", "0.5,0.7", "--tune-set", str(tune_set)],
    )
    assert out.exit_code == 0, out.output
    assert "Threshold chosen on tuning items" in (run / "flagging.md").read_text(encoding="utf-8")
    saved = json.loads((run / "flagging.json").read_text(encoding="utf-8"))
    assert saved["thresholds"] == [0.5, 0.7] and len(saved["held_out"]) == 2


def test_cli_refuses_a_run_without_signals(tmp_path: Path) -> None:
    (tmp_path / "results.jsonl").write_text(
        _item("old", with_signals=False).model_dump_json() + "\n", encoding="utf-8"
    )
    out = CliRunner().invoke(app, ["eval-flagging", str(tmp_path)])
    assert out.exit_code == 1
    assert "no item has segment signals" in out.output
