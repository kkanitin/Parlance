"""``parlance judge-calibration ...``: grade the L4 judge against a reviewer (PAR-205)."""

import json
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import Annotated

import typer

from parlance.eval.dataset import (
    DatasetError,
    dataset_sha256,
    load_dataset,
    with_target_locales,
)
from parlance.eval.experiments import recorded_run_id
from parlance.eval.judge_calibration import (
    DEFAULT_BOOTSTRAP_RESAMPLES,
    DEFAULT_FOCUS_PER_DIRECTION,
    DEFAULT_FOCUS_VARIANT,
    DEFAULT_OTHERS_PER_DIRECTION,
    DEFAULT_SEED,
    CalibrationError,
    CalibrationSample,
    accepted_with_serious_errors,
    build_sample,
    calibration_report,
    load_grades,
    read_grades,
    rejected_without_errors,
    render_report,
    sample_segments,
    write_grades,
    write_sheet,
)
from parlance.eval.scorecard import SCORING_METHOD_VERSION, load_scorecard, load_scores
from parlance.eval.scoring_cli import read_manifest, read_results
from parlance.eval.weight_review import WeightReviewError, render_review, weight_review

judge_calibration_app = typer.Typer(
    help="Calibrate the L4 MQM judge against a bilingual reviewer.", no_args_is_help=True
)

SAMPLE_NAME = "sample.json"
GRADES_NAME = "annotations.jsonl"
REPORT_NAME = "report.json"
SHEET_NAME = "judge-calibration-sheet.csv"
WEIGHTS_NAME = "weights.json"

ResultsDirArgument = Annotated[
    Path,
    typer.Argument(
        file_okay=False, help="Results folder for sample.json, annotations.jsonl, report.json."
    ),
]


def _fail(message: str, code: int = 1) -> typer.Exit:
    typer.secho(f"error: {message}", fg=typer.colors.RED, err=True)
    return typer.Exit(code)


def _check_run(run_dir: Path, sample: CalibrationSample, what: str) -> None:
    """Refuse a run that is not the one the sample was drawn from, or of another test set."""
    manifest = read_manifest(run_dir)
    run = recorded_run_id(run_dir, manifest)
    if run != sample.run:
        raise _fail(f"{what} {run_dir} is run {run}, but the sample was drawn from {sample.run}")
    if manifest.get("dataset_sha256") != sample.dataset_sha256:
        raise _fail(f"{what} {run_dir} used another test set than the sample (sha256 differs)")


def _load_sample(results_dir: Path) -> CalibrationSample:
    path = results_dir / SAMPLE_NAME
    if not path.is_file():
        raise _fail(f"no {SAMPLE_NAME} in {results_dir}; draw one with `judge-calibration sample`")
    return CalibrationSample.model_validate_json(path.read_text(encoding="utf-8"))


@judge_calibration_app.command("sample")
def sample_command(
    run_dir: Annotated[
        Path, typer.Argument(exists=True, file_okay=False, help="A run scored with eval-score.")
    ],
    results_dir: ResultsDirArgument,
    sheet: Annotated[
        Path | None,
        typer.Option(help=f"Where the sheet (with text) goes; default <run>/{SHEET_NAME}."),
    ] = None,
    test_set: Annotated[
        Path | None, typer.Option("--set", help="The run's test set, if not at its path.")
    ] = None,
    seed: Annotated[int, typer.Option(help="Sampling seed.")] = DEFAULT_SEED,
    focus_variant: Annotated[
        str, typer.Option(help="The variant whose no-edits rate is measured.")
    ] = DEFAULT_FOCUS_VARIANT,
    focus_per_direction: Annotated[int, typer.Option(min=1)] = DEFAULT_FOCUS_PER_DIRECTION,
    others_per_direction: Annotated[int, typer.Option(min=0)] = DEFAULT_OTHERS_PER_DIRECTION,
    force: Annotated[
        bool,
        typer.Option(
            help="Replace an existing sample.json and sheet (a graded sheet too). Never "
            "done while annotations.jsonl or report.json are in the results folder."
        ),
    ] = False,
) -> None:
    """Draw a seeded sample of a scored run and write the blind grading sheet.

    Writes sample.json (ids, variants and the judge's scores, no text) to the results
    folder, to commit, and the sheet with source and translation to a git-ignored path.
    Offline: no model call. Refuses to replace an existing sample or sheet without --force,
    and to draw at all into a results folder that holds grades or a report.
    """
    graded = [p for p in (results_dir / GRADES_NAME, results_dir / REPORT_NAME) if p.exists()]
    if graded:
        raise _fail(
            f"{', '.join(map(str, graded))} already exist: grades of the current sample. "
            "A new draw would leave them pointing at other outputs; delete them first "
            "(even with --force)."
        )
    sheet_path = sheet or run_dir / SHEET_NAME
    existing = [p for p in (results_dir / SAMPLE_NAME, sheet_path) if p.exists()]
    if existing and not force:
        raise _fail(
            f"{', '.join(map(str, existing))} already exist; a new draw would replace them "
            "(and any grades). Pass --force to do so."
        )
    manifest = read_manifest(run_dir)
    path = test_set or Path(manifest["dataset"])
    if not path.is_file():
        raise _fail(f"the run's test set {path} is not here; pass it with --set")
    if dataset_sha256(path) != manifest["dataset_sha256"]:
        raise _fail(f"{path} is not the test set the run used (sha256 differs)", code=2)
    try:  # with the run's --target-locale overrides, as eval-score's judge saw them
        items = {
            item.id: item
            for item in with_target_locales(
                load_dataset(path), manifest.get("target_locale_overrides") or {}
            )
        }
    except DatasetError as exc:
        raise _fail(str(exc)) from exc
    scorecard = load_scorecard(run_dir)
    results = read_results(run_dir)
    try:
        drawn = sample_segments(
            load_scores(run_dir),
            results,
            seed=seed,
            focus_variant=focus_variant,
            focus_per_direction=focus_per_direction,
            others_per_direction=others_per_direction,
        )
    except CalibrationError as exc:
        raise _fail(str(exc)) from exc
    sample = build_sample(
        drawn,
        items=items,
        run=recorded_run_id(run_dir, manifest),
        dataset=path.name,
        dataset_version=manifest.get("dataset_version"),
        dataset_sha256=manifest["dataset_sha256"],
        critic_model=scorecard.get("critic_model"),
        critique_template=scorecard.get("critique_template"),
        mqm_severity_weights=scorecard["mqm_severity_weights"],
        seed=seed,
        focus_variant=focus_variant,
        focus_per_direction=focus_per_direction,
        others_per_direction=others_per_direction,
    )
    results_dir.mkdir(parents=True, exist_ok=True)
    (results_dir / SAMPLE_NAME).write_text(
        sample.model_dump_json(indent=2) + "\n", encoding="utf-8"
    )
    write_sheet(sample, results, items, sheet_path)
    typer.echo(
        f"Sampled {len(sample.segments)} segments (seed {seed}) into "
        f"{results_dir / SAMPLE_NAME}; sheet for the reviewer: {sheet_path}"
    )


@judge_calibration_app.command("import")
def import_command(
    sheet: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="The graded sheet.")],
    results_dir: ResultsDirArgument,
    reviewer: Annotated[str, typer.Option(help="Who graded the sheet.")],
    reviewed_on: Annotated[str, typer.Option("--date", help="When it was graded (YYYY-MM-DD).")],
    pair_reviewer: Annotated[
        list[str] | None,
        typer.Option(
            help="Who graded one direction, if not --reviewer: PAIR=REVIEWER, "
            "e.g. 'th->en=claude-opus-5-5 (LLM)'. Repeatable."
        ),
    ] = None,
) -> None:
    """Check the graded sheet and write its grades (no text) to annotations.jsonl."""
    try:
        date.fromisoformat(reviewed_on)
    except ValueError as exc:
        raise _fail(f"--date must be YYYY-MM-DD, got {reviewed_on!r}") from exc
    if not reviewer.strip():
        raise _fail("--reviewer is empty")
    reviewer_by_pair: dict[str, str] = {}
    for value in pair_reviewer or []:
        pair, _, name = value.partition("=")
        pair = pair.strip().replace("→", "->")
        if not pair or not name.strip():
            raise _fail(f"--pair-reviewer must be PAIR=REVIEWER, got {value!r}")
        reviewer_by_pair[pair] = name.strip()
    sample = _load_sample(results_dir)
    try:
        grades = read_grades(
            sheet,
            sample,
            reviewer=reviewer.strip(),
            reviewed_on=reviewed_on,
            reviewer_by_pair=reviewer_by_pair,
        )
    except CalibrationError as exc:
        raise _fail(str(exc)) from exc
    write_grades(grades, results_dir / GRADES_NAME)
    accepted = sum(1 for grade in grades if grade.accept)
    typer.echo(
        f"Imported {len(grades)} grades ({accepted} accepted with no edits) into "
        f"{results_dir / GRADES_NAME}"
    )
    if reviewer_by_pair:
        for pair, name in sorted({(g.pair, g.reviewer) for g in grades}):
            typer.echo(f"  {pair}: {name}")
    for message, segments in (
        (
            "accepted with no edits but graded with a major or critical error",
            accepted_with_serious_errors(grades),
        ),
        ("not accepted but graded with no error", rejected_without_errors(grades)),
    ):
        if segments:
            typer.secho(
                f"warning: {message}: {', '.join(segments)}", fg=typer.colors.YELLOW, err=True
            )


@judge_calibration_app.command("report")
def report_command(
    results_dir: ResultsDirArgument,
    resamples: Annotated[
        int, typer.Option(min=100, help="Bootstrap resamples for the Spearman interval.")
    ] = DEFAULT_BOOTSTRAP_RESAMPLES,
) -> None:
    """Judge-vs-reviewer agreement and the no-edits rate; writes report.json. Offline."""
    sample = _load_sample(results_dir)
    path = results_dir / GRADES_NAME
    if not path.is_file():
        raise _fail(f"no {GRADES_NAME} in {results_dir}; import the graded sheet first")
    try:
        report = calibration_report(sample, load_grades(path), resamples=resamples)
    except CalibrationError as exc:
        raise _fail(str(exc)) from exc
    (results_dir / REPORT_NAME).write_text(
        json.dumps(asdict(report), indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    typer.echo(render_report(report), nl=False)


@judge_calibration_app.command("weights")
def weights_command(
    results_dir: ResultsDirArgument,
    run_dir: Annotated[
        Path,
        typer.Argument(
            exists=True, file_okay=False, help="The scored run the sample was drawn from."
        ),
    ],
    out: Annotated[
        Path, typer.Option(file_okay=False, help="Folder for weights.json (created if missing).")
    ],
    rescored: Annotated[
        Path | None,
        typer.Option(
            exists=True,
            file_okay=False,
            help="A copy of the run re-scored with `eval-score --no-critic`: its L1 gates "
            "and L2 terminology replace the run's. L3 and L4 always come from the run.",
        ),
    ] = None,
    resamples: Annotated[
        int, typer.Option(min=100, help="Bootstrap resamples for the intervals.")
    ] = DEFAULT_BOOTSTRAP_RESAMPLES,
) -> None:
    """Review the composite's default weights against the reviewer ratings (PAR-210).

    Recomputes each sampled segment's overall score under a fixed set of weightings, by
    the scorer's own rule, and compares each with the reviewer's MQM and accept
    decisions. Writes weights.json. Offline: no model call. Refuses a run (or re-scored
    copy) other than the sample's, a copy not on the current scoring method, and grades
    of another draw.
    """
    sample = _load_sample(results_dir)
    path = results_dir / GRADES_NAME
    if not path.is_file():
        raise _fail(f"no {GRADES_NAME} in {results_dir}; import the graded sheet first")
    _check_run(run_dir, sample, "the run")
    if rescored is not None:
        _check_run(rescored, sample, "the re-scored copy")
        version = load_scorecard(rescored).get("scoring_method_version")
        if version != SCORING_METHOD_VERSION:
            raise _fail(
                f"the re-scored copy {rescored} is on scoring method version {version}, not "
                f"{SCORING_METHOD_VERSION}; re-score it with `eval-score --no-critic`"
            )
    try:
        review = weight_review(
            sample,
            load_grades(path),
            load_scores(run_dir),
            load_scores(rescored) if rescored else None,
            cap=float(load_scorecard(run_dir)["critical_cap"]),
            resamples=resamples,
        )
    except (CalibrationError, WeightReviewError) as exc:
        raise _fail(str(exc)) from exc
    out.mkdir(parents=True, exist_ok=True)
    (out / WEIGHTS_NAME).write_text(
        json.dumps(asdict(review), indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    typer.echo(render_review(review), nl=False)
