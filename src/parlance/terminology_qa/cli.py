"""`parlance qa`: terminology QA for one pair or a batch file (PAR-39)."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import typer
from pydantic import ValidationError
from sqlalchemy.exc import OperationalError

from parlance.config import get_settings
from parlance.domains import DEFAULT_DOMAIN
from parlance.glossary.importer import GlossaryImportError
from parlance.pipeline.factory import build_glossary
from parlance.terminology_qa.batch_file import PairFileError, read_pairs_file
from parlance.terminology_qa.check import (
    PairReport,
    TerminologyChecker,
    TerminologyQaRequest,
)
from parlance.terminology_qa.summary import BatchSummary, render_summary, summarize

RESULTS_FILE = "results.jsonl"
SUMMARY_FILE = "summary.md"
SUMMARY_JSON_FILE = "summary.json"
SYNONYM_NOTE = (
    "A term counts as missed only against the approved glossary: a legitimate "
    "synonym in the target shows up as a miss."
)


def _fail(message: str, code: int = 1) -> typer.Exit:
    typer.secho(message, fg=typer.colors.RED, err=True)
    return typer.Exit(code)


def _print_pair(report: PairReport) -> None:
    accuracy = "n/a" if report.accuracy is None else f"{report.accuracy:.0%}"
    typer.echo(
        f"{report.lang_pair} | {report.segments} segments | {len(report.terms)} terms "
        f"| term accuracy {accuracy}"
    )
    for finding in report.terms:
        line = (
            f"  {finding.status:<6}  {finding.term_id}  "
            f"{finding.source_term} → {finding.target_term}"
        )
        if finding.forbidden_variant is not None:
            line += f"  forbidden: {finding.forbidden_variant}"
        color = typer.colors.GREEN if finding.status == "hit" else typer.colors.RED
        if finding.forbidden_variant is not None:
            color = typer.colors.YELLOW if finding.status == "hit" else typer.colors.RED
        typer.secho(line, fg=color)
    if report.note is not None:
        typer.secho(f"  {report.note}", fg=typer.colors.YELLOW)
    elif not report.terms:
        typer.echo("  no glossary terms in the source")


def _check_all(requests: list[TerminologyQaRequest], glossary_csv: Path | None) -> list[PairReport]:
    """Check every pair with one checker; database and language errors exit cleanly."""
    try:
        checker = TerminologyChecker(build_glossary(glossary_csv))
        return [checker.check(request) for request in requests]
    except OperationalError as exc:
        raise _fail(
            f"error: glossary database unavailable ({type(exc).__name__}); "
            "start it with docker compose up -d or pass --glossary-csv",
            2,
        ) from exc
    except GlossaryImportError:
        raise  # a bad --glossary-csv: exit 1 with the line, like `glossary import`
    except ValueError as exc:  # unknown language
        raise _fail(f"error: {exc}", 2) from exc


def _write_batch(
    run_dir: Path, file: Path, glossary_csv: Path | None, reports: list[PairReport]
) -> tuple[str, BatchSummary]:
    """Write results.jsonl, summary.json and summary.md; return the markdown and summary."""
    summary = summarize(reports)
    run_dir.mkdir(parents=True, exist_ok=True)
    lines = "".join(report.model_dump_json() + "\n" for report in reports)
    (run_dir / RESULTS_FILE).write_text(lines, encoding="utf-8", newline="\n")
    glossary = glossary_csv.as_posix() if glossary_csv is not None else "postgres"
    metadata = {
        "pairs_file": file.as_posix(),
        "glossary": glossary,
        "checked_at": datetime.now(UTC).isoformat(),
    }
    summary_json = json.dumps({**metadata, **summary.model_dump()}, ensure_ascii=False, indent=2)
    (run_dir / SUMMARY_JSON_FILE).write_text(summary_json + "\n", encoding="utf-8", newline="\n")
    no_glossary = sorted({r.note for r in reports if r.note is not None})
    markdown = render_summary(
        summary,
        title="Terminology QA",
        notes=[f"Pairs: `{file.as_posix()}` · glossary: `{glossary}`", SYNONYM_NOTE, *no_glossary],
    )
    (run_dir / SUMMARY_FILE).write_text(markdown, encoding="utf-8", newline="\n")
    return markdown, summary


def qa(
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
    domain: Annotated[
        str, typer.Option(help='Glossary domain; "" = no domain (nothing to check).')
    ] = DEFAULT_DOMAIN,
    file: Annotated[
        Path | None,
        typer.Option(
            "--file",
            exists=True,
            dir_okay=False,
            help="Aligned pairs (.csv/.jsonl: id, source, target or reference, optional "
            "direction such as en->th or source_lang/target_lang, domain) "
            "instead of SOURCE TARGET.",
        ),
    ] = None,
    out_dir: Annotated[
        Path | None,
        typer.Option("--out", help="Batch output directory (default runs/<timestamp>-qa)."),
    ] = None,
    glossary_csv: Annotated[
        Path | None,
        typer.Option(
            "--glossary-csv",
            exists=True,
            dir_okay=False,
            help="Read the glossary from this CSV (both directions) instead of Postgres.",
        ),
    ] = None,
    as_json: Annotated[bool, typer.Option("--json", help="Print the full report as JSON.")] = False,
) -> None:
    """Check existing translations against the approved glossary. No model call.

    One pair: `parlance qa --from en --to th SOURCE TARGET`. A batch:
    `parlance qa --file pairs.jsonl` writes results.jsonl, summary.md and
    summary.json to --out.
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
                domain=domain,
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
                    domain=domain,
                )
            ]
        reports = _check_all(requests, glossary_csv)
    except (PairFileError, GlossaryImportError) as exc:
        raise _fail(str(exc)) from exc
    except ValidationError as exc:
        raise _fail(f"error: {exc.errors()[0]['msg']}", 2) from exc

    if file is None:
        report = reports[0]
        if as_json:
            typer.echo(report.model_dump_json(indent=2))
        else:
            _print_pair(report)
        return

    run_dir = out_dir or get_settings().runs_dir / (
        datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-qa"
    )
    markdown, summary = _write_batch(run_dir, file, glossary_csv, reports)
    typer.echo(summary.model_dump_json(indent=2) if as_json else markdown)
    typer.echo(f"Wrote {run_dir}")
