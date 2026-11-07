"""Parlance command-line interface."""

import platform
import subprocess
import sys
from datetime import UTC, datetime
from importlib.metadata import version as package_version
from pathlib import Path
from typing import Annotated

import typer

from parlance import __version__
from parlance.config import PROJECT_ROOT, Settings, get_settings
from parlance.db import get_engine
from parlance.eval.dataset import DatasetError, dataset_sha256, label_problems, load_dataset
from parlance.eval.metrics import CometUnavailableError, comet_scores
from parlance.eval.report import write_run
from parlance.eval.runner import LEAKAGE_RULE, ItemResult, run_eval
from parlance.glossary.importer import GlossaryImportError, read_glossary_csv, reverse_terms
from parlance.glossary.repository import PostgresGlossaryRepository
from parlance.models import GlossaryTerm, LangPair, Mode, TranslationRequest
from parlance.pipeline.factory import build_glossary, build_memory, build_pipeline, memory_source
from parlance.pipeline.modes import FEATURES
from parlance.pipeline.runner import ModelCallError, PipelineConfigError, TranslationPipeline
from parlance.profiles import get_profile
from parlance.sources.base import Source
from parlance.sources.document import DocumentSource
from parlance.translation_memory.embedder import EmbedderUnavailableError, build_embedder
from parlance.translation_memory.importer import (
    TranslationMemoryImportError,
    read_memory_file,
    reverse_entries,
)
from parlance.translation_memory.repository import (
    EmptyTranslationMemoryRepository,
    PostgresTranslationMemoryRepository,
    TranslationMemoryRepository,
)
from parlance.translators.google_translate import GoogleTranslateError

app = typer.Typer(help="Context-aware translation for regulated industries.", no_args_is_help=True)
glossary_app = typer.Typer(help="Manage glossaries.", no_args_is_help=True)
app.add_typer(glossary_app, name="glossary")
memory_app = typer.Typer(help="Manage the translation memory.", no_args_is_help=True)
app.add_typer(memory_app, name="memory")

GlossaryCsvOption = Annotated[
    Path | None,
    typer.Option(
        "--glossary-csv",
        exists=True,
        dir_okay=False,
        help="Read the glossary from this CSV (both directions) instead of Postgres.",
    ),
]
MemoryFileOption = Annotated[
    Path | None,
    typer.Option(
        "--memory-file",
        exists=True,
        dir_okay=False,
        help="Read the translation memory from this .csv/.jsonl (both directions) "
        "instead of Postgres. With --glossary-csv and no --memory-file, full mode has no memory.",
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
        bool,
        typer.Option(
            "--bidirectional/--one-way",
            help="Also store each term in the reverse direction (default).",
        ),
    ] = True,
) -> None:
    """Load (upsert) glossary terms from a CSV file into Postgres.

    Rows are one-directional in the CSV; by default each is also stored reversed
    (without forbidden variants, which are target-language strings).
    """
    try:
        terms = read_glossary_csv(path)
    except GlossaryImportError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc
    if bidirectional:
        terms += reverse_terms(terms)
    written = PostgresGlossaryRepository(get_engine()).upsert(terms)
    typer.echo(f"Imported {written} glossary terms from {path}")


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


def _build_or_exit(
    settings: Settings,
    glossary_csv: Path | None,
    *,
    with_google: bool,
    memory_file: Path | None = None,
    memory: TranslationMemoryRepository | None = None,
) -> TranslationPipeline:
    try:
        return build_pipeline(
            settings,
            glossary_csv=glossary_csv,
            with_google=with_google,
            memory_file=memory_file,
            memory=memory,
        )
    except (GoogleTranslateError, EmbedderUnavailableError) as exc:  # missing key or extra
        typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(2) from exc
    except TranslationMemoryImportError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc


def _build_memory_or_exit(
    settings: Settings, memory_file: Path | None, glossary_csv: Path | None
) -> TranslationMemoryRepository:
    try:
        return build_memory(settings, memory_file, glossary_csv)
    except EmbedderUnavailableError as exc:
        typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(2) from exc
    except TranslationMemoryImportError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc


@app.command()
def translate(
    text: Annotated[str | None, typer.Argument(help="Text to translate.")] = None,
    source_lang: Annotated[str, typer.Option("--from", help="Source language, e.g. en")] = "en",
    target_lang: Annotated[str, typer.Option("--to", help="Target language, e.g. th")] = "th",
    mode: Annotated[
        Mode, typer.Option(help="plain | glossary | full | google | full-minus-<feature>")
    ] = Mode.GLOSSARY,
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
    memory_file: MemoryFileOption = None,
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
    pipeline = _build_or_exit(
        get_settings(),
        glossary_csv,
        with_google=mode is Mode.GOOGLE and not dry_run,
        memory_file=memory_file,
    )

    if dry_run:
        prepared = pipeline.prepare(request, source)
        typer.echo(f"# {prepared.pair} | {len(prepared.segments)} segments")
        typer.echo(f"# terms: {', '.join(t.term_id for t in prepared.terms) or '-'}")
        scores = ", ".join(f"{m.score:.2f}" for m in prepared.memory)
        typer.echo(
            f"# memory: {len(prepared.memory)} examples" + (f" ({scores})" if scores else "")
        )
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


def _parse_modes(value: str) -> list[Mode]:
    try:
        return [Mode(m.strip()) for m in value.split(",") if m.strip()]
    except ValueError as exc:
        raise typer.BadParameter(f"{exc}; choose from {[m.value for m in Mode]}") from exc


def _git_sha() -> str | None:
    try:
        sha = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
            cwd=PROJECT_ROOT,
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"],
            capture_output=True,
            text=True,
            check=True,
            cwd=PROJECT_ROOT,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None
    return f"{sha}-dirty" if dirty else sha


@app.command("eval")
def evaluate(
    test_set: Annotated[
        Path, typer.Option("--set", exists=True, dir_okay=False, help="Test set JSONL.")
    ],
    modes: Annotated[str, typer.Option(help="Comma-separated modes.")] = "plain,glossary",
    glossary_csv: GlossaryCsvOption = None,
    memory_file: MemoryFileOption = None,
    out_dir: Annotated[Path | None, typer.Option("--out", help="Runs directory.")] = None,
    limit: Annotated[int | None, typer.Option(help="Only the first N items.")] = None,
    comet: Annotated[bool, typer.Option(help="Also score COMET (needs --extra comet).")] = False,
) -> None:
    """Translate a test set in each mode; write results, summary table and manifest."""
    mode_list = _parse_modes(modes)
    try:
        items = load_dataset(test_set)[:limit]
    except DatasetError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc

    settings = get_settings()
    repo = build_glossary(glossary_csv)
    glossary: dict[str, GlossaryTerm] = {}
    for item in items:
        source, target = get_profile(item.source_lang), get_profile(item.target_lang)
        pair = LangPair(
            source_lang=source.code,
            target_lang=target.code,
            source_locale=item.source_locale or source.default_locale,
            target_locale=item.target_locale or target.default_locale,
        )
        glossary.update({t.term_id: t for t in repo.terms_for(pair, item.domain)})
    for problem in label_problems(items, list(glossary.values())):
        typer.secho(f"label warning: {problem}", fg=typer.colors.YELLOW, err=True)

    uses_memory = any(FEATURES[m].memory for m in mode_list) and settings.memory_limit > 0
    # Modes without the memory feature never touch Postgres or load an embedder.
    memory: TranslationMemoryRepository = (
        _build_memory_or_exit(settings, memory_file, glossary_csv)
        if uses_memory
        else EmptyTranslationMemoryRepository()
    )
    pipeline = _build_or_exit(
        settings, glossary_csv, with_google=Mode.GOOGLE in mode_list, memory=memory
    )
    memory_snapshot = memory.snapshot()

    def progress(r: ItemResult) -> None:
        terms = r.expected_terms
        expected = len(terms.hit) + len(terms.missed)
        status = "ERR" if r.error else f"{len(terms.hit)}/{expected} terms"
        typer.echo(f"  {r.mode.value:<9} {r.item_id:<10} {status}", err=True)

    started = datetime.now(UTC)
    results = run_eval(items, mode_list, pipeline.translate, list(glossary.values()), progress)

    if comet:
        ok = [r for r in results if r.hypothesis is not None]
        try:
            scores = comet_scores(
                [r.source for r in ok], [r.hypothesis or "" for r in ok], [r.reference for r in ok]
            )
        except CometUnavailableError as exc:
            typer.secho(f"COMET skipped: {exc}", fg=typer.colors.YELLOW, err=True)
        else:
            for r, score in zip(ok, scores, strict=True):
                r.comet = score

    manifest = {
        "started_at": started.isoformat(timespec="seconds"),
        "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "dataset": test_set.as_posix(),
        "dataset_sha256": dataset_sha256(test_set),
        "items": len(items),
        "origins": sorted({i.origin for i in items}),
        "modes": [m.value for m in mode_list],
        "llm_model": settings.llm_model,
        "llm_temperature": settings.llm_temperature,
        "prompt_template": pipeline.prompt_template_id
        if any(m is not Mode.GOOGLE for m in mode_list)
        else None,
        "glossary_source": glossary_csv.as_posix() if glossary_csv else "postgres",
        "translation_memory": {
            "source": memory_source(memory_file, glossary_csv) if uses_memory else "none",
            "limit": settings.memory_limit,
            "min_score": settings.memory_min_score,
            "snapshot": memory_snapshot,
            "leakage_rule": LEAKAGE_RULE,
        },
        "git_sha": _git_sha(),
        "versions": {
            "parlance": __version__,
            "python": platform.python_version(),
            "litellm": package_version("litellm"),
            "sacrebleu": package_version("sacrebleu"),
            "pythainlp": package_version("pythainlp"),
        },
    }
    run_dir = (out_dir or settings.runs_dir) / started.strftime("%Y%m%dT%H%M%SZ")
    write_run(run_dir, results, manifest)
    typer.echo((run_dir / "summary.md").read_text(encoding="utf-8"))
    typer.echo(f"Wrote {run_dir}")
    if all(r.error for r in results):
        typer.secho("Every item failed; see results.jsonl", fg=typer.colors.RED, err=True)
        raise typer.Exit(1)


if __name__ == "__main__":
    app()
