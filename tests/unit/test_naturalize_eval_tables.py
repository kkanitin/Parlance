"""PAR-220: what the naturalize pass did in an eval run, and its stage in the speed tables."""

import json
from pathlib import Path
from typing import Any, get_args

import pytest
from typer.testing import CliRunner

from parlance import cli
from parlance.eval.experiments import SPEED_FIELDS, ExperimentSpeed
from parlance.eval.report import render_summary, write_run
from parlance.eval.runner import ItemResult
from parlance.eval.runs import RunStore
from parlance.eval.significance import SignificanceConfig
from parlance.eval.speed import DOCUMENT_CONTEXT_STAGE, STAGE_ORDER, SpeedRow, stage_table
from parlance.eval.tables import naturalize_counts, naturalize_table, summarize
from parlance.models import NaturalizeReport, NaturalizeSegment, StageName, Usage
from parlance.naturalize.meaning import MEANING_CHECK_FAILED_WARNING
from parlance.naturalize.rewriter import NATURALIZE_FAILED_WARNING
from tests.fakes import FakeChatModel
from tests.unit.test_report_significance import MANIFEST
from tests.unit.test_significance import item, two_modes

ROOT = Path(__file__).resolve().parents[2]
SMOKE = ROOT / "tests" / "fixtures" / "smoke.jsonl"
GLOSSARY_CSV = ROOT / "data" / "glossary.csv"
CONFIG = SignificanceConfig(bootstrap_resamples=200, permutation_trials=500, seed=11)
NATURAL = "llm[glossary+naturalize]"
SECTION = "## Naturalize pass"


def _naturalized_item(
    item_id: str,
    *,
    segments: int,
    accepted: int,
    rejected: list[list[str]],
    cost: float | None = 0.001,
    pair: str = "th->en",
    sent: int | None = None,
) -> ItemResult:
    """An item whose naturalize pass rewrote ``accepted + len(rejected)`` segments.

    Each entry of ``rejected`` is one refused rewrite's reasons.
    """
    result = item(item_id, NATURAL, "ok", "ok", pair=pair)
    assert result.result is not None
    rewritten = accepted + len(rejected)
    reasons: dict[str, int] = {}
    for names in rejected:
        for name in names:
            reasons[name] = reasons.get(name, 0) + 1
    result.result.segments = segments
    result.result.naturalize = NaturalizeReport(
        template="naturalize.v1@x",
        draft="draft",
        sent=segments if sent is None else sent,
        rewritten=rewritten,
        accepted=accepted,
        rejected=len(rejected),
        rejection_reasons=reasons,
        segments=[NaturalizeSegment(index=i, accepted=True) for i in range(accepted)]
        + [
            NaturalizeSegment(index=accepted + i, accepted=False, reasons=sorted(names))
            for i, names in enumerate(rejected)
        ],
        usage=Usage(input_tokens=10, output_tokens=5, cost_usd=cost),
    )
    return result


HEADER = [
    "Pair",
    "Variant",
    "Items",
    "Segments",
    "Sent",
    "Rewritten",
    "Accepted",
    "Rejected",
    "Acceptance rate",
    "Rejection reasons",
    "Fallbacks",
    "Rewrite cost (USD)",
    "Meaning-checked",
    "Meaning-check cost (USD)",
]


def test_no_naturalize_report_means_no_section_and_no_manifest_entry(tmp_path: Path) -> None:
    results = two_modes()
    assert naturalize_counts(results) == []
    assert naturalize_table([]) is None
    write_run(tmp_path, results, dict(MANIFEST), CONFIG)
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert "naturalize_counts" not in manifest
    assert SECTION not in (tmp_path / "summary.md").read_text(encoding="utf-8")


def test_counts_sum_the_acceptance_and_the_rejection_reasons_over_items() -> None:
    results = [
        _naturalized_item("i0", segments=5, accepted=3, rejected=[["facts"], ["facts", "terms"]]),
        _naturalized_item(
            "i1", segments=4, accepted=1, rejected=[["facts"], ["forbidden"], ["omission", "terms"]]
        ),
        item("i0", "glossary", "ok", "ok"),  # no naturalize report: not counted
    ]
    [counts] = naturalize_counts(results)
    assert (counts.mode, counts.items, counts.segments, counts.sent) == (NATURAL, 2, 9, 9)
    assert (counts.rewritten, counts.accepted, counts.rejected) == (9, 4, 5)
    assert counts.rejection_reasons == {"facts": 3, "forbidden": 1, "omission": 1, "terms": 2}
    assert counts.cost_usd == pytest.approx(0.002)
    table = naturalize_table([counts])
    assert table is not None
    assert table.header == HEADER
    cells = dict(zip(HEADER, table.rows[0], strict=True))
    assert cells["Acceptance rate"] == "44%"  # 4 of 9 rewrites kept
    # most frequent first, then by name
    assert cells["Rejection reasons"] == "facts 3, terms 2, forbidden 1, omission 1"
    assert cells["Rewrite cost (USD)"] == "0.0020"


def test_nothing_rewritten_shows_a_dash_not_a_rate() -> None:
    results = [_naturalized_item("i0", segments=2, accepted=0, rejected=[])]
    [counts] = naturalize_counts(results)
    table = naturalize_table([counts])
    assert table is not None
    cells = dict(zip(HEADER, table.rows[0], strict=True))
    assert (cells["Sent"], cells["Rewritten"]) == ("2", "0")
    assert cells["Acceptance rate"] == "–"
    assert cells["Rejection reasons"] == "–"


def test_each_direction_gets_its_own_row() -> None:
    results = [
        _naturalized_item("i0", segments=2, accepted=2, rejected=[], pair="th->en"),
        _naturalized_item("j0", segments=2, accepted=0, rejected=[["omission"]], pair="en->th"),
    ]
    counts = naturalize_counts(results)
    assert [(c.pair, c.mode) for c in counts] == [("en->th", NATURAL), ("th->en", NATURAL)]
    table = naturalize_table(counts)
    assert table is not None
    by_pair = {row[0]: dict(zip(HEADER, row, strict=True)) for row in table.rows}
    assert by_pair["th->en"]["Acceptance rate"] == "100%"
    assert by_pair["en->th"]["Acceptance rate"] == "0%"
    assert by_pair["en->th"]["Rejection reasons"] == "omission 1"


def test_the_cost_is_unknown_when_only_some_rewrite_calls_had_a_price() -> None:
    priced = _naturalized_item("i0", segments=1, accepted=1, rejected=[], cost=0.002)
    unpriced = _naturalized_item("i1", segments=1, accepted=1, rejected=[], cost=None)
    nothing_sent = _naturalized_item("i2", segments=1, accepted=0, rejected=[], sent=0)
    assert nothing_sent.result is not None
    assert nothing_sent.result.naturalize is not None
    nothing_sent.result.naturalize.usage = Usage()  # no call made: neither priced nor not

    def cost_cell(results: list[ItemResult]) -> str:
        table = naturalize_table(naturalize_counts(results))
        assert table is not None
        return dict(zip(HEADER, table.rows[0], strict=True))["Rewrite cost (USD)"]

    assert cost_cell([priced, nothing_sent]) == "0.0020"
    assert cost_cell([priced, unpriced]) == "unknown"
    assert cost_cell([unpriced]) == "not priced"
    assert cost_cell([nothing_sent]) == "–"


def test_the_meaning_check_is_counted_apart_from_the_rewrite() -> None:
    checked = _naturalized_item("i0", segments=3, accepted=1, rejected=[["meaning:added"]])
    unchecked = _naturalized_item("i1", segments=1, accepted=0, rejected=[["terms"]])
    assert checked.result is not None
    assert checked.result.naturalize is not None
    report = checked.result.naturalize
    report.meaning_check = "meaning_check.v1@x"
    report.meaning_checked = 2
    report.meaning_usage = Usage(input_tokens=40, output_tokens=8, cost_usd=0.004)
    [counts] = naturalize_counts([checked, unchecked])
    assert counts.meaning_checked == 2
    assert counts.meaning_cost_usd == pytest.approx(0.004)
    assert counts.cost_usd == pytest.approx(0.002)  # the rewrite calls only
    table = naturalize_table([counts])
    assert table is not None
    cells = dict(zip(HEADER, table.rows[0], strict=True))
    assert (cells["Meaning-checked"], cells["Meaning-check cost (USD)"]) == ("2", "0.0040")
    assert cells["Rejection reasons"] == "meaning:added 1, terms 1"


def test_a_failed_meaning_check_counts_as_a_fallback() -> None:
    result = _naturalized_item("i0", segments=1, accepted=0, rejected=[["meaning_check_error"]])
    assert result.result is not None
    result.result.warnings.append(MEANING_CHECK_FAILED_WARNING.format(error="ValueError"))
    [counts] = naturalize_counts([result])
    assert counts.fallbacks == 1
    assert counts.meaning_cost_usd is None


def test_summary_and_results_page_render_the_section_from_the_manifest(tmp_path: Path) -> None:
    results = two_modes()
    results += [_naturalized_item("n0", segments=3, accepted=1, rejected=[["facts"], ["terms"]])]
    run_dir = tmp_path / "runs" / "20261220T000000Z"
    write_run(run_dir, results, dict(MANIFEST), CONFIG)
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    [stored] = manifest["naturalize_counts"]
    assert stored["rejection_reasons"] == {"facts": 1, "terms": 1}

    written = (run_dir / "summary.md").read_text(encoding="utf-8")
    rendered = render_summary(summarize(results), manifest)  # nothing but the manifest
    assert SECTION in written
    section = rendered[rendered.index(SECTION) :].split("\n\n## ")[0]
    assert written[written.index(SECTION) :].startswith(section)
    [line] = [x for x in section.splitlines() if x.startswith(f"| th->en | {NATURAL} |")]
    cells = [c.strip() for c in line.strip("|").split("|")]
    assert cells[2:] == [
        *("1", "3", "3", "3", "1", "2", "33%", "facts 1, terms 1", "0", "0.0010"),
        *("0", "–"),  # nothing meaning-checked
    ]

    detail = RunStore({"runs": tmp_path / "runs"}).get_run("runs/20261220T000000Z")
    tables = {t.key: t for t in detail.tables}
    assert tables["naturalize"].title == "Naturalize pass"
    assert tables["naturalize"].table.rows[0][1:] == cells[1:]


def test_naturalize_is_a_speed_stage_after_refine_and_before_quality() -> None:
    assert STAGE_ORDER.index("refine") < STAGE_ORDER.index("naturalize")
    assert STAGE_ORDER.index("naturalize") < STAGE_ORDER.index("quality")
    # the pipeline's stages, in the same order, after the document context step
    assert (DOCUMENT_CONTEXT_STAGE, *get_args(StageName)) == STAGE_ORDER
    row = SpeedRow(
        variant=NATURAL,
        pair="th->en",
        items=1,
        translated=1,
        segments=1,
        timed=1,
        stage_ms_per_segment={"check": 1.0, "naturalize": 2.0, "translate": 3.0},
    )
    table = stage_table([row])
    assert table is not None
    assert table.header == ["Pair", "Mode", "translate", "naturalize", "check"]
    # recorded with an experiment's speed and printed by `experiments show`
    assert ExperimentSpeed.from_row(row).naturalize_ms_per_segment == 2.0
    assert "naturalize_ms_per_segment" in SPEED_FIELDS


def test_an_eval_run_records_the_rewriter_and_what_the_pass_did_only_when_it_naturalizes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def chat_model(**kwargs: Any) -> FakeChatModel:
        chat = FakeChatModel()
        chat.name = kwargs["model"]
        return chat

    monkeypatch.setattr("parlance.pipeline.factory.LiteLLMChatModel", chat_model)
    args = ["eval", "--set", str(SMOKE), "--glossary-csv", str(GLOSSARY_CSV), "--limit", "2"]
    args += ["--bootstrap-resamples", "100"]

    def run(features: list[str], out: Path) -> tuple[dict[str, Any], str]:
        options = [value for f in features for value in ("--features", f)]
        result = CliRunner().invoke(cli.app, [*args, *options, "--out", str(out)])
        assert result.exit_code == 0, result.output
        [run_dir] = out.iterdir()
        manifest: dict[str, Any] = json.loads((run_dir / "manifest.json").read_text("utf-8"))
        return manifest, (run_dir / "summary.md").read_text(encoding="utf-8")

    plain, plain_summary = run(["glossary"], tmp_path / "plain")
    assert plain["naturalize"] is None
    assert "naturalize_counts" not in plain
    assert SECTION not in plain_summary

    natural, natural_summary = run(["glossary", "glossary,naturalize"], tmp_path / "natural")
    assert natural["naturalize"]["template"].startswith("naturalize.v2@")
    counts = natural["naturalize_counts"]
    assert {c["mode"] for c in counts} == {NATURAL}  # the variant without it has no row
    assert all(c["sent"] > 0 for c in counts)
    assert SECTION in natural_summary


def test_an_item_whose_rewrite_failed_counts_as_a_fallback() -> None:
    failed = _naturalized_item("i1", segments=2, accepted=0, rejected=[])
    assert failed.result is not None
    failed.result.warnings.append(NATURALIZE_FAILED_WARNING.format(error="RuntimeError"))
    clean = _naturalized_item("i2", segments=2, accepted=0, rejected=[])
    [counts] = naturalize_counts([failed, clean])
    assert counts.fallbacks == 1
    table = naturalize_table([counts])
    assert table is not None
    assert dict(zip(HEADER, table.rows[0], strict=True))["Fallbacks"] == "1"
