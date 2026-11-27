"""``parlance eval-score``: score a stored eval run with the PAR-188 scorecard (PAR-201)."""

import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

import typer

from parlance.config import Settings, get_settings
from parlance.eval.dataset import DatasetError, EvalItem, dataset_sha256, load_dataset
from parlance.eval.runner import ItemResult
from parlance.eval.scorecard import (
    SCORECARD_NAME,
    SCORECARDS_NAME,
    ItemScores,
    ScoreSummary,
    score_run,
    summarize_scores,
    write_scorecards,
)
from parlance.pipeline.factory import build_critic, build_glossary, build_scorer

RESULTS_NAME = "results.jsonl"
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


def _items(manifest: dict[str, Any], test_set: Path | None) -> dict[str, EvalItem]:
    """The run's test items (for their domain and locales), checked against its sha256."""
    path = test_set or Path(manifest["dataset"])
    if not path.is_file():
        raise fail(f"the run's test set {path} is not here; pass it with --set")
    if dataset_sha256(path) != manifest["dataset_sha256"]:
        raise fail(f"{path} is not the test set the run used (sha256 differs)", code=2)
    try:
        return {item.id: item for item in load_dataset(path)}
    except DatasetError as exc:
        raise fail(str(exc)) from exc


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


def scoring_config(
    settings: Settings,
    manifest: dict[str, Any],
    run_dir: Path,
    *,
    with_critic: bool,
    critique_template: str | None,
    repeats: int,
) -> dict[str, Any]:
    """What `scorecard.json` records about how the run was scored."""
    return {
        "run": run_dir.name,
        "scored_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "dataset_sha256": manifest["dataset_sha256"],
        "dataset_version": manifest.get("dataset_version"),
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
        "glossary_sha256": manifest.get("glossary_sha256"),
        "words_per_rate": 500,
    }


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
    concurrency: Annotated[int, typer.Option(min=1, help="Items scored at once.")] = 1,
    quiet: Annotated[bool, typer.Option("--quiet", help="No progress lines.")] = False,
) -> None:
    """Score every output of a stored eval run with the translation scorecard (PAR-188).

    The existing scorer runs unchanged on each (item, variant): L1 gates, L2 terminology
    against the run's glossary, L3 metric against the reference, L4 MQM (critique.v2).
    Writes scorecards.jsonl (per item, scores only) and scorecard.json (configuration and
    a summary per variant and direction) into the run folder.
    """
    manifest = read_manifest(run_dir)
    results = read_results(run_dir)
    items = _items(manifest, test_set)
    if missing := sorted({r.item_id for r in results} - set(items)):
        raise fail(f"results name items the test set lacks: {missing[:3]}", code=2)
    settings = get_settings()
    scorer = build_scorer(
        settings,
        glossary=build_glossary(_glossary_csv(manifest, glossary_csv)),
        with_critic=critic,
    )
    total = len(results)
    done = 0

    def progress(row: ItemScores) -> None:
        nonlocal done
        done += 1
        if not quiet:
            status = "not scored" if not row.scored else f"overall {row.overall}"
            print(f"[{done}/{total}] {row.variant} {row.item_id} {status}", file=sys.stderr)

    scores = score_run(results, items, scorer, concurrency=concurrency, on_progress=progress)
    summaries = summarize_scores(scores, manifest.get("consistency") or [])
    critique_template = build_critic(settings, "v2").template_id if critic else None
    config = scoring_config(
        settings,
        manifest,
        run_dir,
        with_critic=critic,
        critique_template=critique_template,
        repeats=1,
    )
    write_scorecards(run_dir, scores, summaries, config)
    typer.echo(render_summary(summaries))
    typer.echo(f"Wrote {run_dir / SCORECARDS_NAME} and {SCORECARD_NAME}")
