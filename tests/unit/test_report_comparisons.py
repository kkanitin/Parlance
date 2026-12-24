"""PAR-168: a paired comparison of any two variants, and what the refine pass did."""

import json
import re
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
import typer
from typer.testing import CliRunner

from parlance import cli
from parlance.eval.cli import _compare_pairs
from parlance.eval.report import render_summary, write_run
from parlance.eval.runner import ItemResult
from parlance.eval.runs import RunStore
from parlance.eval.significance import SignificanceConfig
from parlance.eval.tables import (
    COMPARISON_TABLE,
    comparison_requests,
    comparison_table,
    refine_counts,
    summarize,
)
from parlance.models import (
    Mode,
    MqmError,
    RefineReport,
    ReviewSummary,
    SegmentSignals,
    Usage,
)
from parlance.pipeline.modes import FEATURES, feature_variant, mode_variant, parse_mode_variant
from parlance.pipeline.runner import CRITIQUE_CALL_FAILED_WARNING
from tests.fakes import FakeChatModel
from tests.unit.test_refine_pipeline import _pipeline as refine_pipeline
from tests.unit.test_refine_pipeline import _request as refine_request
from tests.unit.test_report_significance import MANIFEST
from tests.unit.test_significance import REFERENCES, item, two_modes

ROOT = Path(__file__).resolve().parents[2]
SMOKE = ROOT / "tests" / "fixtures" / "smoke.jsonl"
GLOSSARY_CSV = ROOT / "data" / "glossary.csv"
CONFIG = SignificanceConfig(bootstrap_resamples=200, permutation_trials=500, seed=11)
REFINED = "llm[glossary+refine]"


def _priced(results: list[ItemResult], mode: str, cost: float, segments: int) -> None:
    """Give every successful ``mode`` item a cost, a latency and a segment count."""
    for r in results:
        if r.mode == mode and r.result is not None:
            r.result.usage = Usage(cost_usd=cost)
            r.result.latency_ms = 100 * segments
            r.result.segments = segments


def test_no_pairs_means_no_comparison_table_or_json_entries(tmp_path: Path) -> None:
    results = two_modes()
    rows = write_run(tmp_path, results, dict(MANIFEST), CONFIG)
    summary = (tmp_path / "summary.md").read_text(encoding="utf-8")
    comparisons = json.loads((tmp_path / "comparisons.json").read_text(encoding="utf-8"))
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert "## Comparisons" not in summary
    assert "## Refine pass" not in summary
    assert all(c["table"] != COMPARISON_TABLE for c in comparisons["comparisons"])
    assert "refine_counts" not in manifest
    assert comparison_table(rows, []) is None


def test_requested_pair_gets_a_comparison_table_with_cost_and_latency_per_segment(
    tmp_path: Path,
) -> None:
    results = two_modes()
    _priced(results, "full", cost=0.004, segments=2)
    _priced(results, "glossary", cost=0.001, segments=2)
    manifest = {**MANIFEST, "compare": [["full", "glossary"]]}
    write_run(tmp_path, results, manifest, CONFIG)

    comparisons = json.loads((tmp_path / "comparisons.json").read_text(encoding="utf-8"))
    ours = [c for c in comparisons["comparisons"] if c["table"] == COMPARISON_TABLE]
    assert {(c["mode"], c["baseline"], c["metric"]) for c in ours} == {
        ("full", "glossary", "chrf"),
        ("full", "glossary", "term_accuracy"),
    }
    summary = (tmp_path / "summary.md").read_text(encoding="utf-8")
    assert "## Comparisons (variant minus `vs`)" in summary
    [line] = [x for x in summary.splitlines() if x.startswith("| th->en | full | glossary |")]
    cells = [c.strip() for c in line.strip("|").split("|")]
    # (0.004 - 0.001) / 2 segments, and (200 - 200) ms over 2 segments
    assert cells[6:9] == ["+0.00150", "+0", "0 / 0"]
    assert cells[3].startswith("+")  # full reproduces the references: chrF goes up
    assert cells[-1] == str(len(REFERENCES))


def test_comparison_holm_family_is_the_comparison_table_alone() -> None:
    results = two_modes()
    results += [item(f"i{n}", "plain", ref, ref) for n, ref in enumerate(REFERENCES)]
    rows = summarize(results)
    requests = comparison_requests(rows, [("full", "glossary"), ("plain", "glossary")])
    ours = [r for r in requests if r.table == COMPARISON_TABLE]
    assert [(r.mode, r.baseline) for r in ours] == [("full", "glossary"), ("plain", "glossary")]
    # the glossary difference table compares the same modes under its own name
    assert any(r.table == "difference" and r.mode == "full" for r in requests)


def test_a_pair_missing_from_a_language_pair_is_left_out() -> None:
    results = two_modes()
    results += [item("j0", "full", "x", "x", pair="en->th")]
    rows = summarize(results)
    table = comparison_table(rows, [("full", "glossary")])
    assert table is not None
    assert [row[0] for row in table.rows] == ["th->en"]


def test_old_manifest_rows_without_segments_render_a_dash() -> None:
    results = two_modes()
    rows = summarize(results)
    for row in rows:
        row.segments = None  # as read from a manifest written before PAR-168
    table = comparison_table(rows, [("full", "glossary")])
    assert table is not None
    assert table.rows[0][6:8] == ["–", "–"]


def _variants() -> list[Any]:
    full = mode_variant(Mode.FULL)
    full_refine = feature_variant([*FEATURES[Mode.FULL].enabled, "refine"])
    on_model = parse_mode_variant("glossary@ollama_chat/qwen3:8b")
    return [full, full_refine, mode_variant(Mode.GLOSSARY), on_model]


def test_each_refine_variant_is_compared_with_the_same_features_without_refine() -> None:
    variants = _variants()
    assert _compare_pairs([], variants) == [(variants[1].label, "full")]


def _naturalize_variants() -> list[Any]:
    base = [*FEATURES[Mode.FULL].enabled, "stable_prefix"]
    return [
        feature_variant(base),
        feature_variant([*base, "naturalize"]),
        feature_variant([*base, "naturalize", "language_pack"]),
    ]


def test_naturalize_and_language_pack_variants_are_compared_one_pass_at_a_time() -> None:
    base, natural, packed = (v.label for v in _naturalize_variants())
    # PAR-221's ablation: 2 against 1 and 3 against 2, never 3 against 1 by default
    assert _compare_pairs([], _naturalize_variants()) == [(natural, base), (packed, natural)]


def test_a_locale_formatting_variant_is_compared_with_the_same_features_without_it() -> None:
    [_, _, packed] = _naturalize_variants()
    formatted = feature_variant([*packed.features.enabled, "locale_formatting"])
    assert _compare_pairs([], [*_naturalize_variants(), formatted])[-1] == (
        formatted.label,
        packed.label,
    )


def test_each_genre_flag_is_compared_with_the_same_features_without_it() -> None:
    base, natural, _ = _naturalize_variants()
    translate = feature_variant([*base.features.enabled, "genre_conventions"])
    rewrite = feature_variant([*natural.features.enabled, "genre_rewrite"])
    # The genre rewrite against naturalize, never against no naturalize by default.
    assert _compare_pairs([], [base, translate, rewrite]) == [(translate.label, base.label)]
    assert (rewrite.label, natural.label) in _compare_pairs([], [base, natural, rewrite])


def test_a_language_pack_variant_is_not_paired_with_a_set_that_cannot_exist() -> None:
    # without the naturalize variant, the pack variant has nothing to pair with: dropping
    # naturalize alone would leave language_pack without naturalize, which is refused
    base, _, packed = _naturalize_variants()
    assert _compare_pairs([], [base, packed]) == []


def test_naturalize_pairs_stay_on_the_same_model() -> None:
    base = [*FEATURES[Mode.FULL].enabled]
    on_model = replace(feature_variant([*base, "naturalize"]), model="ollama_chat/qwen3:8b")
    assert _compare_pairs([], [feature_variant(base), on_model]) == []


def test_compare_accepts_labels_modes_feature_sets_and_colons_in_model_names() -> None:
    variants = _variants()
    model = "glossary@ollama_chat/qwen3:8b"
    assert _compare_pairs([f"{model}:glossary"], variants)[0] == (model, "glossary")
    assert _compare_pairs([f"glossary:{model}"], variants)[0] == ("glossary", model)
    full_refine = variants[1].label
    spec = ",".join([*FEATURES[Mode.FULL].enabled, "refine"])
    pairs = _compare_pairs([f"{spec}:glossary"], variants)
    assert pairs == [(full_refine, "glossary"), (full_refine, "full")]  # requested, then default
    # a requested pair that is also a default one is listed once
    assert _compare_pairs([f"{full_refine}:full"], variants) == [(full_refine, "full")]


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("full:plain", "does not name two variants"),
        ("full", "does not name two variants"),
        ("full:full", "with itself"),
    ],
)
def test_compare_rejects_pairs_the_run_cannot_make(value: str, message: str) -> None:
    with pytest.raises(typer.BadParameter, match=message):
        _compare_pairs([value], _variants())


def _refined_item(
    item_id: str,
    *,
    critique: list[list[MqmError] | None],
    refined: int,
    flagged: int,
    draft_flagged: int | None,
    warnings: list[str] | None = None,
) -> ItemResult:
    result = item(item_id, REFINED, "ok", "ok")
    assert result.result is not None
    translation = result.result
    translation.segments = len(critique)
    translation.segment_signals = [
        SegmentSignals(index=i, source="s", critique=errors) for i, errors in enumerate(critique)
    ]
    translation.review = ReviewSummary(flagged=flagged, total=len(critique), threshold=0.6)
    translation.warnings = warnings or []
    translation.refine = RefineReport(
        scope="all" if draft_flagged is None else "needs_review",
        min_severity="minor",
        critic="mqm-critic:fake critique.v1@x",
        refine_template="refine.v1@x",
        draft="draft",
        critiqued=sum(errors is not None for errors in critique),
        refined=refined,
        draft_flagged=draft_flagged,
    )
    return result


TERM_MAJOR = MqmError(span="a", category="terminology", severity="major")
FLUENCY_MINOR = MqmError(span="b", category="fluency", severity="minor")


def test_refine_counts_add_up_annotations_changes_fallbacks_and_flags() -> None:
    results = [
        _refined_item(
            "i0",
            critique=[[TERM_MAJOR, FLUENCY_MINOR], []],
            refined=1,
            flagged=0,
            draft_flagged=2,
        ),
        _refined_item(
            "i1",
            critique=[None],
            refined=0,
            flagged=1,
            draft_flagged=1,
            warnings=[CRITIQUE_CALL_FAILED_WARNING.format(error="RuntimeError")],
        ),
        item("i0", "glossary", "ok", "ok"),  # single-pass: no refine report, not counted
    ]
    [counts] = refine_counts(results)
    assert (counts.mode, counts.items, counts.segments, counts.critiqued) == (REFINED, 2, 3, 2)
    assert counts.annotations_by_category == {
        "accuracy": 0,
        "terminology": 1,
        "fluency": 1,
        "style": 0,
    }
    assert counts.annotations_by_severity == {"minor": 1, "major": 1, "critical": 0}
    assert (counts.refined, counts.fallbacks) == (1, 1)
    assert (counts.draft_flagged, counts.flagged) == (3, 1)


def test_refine_table_renders_from_the_manifest_alone(tmp_path: Path) -> None:
    results = [
        _refined_item("i0", critique=[[TERM_MAJOR], []], refined=1, flagged=0, draft_flagged=None)
    ]
    write_run(tmp_path, results, dict(MANIFEST), CONFIG)
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    [stored] = manifest["refine_counts"]
    assert stored["refined"] == 1
    rows = summarize(results)
    summary = render_summary(rows, manifest)  # nothing but the manifest's refine block
    written = (tmp_path / "summary.md").read_text(encoding="utf-8")
    section = summary[summary.index("## Refine pass") :]
    assert written[written.index("## Refine pass") :].startswith(section.split("\n\n## ")[0])
    [line] = [x for x in section.splitlines() if x.startswith(f"| th->en | {REFINED} |")]
    cells = [c.strip() for c in line.strip("|").split("|")]
    assert cells[2:] == ["1", "2", "2", "0 / 1 / 0 / 0", "0 / 1 / 0", "1 (50%)", "0", "– → 0 (0%)"]


def test_results_page_shows_the_comparison_and_refine_tables(tmp_path: Path) -> None:
    results = two_modes()
    results += [
        _refined_item("r0", critique=[[TERM_MAJOR]], refined=1, flagged=0, draft_flagged=None)
    ]
    run_dir = tmp_path / "runs" / "20261126T000000Z"
    write_run(run_dir, results, {**MANIFEST, "compare": [["full", "glossary"]]}, CONFIG)
    store = RunStore({"runs": tmp_path / "runs"})
    detail = store.get_run("runs/20261126T000000Z")
    tables = {t.key: t for t in detail.tables}
    assert tables[COMPARISON_TABLE].table.rows[0][:3] == ["th->en", "full", "glossary"]
    assert tables["refine"].table.rows[0][1] == REFINED
    assert not any(t.title.startswith("Comparison: ") for t in detail.tables)


def _plain(text: str) -> str:
    return re.sub(r"\x1b\[[0-9;]*m", "", text)


def test_eval_cli_compares_a_refine_variant_with_its_single_pass_set(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def chat_model(**kwargs: Any) -> FakeChatModel:
        chat = FakeChatModel()
        chat.name = kwargs["model"]
        return chat

    monkeypatch.setattr("parlance.pipeline.factory.LiteLLMChatModel", chat_model)
    args = ["eval", "--set", str(SMOKE), "--glossary-csv", str(GLOSSARY_CSV), "--limit", "3"]
    args += ["--features", "glossary", "--features", "glossary,refine"]
    args += ["--compare", "llm[glossary]:llm[glossary+refine]", "--out", str(tmp_path)]
    result = CliRunner().invoke(cli.app, [*args, "--bootstrap-resamples", "100"])
    assert result.exit_code == 0, result.output
    [run_dir] = tmp_path.iterdir()
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["compare"] == [
        ["llm[glossary]", REFINED],  # requested
        [REFINED, "llm[glossary]"],  # the refine default
    ]
    assert manifest["refine_counts"]
    summary = (run_dir / "summary.md").read_text(encoding="utf-8")
    assert "## Comparisons (variant minus `vs`)" in summary
    assert "## Refine pass" in summary

    bad = CliRunner().invoke(cli.app, [*args[:-2], "--compare", "plain:full"])
    assert bad.exit_code == 2
    assert "does not name two variants" in _plain(bad.output)


def test_the_runner_records_the_drafts_needs_review_count_only_when_it_decides_the_draft() -> None:
    pipeline = refine_pipeline()
    gated = pipeline.translate(refine_request(["glossary", "refine"], refine_scope="needs_review"))
    everything = pipeline.translate(refine_request(["glossary", "refine"], refine_scope="all"))
    assert gated.refine is not None
    assert gated.refine.draft_flagged == gated.refine.critiqued == 1  # the missed term
    assert everything.refine is not None
    assert everything.refine.draft_flagged is None
