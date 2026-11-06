"""Parlance command-line interface."""

import sys
from pathlib import Path
from typing import Annotated

import typer

from parlance.config import get_settings
from parlance.db import get_engine
from parlance.glossary.importer import GlossaryImportError, read_glossary_csv, reverse_terms
from parlance.glossary.repository import PostgresGlossaryRepository
from parlance.models import Mode, TranslationRequest
from parlance.pipeline.factory import build_pipeline
from parlance.pipeline.runner import ModelCallError, PipelineConfigError
from parlance.sources.base import Source
from parlance.sources.document import DocumentSource

app = typer.Typer(help="Context-aware translation for regulated industries.", no_args_is_help=True)
glossary_app = typer.Typer(help="Manage glossaries.", no_args_is_help=True)
app.add_typer(glossary_app, name="glossary")

GlossaryCsvOption = Annotated[
    Path | None,
    typer.Option(
        "--glossary-csv",
        exists=True,
        dir_okay=False,
        help="Read the glossary from this CSV (both directions) instead of Postgres.",
    ),
]


@app.callback()
def _main() -> None:
    # Thai output must not crash on Windows consoles that default to a legacy code page.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")


@glossary_app.command("import")
def glossary_import(
    path: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="Glossary CSV file.")],
    bidirectional: Annotated[
        bool, typer.Option(help="Also store each term in the reverse direction.")
    ] = False,
) -> None:
    """Load (upsert) glossary terms from a CSV file into Postgres."""
    try:
        terms = read_glossary_csv(path)
    except GlossaryImportError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc
    if bidirectional:
        terms += reverse_terms(terms)
    written = PostgresGlossaryRepository(get_engine()).upsert(terms)
    typer.echo(f"Imported {written} glossary terms from {path}")


@app.command()
def translate(
    text: Annotated[str | None, typer.Argument(help="Text to translate.")] = None,
    source_lang: Annotated[str, typer.Option("--from", help="Source language, e.g. en")] = "en",
    target_lang: Annotated[str, typer.Option("--to", help="Target language, e.g. th")] = "th",
    mode: Annotated[Mode, typer.Option(help="plain | glossary | full | google")] = Mode.GLOSSARY,
    domain: Annotated[str, typer.Option(help="Glossary/TM domain.")] = "insurance",
    register: Annotated[str | None, typer.Option(help="Target register id (see profile).")] = None,
    context: Annotated[
        str | None, typer.Option(help="Preceding document text (full mode).")
    ] = None,
    source_locale: Annotated[str | None, typer.Option("--from-locale")] = None,
    target_locale: Annotated[str | None, typer.Option("--to-locale")] = None,
    file: Annotated[
        Path | None, typer.Option(exists=True, dir_okay=False, help="PDF/DOCX instead of TEXT.")
    ] = None,
    glossary_csv: GlossaryCsvOption = None,
    as_json: Annotated[bool, typer.Option("--json", help="Print the full result as JSON.")] = False,
    dry_run: Annotated[
        bool, typer.Option(help="Print the prompt and matched terms; do not call a model.")
    ] = False,
) -> None:
    """Translate TEXT (or --file) and report terminology hits."""
    if (text is None) == (file is None):
        raise typer.BadParameter("Give either TEXT or --file, not both")
    request = TranslationRequest(
        text=text or "",
        source_lang=source_lang,
        target_lang=target_lang,
        source_locale=source_locale,
        target_locale=target_locale,
        domain=domain,
        register_id=register,
        context_before=context,
        mode=mode,
    )
    source: Source | None = DocumentSource(file) if file else None
    pipeline = build_pipeline(
        get_settings(), glossary_csv=glossary_csv, with_google=mode is Mode.GOOGLE and not dry_run
    )

    if dry_run:
        prepared = pipeline.prepare(request, source)
        typer.echo(f"# {prepared.pair} | {len(prepared.segments)} segments")
        typer.echo(f"# terms: {', '.join(t.term_id for t in prepared.terms) or '-'}")
        if prepared.prompt:
            typer.echo(f"# template: {prepared.prompt.template_id}\n")
            typer.echo(f"[system]\n{prepared.prompt.system}\n\n[user]\n{prepared.prompt.user}")
        return

    try:
        result = pipeline.translate(request, source)
    except (ModelCallError, PipelineConfigError) as exc:
        typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(2) from exc
    if as_json:
        typer.echo(result.model_dump_json(indent=2))
        return
    typer.echo(result.text)
    terms = result.terms
    cost = "n/a" if result.usage.cost_usd is None else f"${result.usage.cost_usd:.5f}"
    typer.secho(
        f"\n[{result.mode} | {result.model} | {result.latency_ms} ms | "
        f"{result.usage.input_tokens}+{result.usage.output_tokens} tokens | {cost}]\n"
        f"[terms hit: {terms.hit or '-'} missed: {terms.missed or '-'} "
        f"forbidden: {terms.forbidden_used or '-'}]",
        fg=typer.colors.BRIGHT_BLACK,
        err=True,
    )
    for warning in result.warnings:
        typer.secho(f"warning: {warning}", fg=typer.colors.YELLOW, err=True)


if __name__ == "__main__":
    app()
