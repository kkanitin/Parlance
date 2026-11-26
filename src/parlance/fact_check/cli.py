"""Fact check commands (PAR-156): `facts` checks existing translations, `eval-facts` measures."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer
from pydantic import ValidationError

from parlance.config import get_settings
from parlance.fact_check.batch import FactPairResult, check_pair, render_summary, summarize
from parlance.fact_check.measurement import LabelError, measure, render_tables, write_results
from parlance.terminology_qa.batch_file import PairFileError, read_pairs_file
from parlance.terminology_qa.check import TerminologyQaRequest

RESULTS_FILE = "results.jsonl"
SUMMARY_FILE = "summary.md"


def _fail(message: str, code: int = 1) -> typer.Exit:
    typer.secho(message, fg=typer.colors.RED, err=True)
    return typer.Exit(code)


def _count(number: int, noun: str) -> str:
    return f"{number} {noun}{'' if number == 1 else 's'}"


def _print_pair(result: FactPairResult) -> None:
    report = result.report
    typer.echo(
        f"{result.lang_pair} | {_count(len(report.source_facts), 'fact')} in source "
        f"| {_count(len(report.issues), 'issue')}"
    )
    for issue in report.issues:
        typer.secho(f"  {issue.kind:<8} {issue.message}", fg=typer.colors.RED)
    if report.ok:
        message = "facts agree" if report.source_facts or report.target_facts else "no facts"
        typer.secho(f"  {message}", fg=typer.colors.GREEN)


def facts(
    source: Annotated[str | None, typer.Argument(help="Source text of one pair.")] = None,
    target: Annotated[str | None, typer.Argument(help="Its existing translation.")] = None,
    source_lang: Annotated[
        str, typer.Option("--from", help="Source language (default for file rows).")
    ] = "en",
    target_lang: Annotated[
        str, typer.Option("--to", help="Target language (default for file rows).")
    ] = "th",
    source_locale: Annotated[str | None, typer.Option("--from-locale")] = None,
    target_locale: Annotated[str | None, typer.Option("--to-locale")] = None,
    file: Annotated[
        Path | None,
        typer.Option(
            "--file",
            exists=True,
            dir_okay=False,
            help="Aligned pairs, as for `parlance qa --file` (.csv/.jsonl: id, source, "
            "target or reference, optional direction or source_lang/target_lang) "
            "instead of SOURCE TARGET.",
        ),
    ] = None,
    out_dir: Annotated[
        Path | None,
        typer.Option("--out", help="Batch output directory (default runs/<timestamp>-facts)."),
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", help="Print the full report as JSON.")] = False,
) -> None:
    """Check that translations keep the source's numbers, amounts, IDs and dates. No model call.

    One pair: `parlance facts --from en --to th SOURCE TARGET`. A batch:
    `parlance facts --file pairs.jsonl` writes results.jsonl and summary.md to --out.
    """
    if file is not None and (source is not None or target is not None):
        raise typer.BadParameter("Give either SOURCE TARGET or --file, not both")
    if file is None and (source is None or target is None):
        raise typer.BadParameter("Give SOURCE and TARGET, or --file")

    try:
        if file is not None:
            requests = read_pairs_file(
                file,
                source_lang=source_lang,
                target_lang=target_lang,
                domain=None,
                source_locale=source_locale,
                target_locale=target_locale,
            )
        else:
            requests = [
                TerminologyQaRequest(
                    source_text=source or "",
                    target_text=target or "",
                    source_lang=source_lang,
                    target_lang=target_lang,
                    source_locale=source_locale,
                    target_locale=target_locale,
                    domain=None,
                )
            ]
        results = [check_pair(request) for request in requests]
    except PairFileError as exc:
        raise _fail(str(exc)) from exc
    except ValidationError as exc:
        raise _fail(f"error: {exc.errors()[0]['msg']}", 2) from exc
    except ValueError as exc:  # unknown language of a single pair
        raise _fail(f"error: {exc}", 2) from exc

    if file is None:
        result = results[0]
        if as_json:
            typer.echo(result.model_dump_json(indent=2))
        else:
            _print_pair(result)
        return

    run_dir = out_dir or get_settings().runs_dir / (
        datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-facts"
    )
    run_dir.mkdir(parents=True, exist_ok=True)
    lines = "".join(result.model_dump_json() + "\n" for result in results)
    (run_dir / RESULTS_FILE).write_text(lines, encoding="utf-8", newline="\n")
    summary = summarize(results)
    markdown = render_summary(summary, results, notes=[f"Pairs: `{file.as_posix()}`"])
    (run_dir / SUMMARY_FILE).write_text(markdown, encoding="utf-8", newline="\n")
    if as_json:
        typer.echo(json.dumps(summary.model_dump(), ensure_ascii=False, indent=2))
    else:
        typer.echo(markdown, nl=False)
    typer.echo(f"Wrote {run_dir}")


def evaluate_facts(
    out: Annotated[Path, typer.Option("--out", help="Results directory (writes results.json).")],
    labels: Annotated[
        Path,
        typer.Option(
            exists=True,
            dir_okay=False,
            help="Labels of every flagged reference (false-positive or reference-error).",
        ),
    ],
    data_root: Annotated[
        Path, typer.Option(help="Folder holding the public dataset versions.")
    ] = Path("data/public"),
) -> None:
    """Fact check false positives on the public references, and seeded errors caught.

    Offline and deterministic (PAR-159); docs/results.md has the committed run.
    """
    try:
        results = measure(data_root, labels)
    except LabelError as exc:
        typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc
    path = write_results(results, out)
    typer.echo(render_tables(results), nl=False)
    typer.echo(f"Wrote {path}")
