"""Paired bootstrap intervals, randomization p-values and Holm correction."""

import json
import re
from pathlib import Path

import pytest
from sacrebleu.metrics.chrf import CHRF
from typer.testing import CliRunner

from parlance import cli
from parlance.eval.runner import ItemResult
from parlance.eval.significance import (
    ComparisonRequest,
    SignificanceConfig,
    chrf_from_statistics,
    chrf_statistics,
    compare,
    compare_all,
    holm,
    paired_results,
    score_intervals,
)
from parlance.models import TermReport, TranslationResult, Usage
from parlance.translation_metrics import chrf
from tests.fakes import FakeChatModel

ROOT = Path(__file__).resolve().parents[2]
SMOKE = ROOT / "tests" / "fixtures" / "smoke.jsonl"
GLOSSARY_CSV = ROOT / "data" / "glossary.csv"
FULL_VS_GLOSSARY = ComparisonRequest("difference", "th->en", "full", "glossary")

REFERENCES = [
    "The insured must pay the premium within thirty days.",
    "The policy covers accidental damage to the building.",
    "Claims must be filed with supporting documents.",
    "The deductible applies to each claim separately.",
    "Coverage ends when the policy is cancelled.",
    "The beneficiary receives the sum insured.",
]


def item(
    item_id: str,
    mode: str,
    hypothesis: str | None,
    reference: str,
    *,
    hit: int = 0,
    missed: int = 0,
    pair: str = "th->en",
) -> ItemResult:
    terms = TermReport(hit=[f"t{i}" for i in range(hit)], missed=[f"m{i}" for i in range(missed)])
    result = (
        None
        if hypothesis is None
        else TranslationResult(
            text=hypothesis,
            mode=mode,
            lang_pair=pair,
            domain="insurance",
            register_id=None,
            model="fake",
            prompt_version=None,
            latency_ms=1,
            usage=Usage(),
            segments=1,
            terms=terms,
        )
    )
    return ItemResult(
        item_id=item_id,
        mode=mode,
        pair=pair,
        doc_id="doc",
        origin="synthetic",
        source="src",
        reference=reference,
        hypothesis=hypothesis,
        expected_terms=terms,
        result=result,
        error=None if hypothesis is not None else "RuntimeError: boom",
    )


def two_modes(degrade: bool = True) -> list[ItemResult]:
    """`full` reproduces the references; `glossary` drops the last word of each."""
    results = [item(f"i{n}", "full", ref, ref, hit=2) for n, ref in enumerate(REFERENCES)]
    results += [
        item(f"i{n}", "glossary", ref.rsplit(" ", 1)[0] if degrade else ref, ref, hit=1, missed=1)
        for n, ref in enumerate(REFERENCES)
    ]
    return results


def test_summed_statistics_equal_corpus_chrf() -> None:
    hypotheses = [r.replace("the", "a") for r in REFERENCES]
    stats = chrf_statistics(hypotheses, REFERENCES)
    assert stats.shape[0] == len(REFERENCES)
    expected = CHRF().corpus_score(hypotheses, [REFERENCES]).score
    assert chrf_from_statistics(stats.sum(axis=0)) == pytest.approx(expected)
    assert chrf(hypotheses, REFERENCES) == pytest.approx(expected)


def test_delta_and_interval_for_a_clear_improvement() -> None:
    comparisons = compare(two_modes(), FULL_VS_GLOSSARY, SignificanceConfig())
    by_metric = {c.metric: c for c in comparisons}
    chrf_delta = by_metric["chrf"]
    assert chrf_delta.n_paired == len(REFERENCES)
    assert chrf_delta.delta > 0
    assert 0 < chrf_delta.ci_low <= chrf_delta.delta <= chrf_delta.ci_high
    terms = by_metric["term_accuracy"]
    assert terms.delta == pytest.approx(50.0)  # 100% vs 50%, in percentage points
    assert terms.ci_low == pytest.approx(50.0)
    assert terms.ci_high == pytest.approx(50.0)
    # Six items all favouring `full`: only the all-or-nothing swaps (2 of 64) tie.
    for c in comparisons:
        assert c.p_value < 0.05
        assert c.significant


def test_identical_outputs_give_zero_interval_and_p_one() -> None:
    comparisons = compare(two_modes(degrade=False), FULL_VS_GLOSSARY, SignificanceConfig())
    chrf_delta = next(c for c in comparisons if c.metric == "chrf")
    assert (chrf_delta.delta, chrf_delta.ci_low, chrf_delta.ci_high) == (0.0, 0.0, 0.0)
    assert chrf_delta.p_value == 1.0
    assert not chrf_delta.significant


def test_mixed_results_are_not_significant() -> None:
    results = two_modes()
    # `full` is worse on three items, so the gain is not consistent across items.
    for n in range(3):
        results[n] = item(f"i{n}", "full", "unrelated text", REFERENCES[n], hit=0, missed=2)
    terms = next(
        c
        for c in compare(results, FULL_VS_GLOSSARY, SignificanceConfig())
        if c.metric == "term_accuracy"
    )
    assert terms.delta == pytest.approx(0.0)
    assert terms.p_value == 1.0


def test_holm_adjustment_by_hand() -> None:
    assert holm([0.01, 0.04, 0.03]) == pytest.approx([0.03, 0.06, 0.06])
    assert holm([0.5, 0.9]) == pytest.approx([1.0, 1.0])
    assert holm([]) == []


def test_compare_all_corrects_within_a_table_only() -> None:
    results = two_modes()
    results += [
        item(r.item_id, "plain", r.hypothesis, r.reference, hit=1, missed=1) for r in results[6:]
    ]
    config = SignificanceConfig()
    requests = [
        FULL_VS_GLOSSARY,
        FULL_VS_GLOSSARY._replace(mode="plain"),
        ComparisonRequest("contribution", "th->en", "full", "glossary"),
    ]
    comparisons = compare_all(results, requests, config)
    chrf_rows = [c for c in comparisons if c.metric == "chrf"]
    difference_full, difference_plain, contribution = chrf_rows
    raw = compare(results, FULL_VS_GLOSSARY, config)[0].p_value
    assert difference_full.p_value == raw
    assert difference_full.p_adjusted == pytest.approx(min(1.0, 2 * raw))  # two in the family
    assert difference_plain.p_adjusted == 1.0
    assert contribution.p_adjusted == raw  # alone in its table
    assert all(c.significant == (c.p_adjusted < config.alpha) for c in comparisons)


def test_only_items_both_modes_translated_are_paired() -> None:
    results = two_modes()
    results[0] = item("i0", "full", None, REFERENCES[0])  # full failed on i0
    results[-1] = item("i5", "glossary", None, REFERENCES[5])  # glossary failed on i5
    results.append(item("i9", "full", "extra", "extra"))  # no glossary counterpart
    pairs = paired_results(results, "th->en", "full", "glossary")
    assert [m.item_id for m, _ in pairs] == ["i1", "i2", "i3", "i4"]
    assert {c.n_paired for c in compare(results, FULL_VS_GLOSSARY, SignificanceConfig())} == {4}


def test_term_accuracy_skipped_without_labelled_terms() -> None:
    results = [item("i0", "full", "a", "a"), item("i0", "glossary", "b", "a")]
    assert [c.metric for c in compare(results, FULL_VS_GLOSSARY, SignificanceConfig())] == ["chrf"]


def test_nothing_to_pair_gives_no_comparisons() -> None:
    assert (
        compare(two_modes(), FULL_VS_GLOSSARY._replace(pair="en->th"), SignificanceConfig()) == []
    )


def test_same_seed_is_reproducible_and_seed_matters() -> None:
    results = two_modes()
    results[1] = item("i1", "full", "completely different words", REFERENCES[1], hit=0, missed=2)

    def run(seed: int) -> list[object]:
        return [
            c.model_dump()
            for c in compare(results, FULL_VS_GLOSSARY, SignificanceConfig(seed=seed))
        ]

    assert run(7) == run(7)
    assert run(7) != run(8)


def test_resample_count_is_validated() -> None:
    with pytest.raises(ValueError, match="bootstrap_resamples"):
        SignificanceConfig(bootstrap_resamples=0)
    with pytest.raises(ValueError, match="permutation_trials"):
        SignificanceConfig(permutation_trials=0)
    manifest = SignificanceConfig(bootstrap_resamples=200, seed=3).to_manifest()
    assert manifest["bootstrap_resamples"] == 200
    assert manifest["seed"] == 3
    assert manifest["correction"].startswith("Holm")


def test_eval_cli_records_significance_settings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("parlance.pipeline.factory.LiteLLMChatModel", lambda **_: FakeChatModel())
    args = ["eval", "--set", str(SMOKE), "--modes", "plain", "--glossary-csv", str(GLOSSARY_CSV)]
    args += ["--limit", "1", "--bootstrap-resamples", "250", "--permutation-trials", "300"]
    args += ["--seed", "42", "--out", str(tmp_path)]
    result = CliRunner().invoke(cli.app, args)
    assert result.exit_code == 0, result.output
    [run_dir] = tmp_path.iterdir()
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["significance"]["bootstrap_resamples"] == 250
    assert manifest["significance"]["permutation_trials"] == 300
    assert manifest["significance"]["seed"] == 42
    assert manifest["significance"]["confidence"] == 0.95
    comparisons = json.loads((run_dir / "comparisons.json").read_text(encoding="utf-8"))
    assert {s["metric"] for s in comparisons["scores"]} >= {"chrf"}
    assert "## Scores with 95% intervals" in (run_dir / "summary.md").read_text(encoding="utf-8")


def test_eval_cli_rejects_zero_resamples() -> None:
    args = ["eval", "--set", str(SMOKE), "--modes", "plain", "--bootstrap-resamples", "0"]
    result = CliRunner().invoke(cli.app, [*args, "--glossary-csv", str(GLOSSARY_CSV)])
    assert result.exit_code == 2
    assert "bootstrap_resamples" in re.sub(r"\x1b\[[0-9;]*m", "", result.output)


def test_score_intervals_bracket_each_modes_corpus_score() -> None:
    results = two_modes()
    results.append(item("i9", "full", None, REFERENCES[0]))  # an error is not scored
    config = SignificanceConfig(bootstrap_resamples=200)
    scores = {(s.mode, s.metric): s for s in score_intervals(results, config)}

    full, glossary = scores[("full", "chrf")], scores[("glossary", "chrf")]
    assert full.n == glossary.n == len(REFERENCES)
    assert full.score == pytest.approx(100.0)
    assert full.ci_low == full.ci_high == pytest.approx(100.0)
    hypotheses = [r.rsplit(" ", 1)[0] for r in REFERENCES]
    assert glossary.score == pytest.approx(CHRF().corpus_score(hypotheses, [REFERENCES]).score)
    assert glossary.ci_low <= glossary.score <= glossary.ci_high
    assert glossary.ci_low < glossary.ci_high

    term = scores[("glossary", "term_accuracy")]
    assert term.score == pytest.approx(50.0)
    assert term.ci_low == term.ci_high == pytest.approx(50.0)
    assert score_intervals(results, config) == score_intervals(results, config)  # seeded


def test_score_intervals_skip_term_accuracy_without_labelled_terms() -> None:
    results = [item(f"i{n}", "plain", ref, ref) for n, ref in enumerate(REFERENCES)]
    scores = score_intervals(results, SignificanceConfig(bootstrap_resamples=50))
    assert [(s.mode, s.metric) for s in scores] == [("plain", "chrf")]
