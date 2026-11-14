"""``parlance memory import`` and ``parlance review ...``: fill the translation memory.

``memory import`` embeds approved pairs from a file; ``review`` approves or corrects
translations and writes them to memory.

Reviews go to the Postgres translation memory (`build_writable_memory`), so later
``translate``/``eval`` runs against Postgres retrieve them as examples.
"""

from collections import Counter
from pathlib import Path
from typing import Annotated, Literal

import typer

from parlance.config import get_settings
from parlance.db import get_engine
from parlance.domains import DEFAULT_DOMAIN
from parlance.models import ReviewDecision, ReviewOutcome
from parlance.pipeline.factory import build_writable_memory
from parlance.translation_memory.embedder import EmbedderUnavailableError, build_embedder
from parlance.translation_memory.importer import (
    TranslationMemoryImportError,
    read_memory_file,
    reverse_entries,
)
from parlance.translation_memory.repository import (
    PostgresTranslationMemoryRepository,
    WritableTranslationMemoryRepository,
)
from parlance.translation_memory.review import write_reviews
from parlance.translation_memory.review_file import ReviewFileError, read_review_file

memory_app = typer.Typer(help="Manage the translation memory.", no_args_is_help=True)
review_app = typer.Typer(
    help="Approve or correct translations; reviewed pairs are written to translation memory.",
    no_args_is_help=True,
)

SourceLangOption = Annotated[str, typer.Option("--from", help="Source language, e.g. en")]
TargetLangOption = Annotated[str, typer.Option("--to", help="Target language, e.g. th")]
SourceLocaleOption = Annotated[str | None, typer.Option("--from-locale")]
TargetLocaleOption = Annotated[str | None, typer.Option("--to-locale")]
DomainOption = Annotated[str, typer.Option(help="Translation memory domain.")]
RequestIdOption = Annotated[
    str | None, typer.Option(help="The translate run or request the segment came from.")
]
MachineOutputOption = Annotated[
    str | None, typer.Option(help="The machine translation the reviewer saw.")
]


def open_memory() -> WritableTranslationMemoryRepository:
    """Where reviews are written; tests replace this with an in-memory repository."""
    try:
        return build_writable_memory(get_settings())
    except EmbedderUnavailableError as exc:
        typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(2) from exc


def _review_one(decision: ReviewDecision) -> None:
    [outcome] = write_reviews(open_memory(), [decision])
    if outcome.status == "rejected":
        typer.secho(f"rejected: {outcome.reason}", fg=typer.colors.RED, err=True)
        raise typer.Exit(1)
    verb = "Stored" if outcome.status == "written" else "Replaced the earlier review with"
    typer.echo(f"{verb} the {outcome.action} translation in translation memory")


@review_app.command("approve")
def approve(
    source_text: Annotated[str, typer.Argument(help="Source segment.")],
    target_text: Annotated[str, typer.Option("--target", help="The translation approved as-is.")],
    reviewer: Annotated[str, typer.Option(help="Who approved it.")],
    source_lang: SourceLangOption = "en",
    target_lang: TargetLangOption = "th",
    source_locale: SourceLocaleOption = None,
    target_locale: TargetLocaleOption = None,
    domain: DomainOption = DEFAULT_DOMAIN,
    request_id: RequestIdOption = None,
) -> None:
    """Approve a machine translation as-is and store it in translation memory."""
    _review_one(
        ReviewDecision(
            action="approve",
            source_text=source_text,
            target_text=target_text,
            machine_output=target_text,
            source_lang=source_lang,
            target_lang=target_lang,
            source_locale=source_locale,
            target_locale=target_locale,
            domain=domain,
            reviewer=reviewer,
            request_id=request_id,
        )
    )


@review_app.command("correct")
def correct(
    source_text: Annotated[str, typer.Argument(help="Source segment.")],
    target_text: Annotated[str, typer.Option("--target", help="The corrected translation.")],
    reviewer: Annotated[str, typer.Option(help="Who corrected it.")],
    machine_output: MachineOutputOption = None,
    source_lang: SourceLangOption = "en",
    target_lang: TargetLangOption = "th",
    source_locale: SourceLocaleOption = None,
    target_locale: TargetLocaleOption = None,
    domain: DomainOption = DEFAULT_DOMAIN,
    request_id: RequestIdOption = None,
) -> None:
    """Store a reviewer's corrected translation in translation memory."""
    _review_one(
        ReviewDecision(
            action="correct",
            source_text=source_text,
            target_text=target_text,
            machine_output=machine_output,
            source_lang=source_lang,
            target_lang=target_lang,
            source_locale=source_locale,
            target_locale=target_locale,
            domain=domain,
            reviewer=reviewer,
            request_id=request_id,
        )
    )


Tally = Literal["approved", "corrected", "new", "updated", "skipped", "rejected"]


def _summary(tally: Counter[Tally]) -> str:
    return (
        f"{tally['approved']} approved, {tally['corrected']} corrected "
        f"({tally['new']} new, {tally['updated']} updated), "
        f"{tally['skipped']} skipped, {tally['rejected']} rejected"
    )


@review_app.command("import")
def review_import(
    path: Annotated[
        Path, typer.Argument(exists=True, dir_okay=False, help="Reviewed sheet (.csv or .jsonl).")
    ],
    reviewer: Annotated[
        str | None, typer.Option(help="Reviewer for rows without a reviewer column value.")
    ] = None,
    source_lang: Annotated[str | None, typer.Option("--from", help="Default source lang.")] = None,
    target_lang: Annotated[str | None, typer.Option("--to", help="Default target lang.")] = None,
    source_locale: SourceLocaleOption = None,
    target_locale: TargetLocaleOption = None,
    domain: DomainOption = DEFAULT_DOMAIN,
    request_id: RequestIdOption = None,
) -> None:
    """Write the approved and corrected rows of a reviewed sheet to translation memory.

    Columns: source_text, machine_output, target_text, action (approve | correct |
    skip | blank), reviewer, source_lang, target_lang, source_locale,
    target_locale, domain, request_id. Options fill blank values. Rows with no
    decision are skipped, not approved. Valid rows are written even when others
    are rejected; the exit code is then 1.
    """
    defaults = {
        "reviewer": reviewer,
        "source_lang": source_lang,
        "target_lang": target_lang,
        "source_locale": source_locale,
        "target_locale": target_locale,
        "domain": domain,
        "request_id": request_id,
    }
    try:
        rows = read_review_file(path, defaults)
    except ReviewFileError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc

    decided = [row for row in rows if row.decision is not None]
    outcomes: list[ReviewOutcome] = (
        write_reviews(open_memory(), [row.decision for row in decided if row.decision])
        if decided
        else []
    )
    lines = {outcome.index: row.line for outcome, row in zip(outcomes, decided, strict=True)}

    tally: Counter[Tally] = Counter()
    problems: list[tuple[int, str]] = []
    for row in rows:
        if row.skipped:
            tally["skipped"] += 1
            problems.append((row.line, f"skipped ({row.skipped})"))
        elif row.rejected:
            tally["rejected"] += 1
            problems.append((row.line, f"rejected: {row.rejected}"))
    for outcome in outcomes:
        if outcome.status == "rejected":
            tally["rejected"] += 1
            problems.append((lines[outcome.index], f"rejected: {outcome.reason}"))
        else:
            tally["new" if outcome.status == "written" else "updated"] += 1
            if outcome.action is not None:
                tally[outcome.action] += 1

    typer.echo(f"{path}: {_summary(tally)}")
    for line, message in sorted(problems):
        typer.echo(f"  line {line}: {message}")
    if tally["rejected"]:
        raise typer.Exit(1)


@memory_app.command("import")
def memory_import(
    path: Annotated[
        Path, typer.Argument(exists=True, dir_okay=False, help="Approved pairs (.csv or .jsonl).")
    ],
    bidirectional: Annotated[
        bool,
        typer.Option(
            "--bidirectional/--one-way",
            help="Also store each pair in the reverse direction (default).",
        ),
    ] = True,
) -> None:
    """Embed approved segment translations and store them in Postgres.

    Rows are one-directional in the file; by default each is also stored
    reversed. Re-importing the same file adds nothing.
    """
    try:
        entries = read_memory_file(path)
        embedder = build_embedder(get_settings().embedder)
    except (TranslationMemoryImportError, EmbedderUnavailableError) as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc
    if bidirectional:
        entries += reverse_entries(entries)
    written = PostgresTranslationMemoryRepository(get_engine(), embedder).add(entries)
    typer.echo(
        f"Imported {written} new translation memory segments from {path} "
        f"({len(entries) - written} already stored; embedder {embedder.name})"
    )
