"""``parlance eval-score``: score a stored eval run with the PAR-188 scorecard (PAR-201)."""

import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, get_args

import typer

from parlance.config import Settings, get_settings
from parlance.eval.dataset import (
    DatasetError,
    EvalItem,
    dataset_sha256,
    load_dataset,
    with_target_locales,
)
from parlance.eval.experiments import recorded_run_id
from parlance.eval.gate import (
    ACCEPTED_RUNS,
    GateRefusedError,
    accept,
    check,
    load_accepted,
    render_outcome,
    scoring_basis,
    scoring_differences,
)
from parlance.eval.naturalness import Layout, SideSpec, find_reports, render_report
from parlance.eval.run_compare import (
    DEFAULT_NOISE_POINTS,
    RunMismatchError,
    ScoredRun,
    compare_runs,
    consistency_by_pair,
    render_comparison,
    select_variant,
)
from parlance.eval.runner import ItemResult
from parlance.eval.scorecard import (
    SCORECARD_NAME,
    SCORECARDS_NAME,
    SCORING_FAILED,
    SCORING_METHOD_VERSION,
    ItemScores,
    ScoreSummary,
    cached_metrics,
    glossary_sha256,
    load_scorecard,
    load_scores,
    run_glossary,
    score_run,
    summarize_scores,
    write_scorecards,
)
from parlance.eval.significance import DEFAULT_SEED, SignificanceConfig
from parlance.eval.speed import run_speed
from parlance.eval.speed_compare import (
    GUARDRAIL_PERCENT,
    compare_speed,
    conditions_differ,
    render_speed_comparison,
)
from parlance.glossary.repository import GlossaryRepository
from parlance.pipeline.factory import build_critic, build_glossary, build_scorer
from parlance.scoring.metrics import build_metrics
from parlance.tracing import NoopTracer, Tracer, TracingConfigError, build_tracer

RESULTS_NAME = "results.jsonl"
DEFAULT_JUDGE_REPEATS = 3  # PAR-198: run the LLM judge 2-3 times per evaluation and average
MANIFEST_NAME = "manifest.json"


def fail(message: str, code: int = 1) -> typer.Exit:
    typer.secho(f"error: {message}", fg=typer.colors.RED, err=True)
    return typer.Exit(code)


def read_manifest(run_dir: Path) -> dict[str, Any]:
    path = run_dir / MANIFEST_NAME
    if not path.is_file():
        raise fail(f"no {MANIFEST_NAME} in {run_dir}")
    manifest: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return manifest


def read_results(run_dir: Path) -> list[ItemResult]:
    path = run_dir / RESULTS_NAME
    if not path.is_file():
        raise fail(f"no {RESULTS_NAME} in {run_dir}")
    with path.open(encoding="utf-8") as handle:
        return [ItemResult.model_validate_json(line) for line in handle if line.strip()]


def run_items(manifest: dict[str, Any], test_set: Path | None) -> dict[str, EvalItem]:
    """The run's test items (for their domain and locales), checked against its sha256.

    The run's `--target-locale` overrides apply, as they did when it was translated.
    """
    path = test_set or Path(manifest["dataset"])
    if not path.is_file():
        raise fail(f"the run's test set {path} is not here; pass it with --set")
    if dataset_sha256(path) != manifest["dataset_sha256"]:
        raise fail(f"{path} is not the test set the run used (sha256 differs)", code=2)
    try:
        items = with_target_locales(
            load_dataset(path), manifest.get("target_locale_overrides") or {}
        )
    except DatasetError as exc:
        raise fail(str(exc)) from exc
    return {item.id: item for item in items}


def _glossary_csv(manifest: dict[str, Any], glossary_csv: Path | None) -> Path | None:
    """The glossary the run used: its CSV, or None for Postgres."""
    if glossary_csv is not None:
        return glossary_csv
    source = manifest.get("glossary_source")
    if source in (None, "postgres"):
        return None
    path = Path(source)
    if not path.is_file():
        raise fail(f"the run's glossary {path} is not here; pass it with --glossary-csv")
    return path


def _checked_glossary_sha256(
    manifest: dict[str, Any], glossary: GlossaryRepository, items: list[EvalItem]
) -> str:
    """The content hash of the terms scoring uses; exits when it is not the run's glossary.

    The terms are the ones eval loaded for the same items (`run_glossary`). A run made
    before glossary hashes were recorded is not checked.
    """
    used = glossary_sha256(run_glossary(glossary, items))
    recorded = manifest.get("glossary_sha256")
    if recorded is not None and used != recorded:
        raise fail(
            f"the glossary here (sha256 {used[:12]}) is not the one the run used "
            f"({recorded[:12]}); pass the run's glossary with --glossary-csv",
            code=2,
        )
    return used


def scoring_config(
    settings: Settings,
    manifest: dict[str, Any],
    run_dir: Path,
    *,
    with_critic: bool,
    critique_template: str | None,
    repeats: int,
    glossary_sha256: str,
    scores: list[ItemScores],
) -> dict[str, Any]:
    """What `scorecard.json` records about how the run was scored."""
    return {
        "run": recorded_run_id(run_dir, manifest),
        "scored_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "dataset_sha256": manifest["dataset_sha256"],
        "dataset_version": manifest.get("dataset_version"),
        "scoring_method_version": SCORING_METHOD_VERSION,
        "target_locale_overrides": manifest.get("target_locale_overrides") or {},
        "weights": dict(settings.scoring_weights),
        "mqm_severity_weights": dict(settings.mqm_severity_weights),
        "terminology_weights": dict(settings.scoring_terminology_weights),
        "critical_cap": settings.scoring_critical_cap,
        "critic_model": settings.critic_model if with_critic else None,
        "critique_template": critique_template if with_critic else None,
        "judge_repeats": repeats if with_critic else 0,
        "comet": {
            "enabled": settings.scoring_comet,
            "model": settings.scoring_comet_model,
            "qe_model": settings.scoring_comet_qe_model,
        },
        "glossary_source": manifest.get("glossary_source"),
        # The hash of the terms scored against, checked against the run's (PAR-201).
        "glossary_sha256": glossary_sha256,
        "words_per_rate": 500,
        # Items no repeat could score, and repeats left out of an item's mean.
        "scoring_failures": {
            "items": sum(_failed(row) for row in scores),
            "repeats": sum(row.failed_repeats for row in scores),
        },
    }


def _failed(row: ItemScores) -> bool:
    return not row.scored and (row.reason or "").startswith(SCORING_FAILED)


def render_summary(summaries: list[ScoreSummary]) -> str:
    """The per-direction scorecard table printed after scoring."""

    def number(value: float | None, pattern: str = "{:.1f}") -> str:
        return "–" if value is None else pattern.format(value)

    lines = [
        "| Pair | Variant | Scored | L1 failed | Adherence | Consistency | Metric | MQM "
        "| Major /500w | Minor /500w | Overall |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    lines += [
        f"| {s.pair} | {s.variant} | {s.scored}/{s.items} | {s.l1_failed_items} "
        f"| {number(s.terminology_adherence)} | {number(s.terminology_consistency)} "
        f"| {number(s.metric)} | {number(s.mqm)} "
        f"| {number(s.mqm_major_per_500_words, '{:.2f}')} "
        f"| {number(s.mqm_minor_per_500_words, '{:.2f}')} | {number(s.overall)} |"
        for s in summaries
    ]
    return "\n".join(lines)


def evaluate_score(
    run_dir: Annotated[Path, typer.Argument(exists=True, file_okay=False, help="A run folder.")],
    test_set: Annotated[
        Path | None,
        typer.Option("--set", dir_okay=False, help="The run's test set, if not at its path."),
    ] = None,
    glossary_csv: Annotated[
        Path | None,
        typer.Option("--glossary-csv", dir_okay=False, help="The run's glossary, if moved."),
    ] = None,
    critic: Annotated[
        bool,
        typer.Option(
            "--critic/--no-critic",
            help="Run the L4 MQM critic (paid: one call per item). --no-critic: no model call.",
        ),
    ] = True,
    judge_repeats: Annotated[
        int,
        typer.Option(
            min=1,
            help="Critic calls per item, averaged (the LLM judge varies between calls). "
            "Each repeat is a paid call.",
        ),
    ] = DEFAULT_JUDGE_REPEATS,
    concurrency: Annotated[int, typer.Option(min=1, help="Items scored at once.")] = 1,
    quiet: Annotated[bool, typer.Option("--quiet", help="No progress lines.")] = False,
) -> None:
    """Score every output of a stored eval run with the translation scorecard (PAR-188).

    The existing scorer runs unchanged on each (item, variant): L1 gates, L2 terminology
    against the run's glossary, L3 metric against the reference, L4 MQM (critique.v2).
    The critic runs --judge-repeats times per item (default 3) and the MQM and overall
    scores are averaged, with their spread. Writes scorecards.jsonl (per item, scores
    only) and scorecard.json (configuration and a summary per variant and direction) into
    the run folder.
    """
    manifest = read_manifest(run_dir)
    results = read_results(run_dir)
    items = run_items(manifest, test_set)
    if missing := sorted({r.item_id for r in results} - set(items)):
        raise fail(f"results name items the test set lacks: {missing[:3]}", code=2)
    settings = get_settings()
    repeats = judge_repeats if critic else 1  # without the critic, nothing varies
    glossary = build_glossary(_glossary_csv(manifest, glossary_csv))
    used_glossary = _checked_glossary_sha256(
        manifest,
        glossary,
        [items[item_id] for item_id in dict.fromkeys(r.item_id for r in results)],
    )
    try:
        tracer: Tracer = build_tracer(settings)  # the judge's spans (PAR-216), when on
    except TracingConfigError as exc:
        # The judge's spans are optional: scoring needs the `comet` extra, which cannot be
        # installed with `langfuse` or `otel`, while .env may still turn tracing on for eval.
        typer.secho(f"warning: scoring untraced: {exc}", fg=typer.colors.YELLOW, err=True)
        tracer = NoopTracer()
    scorer = build_scorer(
        settings,
        tracer,
        glossary=glossary,
        with_critic=critic,
        metrics=cached_metrics(build_metrics(settings)),
    )
    total = len(results)
    done = 0

    def progress(row: ItemScores) -> None:
        nonlocal done
        done += 1
        if not quiet:
            status = f"overall {row.overall}" if row.scored else (row.reason or "not scored")
            print(f"[{done}/{total}] {row.variant} {row.item_id} {status}", file=sys.stderr)

    try:
        scores = score_run(
            results,
            items,
            scorer,
            concurrency=concurrency,
            repeats=repeats,
            on_progress=progress,
            tracer=tracer,
            run_id=run_dir.name,
        )
    finally:
        tracer.flush()
    failed = [row for row in scores if _failed(row)]
    translated = [row for row in scores if row.scored or _failed(row)]
    if failed and len(failed) == len(translated):
        raise fail(f"scoring failed for every item ({failed[0].reason}); nothing written")
    summaries = summarize_scores(scores, manifest.get("consistency") or [])
    critique_template = build_critic(settings, "v2").template_id if critic else None
    config = scoring_config(
        settings,
        manifest,
        run_dir,
        with_critic=critic,
        critique_template=critique_template,
        repeats=repeats,
        glossary_sha256=used_glossary,
        scores=scores,
    )
    write_scorecards(run_dir, scores, summaries, config)
    typer.echo(render_summary(summaries))
    typer.echo(f"Wrote {run_dir / SCORECARDS_NAME} and {SCORECARD_NAME}")
    failures = config["scoring_failures"]
    if failures["items"] or failures["repeats"]:
        typer.secho(
            f"warning: {failures['items']} items could not be scored and are left out "
            f"(reason in {SCORECARDS_NAME}); {failures['repeats']} judge repeats failed and "
            "are left out of their item's mean. Rescore the run to include them.",
            fg=typer.colors.YELLOW,
            err=True,
        )


def load_scored_run(run_dir: Path, variant: str | None) -> ScoredRun:
    """One variant of a run scored with `eval-score`, ready to pair."""
    if not (run_dir / SCORECARDS_NAME).is_file():
        raise fail(f"no {SCORECARDS_NAME} in {run_dir}; run `parlance eval-score {run_dir}` first")
    manifest = read_manifest(run_dir)
    label = run_dir.as_posix()
    try:
        rows = select_variant(load_scores(run_dir), variant, label)
    except RunMismatchError as exc:
        raise fail(str(exc), code=2) from exc
    chosen = rows[0].variant
    return ScoredRun(
        label=f"{label}:{chosen}",
        dataset_sha256=manifest["dataset_sha256"],
        rows=rows,
        consistency=consistency_by_pair(load_scorecard(run_dir), chosen),
    )


VariantOption = Annotated[
    str | None,
    typer.Option(help="The variant to compare in both runs; needed when a run has several."),
]


def evaluate_compare(
    run_a: Annotated[Path, typer.Argument(exists=True, file_okay=False, help="Baseline run.")],
    run_b: Annotated[Path, typer.Argument(exists=True, file_okay=False, help="Changed run.")],
    variant: VariantOption = None,
    variant_a: Annotated[str | None, typer.Option(help="Variant of RUN_A (or --variant).")] = None,
    variant_b: Annotated[str | None, typer.Option(help="Variant of RUN_B (or --variant).")] = None,
    noise: Annotated[
        float, typer.Option(min=0.0, help="A smaller difference (0-100 points) is noise.")
    ] = DEFAULT_NOISE_POINTS,
    seed: Annotated[int, typer.Option(help="Seed for bootstrap and randomization.")] = DEFAULT_SEED,
    bootstrap_resamples: Annotated[int, typer.Option(min=1)] = 1000,
    permutation_trials: Annotated[int, typer.Option(min=1)] = 10000,
    guardrail: Annotated[
        float,
        typer.Option(min=0.0, help="Call out a latency or cost rise above this many percent."),
    ] = GUARDRAIL_PERCENT,
    out: Annotated[Path | None, typer.Option(dir_okay=False, help="Also write JSON here.")] = None,
) -> None:
    """Compare two scored runs item by item: B minus A per direction and scorecard layer.

    Both runs must be scored (`eval-score`) on the same test set and items. Each
    difference has a paired bootstrap interval and randomization p-value (seeded); one
    below --noise points is marked noise unless it repeats. If `eval-naturalness` judged B
    against A, its naturalness table follows (PAR-218). Then their speed and cost
    per direction (speed.json, PAR-229), with a latency or cost rise above --guardrail
    percent called out. Offline: no model call.
    """
    a = load_scored_run(run_a, variant_a or variant)
    b = load_scored_run(run_b, variant_b or variant)
    differences = scoring_differences(
        scoring_basis(load_scorecard(run_a)), scoring_basis(load_scorecard(run_b))
    )
    if differences:
        typer.secho(
            "warning: the runs were scored differently (A vs B), so their MQM and overall "
            "scores do not compare (no layer does across scoring_method_version): "
            + "; ".join(differences),
            fg=typer.colors.YELLOW,
            err=True,
        )
    config = SignificanceConfig(
        bootstrap_resamples=bootstrap_resamples, permutation_trials=permutation_trials, seed=seed
    )
    try:
        comparisons = compare_runs(a, b, config, noise)
    except RunMismatchError as exc:
        raise fail(str(exc), code=2) from exc
    speed_a, speed_b = (
        run_speed(run_a, read_manifest(run_a)),
        run_speed(run_b, read_manifest(run_b)),
    )
    speed = compare_speed(speed_a, a.rows[0].variant, speed_b, b.rows[0].variant, guardrail)
    # B's naturalness against A in each layout `eval-naturalness` judged the pair (PAR-218),
    # every direction or one (`--pair`); with layouts that differ, the flattened one is the
    # result about wording.
    side_a = SideSpec(
        run_id=recorded_run_id(run_a, read_manifest(run_a)), variant=a.rows[0].variant
    )
    naturalness = [
        report
        for layout in get_args(Layout)
        for report in find_reports(run_b, b.rows[0].variant, side_a, layout)
    ]
    typer.echo(
        "\n".join(
            [
                render_comparison(a, b, comparisons),
                *(line for report in naturalness for line in render_report(report)),
                *render_speed_comparison(speed, speed_a, speed_b, guardrail),
            ]
        )
    )
    if out is not None:
        out.write_text(
            json.dumps(
                {
                    "a": a.label,
                    "b": b.label,
                    "dataset_sha256": a.dataset_sha256,
                    "noise_points": noise,
                    "significance": config.to_manifest(),
                    "comparisons": [c.model_dump() for c in comparisons],
                    "guardrail_percent": guardrail,
                    "speed_conditions_differ": conditions_differ(speed_a, speed_b),
                    "speed": [c.model_dump() for c in speed],
                    "naturalness": [report.model_dump(mode="json") for report in naturalness],
                },
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )
        typer.echo(f"Wrote {out}")


AcceptedOption = Annotated[
    Path,
    typer.Option("--accepted", dir_okay=False, help="The committed accepted-runs file."),
]


def evaluate_accept(
    run_dir: Annotated[Path, typer.Argument(exists=True, file_okay=False, help="A scored run.")],
    variant: VariantOption = None,
    accepted: AcceptedOption = ACCEPTED_RUNS,
) -> None:
    """Accept a scored run as the version the regression gate compares with (PAR-211).

    Writes the run's per-item scores (ids and numbers, no text) to the accepted-runs file,
    replacing the earlier accepted run for the same test set. Commit the file.
    """
    run = load_scored_run(run_dir, variant)
    manifest = read_manifest(run_dir)
    scorecard = load_scorecard(run_dir)
    entry = accept(
        run,
        run_name=recorded_run_id(run_dir, manifest),  # an id, not a path: the file is committed
        variant=run.rows[0].variant,
        dataset=Path(manifest["dataset"]).name,
        dataset_version=manifest.get("dataset_version"),
        judge_repeats=int(scorecard.get("judge_repeats", 0)),
        scoring=scoring_basis(scorecard),
        path=accepted,
    )
    typer.echo(
        f"Accepted {entry.run}:{entry.variant} for {entry.dataset} "
        f"({len(entry.rows)} items) in {accepted}"
    )


def evaluate_gate(
    run_dir: Annotated[Path, typer.Argument(exists=True, file_okay=False, help="A scored run.")],
    variant: VariantOption = None,
    noise: Annotated[
        float, typer.Option(min=0.0, help="Overall may drop at most this much (points).")
    ] = DEFAULT_NOISE_POINTS,
    accepted: AcceptedOption = ACCEPTED_RUNS,
) -> None:
    """Fail on a new critical error or an overall drop beyond noise vs the accepted run.

    Exit 0 pass, 1 fail (the items and gates are named by id), 2 refused (no accepted run
    for this test set, other items, or scored differently). Offline: no model call.
    """
    run = load_scored_run(run_dir, variant)
    entry = load_accepted(accepted).get(run.dataset_sha256)
    if entry is None:
        raise fail(
            f"no accepted run for this test set (sha256 {run.dataset_sha256[:12]}) in "
            f"{accepted}; accept one with `parlance eval-accept`",
            code=2,
        )
    try:
        outcome = check(entry, run, scoring=scoring_basis(load_scorecard(run_dir)), noise=noise)
    except GateRefusedError as exc:
        raise fail(str(exc), code=2) from exc
    typer.echo(render_outcome(outcome, noise))
    if not outcome.passed:
        raise typer.Exit(1)
