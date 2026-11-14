"""``parlance markdown ...``: generated, reviewable translations of a Markdown file (PAR-121).

The project's own README is translated with these commands (domain ``software-docs``,
its glossary, memory and records in ``data/domains/software-docs/``)::

    uv run parlance markdown translate README.md --to th,ja,vi   # only changed prose is paid for
    uv run parlance markdown review-sheet README.md --to th --out review.csv
    uv run parlance markdown review-import README.md review.csv --to th --reviewer "Name"
    uv run parlance markdown status README.md                    # offline: stale? reviewed?
"""

from datetime import date
from pathlib import Path
from typing import Annotated

import typer

from parlance.config import PROJECT_ROOT, get_settings
from parlance.markdown_translation.publish import (
    MarkdownTranslationError,
    git_commit,
    is_stale,
    page_path,
    record_path,
    records_for,
    render_all,
    translate_markdown,
)
from parlance.markdown_translation.record import read_record, write_record
from parlance.markdown_translation.review import (
    import_review,
    memory_rows,
    review_sheet,
    write_memory,
)
from parlance.models import Mode, TranslationRequest
from parlance.pipeline.factory import build_pipeline
from parlance.pipeline.runner import PipelineConfigError
from parlance.sources.markdown import MarkdownSourceError
from parlance.translation_memory.embedder import EmbedderUnavailableError
from parlance.translation_memory.importer import TranslationMemoryImportError

DOCS_DOMAIN = "software-docs"
DOCS_DOMAIN_DIR = PROJECT_ROOT / "data" / "domains" / DOCS_DOMAIN
DOCS_GLOSSARY = DOCS_DOMAIN_DIR / "glossary.csv"
DOCS_MEMORY = DOCS_DOMAIN_DIR / "translation_memory.csv"
DOCS_RECORDS = DOCS_DOMAIN_DIR / "translations"

markdown_app = typer.Typer(
    help="Generated translations of a Markdown file, with a banner, a language switcher "
    "and a review loop. The English file stays the only original.",
    no_args_is_help=True,
)

SourceArgument = Annotated[
    Path, typer.Argument(exists=True, dir_okay=False, help="The English Markdown original.")
]
RecordDirOption = Annotated[
    Path, typer.Option(file_okay=False, help="Where the translation records are kept.")
]
MemoryOption = Annotated[
    Path, typer.Option("--memory-file", dir_okay=False, help="The domain's translation memory.")
]
TargetOption = Annotated[str, typer.Option("--to", help="Target language, e.g. th")]


def _fail(message: str, code: int = 2) -> typer.Exit:
    typer.secho(f"error: {message}", fg=typer.colors.RED, err=True)
    return typer.Exit(code)


@markdown_app.command("translate")
def translate(
    source: SourceArgument,
    targets: Annotated[
        str, typer.Option("--to", help="Comma-separated target languages, e.g. th,ja,vi")
    ],
    source_lang: Annotated[str, typer.Option("--from", help="Source language")] = "en",
    domain: Annotated[str, typer.Option(help="Glossary/memory domain.")] = DOCS_DOMAIN,
    model: Annotated[
        str | None, typer.Option(help="LiteLLM model string instead of PARLANCE_LLM_MODEL.")
    ] = None,
    glossary_csv: Annotated[
        Path, typer.Option("--glossary-csv", exists=True, dir_okay=False)
    ] = DOCS_GLOSSARY,
    memory_file: MemoryOption = DOCS_MEMORY,
    record_dir: RecordDirOption = DOCS_RECORDS,
    concurrency: Annotated[int, typer.Option(min=1, help="Blocks translated at once.")] = 8,
    retranslate: Annotated[
        bool, typer.Option(help="Translate unreviewed segments again (reviewed ones stay).")
    ] = False,
) -> None:
    """Translate the prose of SOURCE; unchanged segments are reused with no model call."""
    try:
        commit = git_commit(source)
    except MarkdownTranslationError as exc:
        raise _fail(str(exc)) from exc
    settings = get_settings()
    if not memory_file.exists():
        write_memory(memory_file, [])
    try:
        pipeline = build_pipeline(
            settings,
            glossary_csv=glossary_csv,
            with_google=False,
            memory_file=memory_file,
            models=[model] if model else [],
        )
    except (EmbedderUnavailableError, TranslationMemoryImportError, PipelineConfigError) as exc:
        raise _fail(str(exc)) from exc
    today = date.today()  # noqa: DTZ011 - the translator's local calendar date
    failed = False
    for target in [t.strip() for t in targets.split(",") if t.strip()]:
        request = TranslationRequest(
            text="",
            source_lang=source_lang,
            target_lang=target,
            domain=domain,
            mode=Mode.FULL,
            model=model,
        )
        try:
            outcome = translate_markdown(
                pipeline,
                source,
                request,
                record_dir=record_dir,
                commit=commit,
                today=today,
                concurrency=concurrency,
                retranslate=retranslate,
            )
        except (MarkdownSourceError, PipelineConfigError, ValueError) as exc:
            raise _fail(str(exc)) from exc
        finally:
            pipeline.flush_traces()
        usage = outcome.usage
        cost = "n/a" if usage.cost_usd is None else f"${usage.cost_usd:.4f}"
        typer.echo(
            f"{target}: {outcome.translated} segments translated, {outcome.reused} reused, "
            f"{len(outcome.failed)} kept in English | {outcome.record.model} | "
            f"{usage.input_tokens}+{usage.output_tokens} tokens | {cost}"
        )
        if outcome.flagged:
            typer.echo(
                f"  needs review: {len(outcome.flagged)} new or changed prose blocks "
                f"(list them with `parlance markdown review-sheet`)"
            )
        if outcome.failed:
            failed = True
            typer.secho(
                f"  warning: prose blocks {_ranges(outcome.failed)} kept in English "
                "(model call failed or inline markup lost); run again to retry them",
                fg=typer.colors.YELLOW,
                err=True,
            )
    for path in render_all(source, record_dir):
        typer.echo(f"wrote {path}")
    if failed:
        raise typer.Exit(1)


@markdown_app.command("render")
def render(source: SourceArgument, record_dir: RecordDirOption = DOCS_RECORDS) -> None:
    """Write the translated pages and the switcher from the records (no model call)."""
    for path in render_all(source, record_dir):
        typer.echo(f"wrote {path}")


@markdown_app.command("status")
def status(source: SourceArgument, record_dir: RecordDirOption = DOCS_RECORDS) -> None:
    """Each translation's review state, and whether SOURCE changed since (exit 1 if so)."""
    stale = False
    for record in records_for(record_dir, source):
        reviewed = sum(s.reviewed for s in record.segments)
        is_old = is_stale(source, record)
        stale = stale or is_old
        typer.echo(
            f"{page_path(source, record.target_lang).name}: {record.review_state} "
            f"({reviewed}/{len(record.segments)} segments), {record.model}, "
            f"{record.translated_on}, commit {record.source_commit}"
            + (" | STALE: regenerate with `parlance markdown translate`" if is_old else "")
        )
    if stale:
        raise typer.Exit(1)


@markdown_app.command("review-sheet")
def sheet(
    source: SourceArgument,
    target: TargetOption,
    out: Annotated[Path, typer.Option(dir_okay=False, help="The CSV to write.")],
    include_reviewed: Annotated[
        bool, typer.Option(help="Also list segments already reviewed.")
    ] = False,
    record_dir: RecordDirOption = DOCS_RECORDS,
) -> None:
    """Write a review sheet: fill `action` (approve | correct) and `target_text`."""
    record = read_record(record_path(record_dir, source, target))
    if record is None:
        raise _fail(f"no {target} translation of {source.name} yet")
    out.write_bytes(review_sheet(record, include_reviewed=include_reviewed).encode("utf-8"))
    pending = sum(not s.reviewed for s in record.segments)
    typer.echo(f"{out}: {pending} of {len(record.segments)} segments to review")


@markdown_app.command("review-import")
def review(
    source: SourceArgument,
    sheet_path: Annotated[Path, typer.Argument(exists=True, dir_okay=False)],
    target: TargetOption,
    reviewer: Annotated[
        str | None, typer.Option(help="Reviewer for rows with no reviewer value.")
    ] = None,
    memory_file: MemoryOption = DOCS_MEMORY,
    record_dir: RecordDirOption = DOCS_RECORDS,
) -> None:
    """Apply a filled review sheet, write reviewed pairs to the memory, re-render the pages."""
    path = record_path(record_dir, source, target)
    record = read_record(path)
    if record is None:
        raise _fail(f"no {target} translation of {source.name} yet")
    today = date.today()  # noqa: DTZ011 - the reviewer's local calendar date
    updated, rows = import_review(record, sheet_path, reviewer=reviewer, today=today)
    write_record(path, updated)
    write_memory(memory_file, memory_rows(records_for(record_dir, source)))
    counts = {state: sum(r.status == state for r in rows) for state in ("approved", "corrected")}
    rejected = [r for r in rows if r.status == "rejected"]
    typer.echo(
        f"{sheet_path}: {counts['approved']} approved, {counts['corrected']} corrected, "
        f"{sum(r.status == 'skipped' for r in rows)} skipped, {len(rejected)} rejected; "
        f"{updated.target_lang} is now {updated.review_state}"
    )
    for row in rejected:
        typer.echo(f"  line {row.line}: rejected: {row.reason}")
    for written in render_all(source, record_dir):
        typer.echo(f"wrote {written}")
    if rejected:
        raise typer.Exit(1)


def _ranges(indices: list[int]) -> str:
    return ", ".join(str(i + 1) for i in indices)
