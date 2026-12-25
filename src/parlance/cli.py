"""Parlance command-line interface: the ``parlance`` app.

Command groups live next to their feature (``eval/cli.py``, ``documents/cli.py``, ...);
this module defines ``translate``, ``ui`` and ``serve`` and registers the rest."""

import sys
from pathlib import Path
from typing import Annotated

import typer

from parlance.cli_common import (
    DomainOption,
    FeaturesHelp,
    GenreOption,
    GlossaryCsvOption,
    MemoryFileOption,
    QualityEstimateOption,
    build_or_exit,
    flushing_traces,
    genre_notes,
    parse_feature_set,
)
from parlance.commands.demo import demo_app
from parlance.commands.terminology_qa import qa
from parlance.commands.translation_memory import memory_app, review_app
from parlance.config import get_settings
from parlance.corpus.cli import dataset_app
from parlance.documents.cli import download_ocr_models, translate_document_command
from parlance.domains import DEFAULT_DOMAIN
from parlance.errors import ModelCallError
from parlance.eval.cli import evaluate, evaluate_flagging, evaluate_speed, evaluate_write_back
from parlance.eval.experiments_cli import experiments_app
from parlance.eval.judge_calibration_cli import judge_calibration_app
from parlance.eval.naturalness_cli import evaluate_naturalness
from parlance.eval.scoring_cli import (
    evaluate_accept,
    evaluate_compare,
    evaluate_gate,
    evaluate_score,
)
from parlance.eval.speech_cli import speech_app
from parlance.fact_check.cli import evaluate_facts, facts
from parlance.glossary.cli import glossary_app
from parlance.markdown_translation.cli import markdown_app
from parlance.models import Mode, RefineScope, TranslationRequest, TranslationResult
from parlance.pipeline.modes import (
    document_context_notes,
    machines_for,
    mode_variant,
    resolve,
    with_model,
)
from parlance.pipeline.runner import PipelineConfigError, UnknownModelError
from parlance.sources.base import DocumentSourceError, Source
from parlance.sources.document import DocumentSource
from parlance.subtitles.cli import download_speech_models, translate_media
from parlance.tracing import NoopTracer
from parlance.ui import desktop

app = typer.Typer(help="Context-aware translation for regulated industries.", no_args_is_help=True)
# `parlance --help` lists the commands in registration order, then the groups.
app.add_typer(glossary_app, name="glossary")
app.add_typer(memory_app, name="memory")
app.add_typer(dataset_app, name="dataset")
app.add_typer(review_app, name="review")
app.add_typer(markdown_app, name="markdown")
app.add_typer(demo_app, name="demo")
app.command("qa")(qa)
app.command("facts")(facts)


@app.callback()
def _main() -> None:
    # Thai output must not crash on Windows consoles that default to a legacy code page.
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8")


@app.command()
def translate(
    text: Annotated[str | None, typer.Argument(help="Text to translate.")] = None,
    source_lang: Annotated[str, typer.Option("--from", help="Source language, e.g. en")] = "en",
    target_lang: Annotated[str, typer.Option("--to", help="Target language, e.g. th")] = "th",
    mode: Annotated[
        Mode, typer.Option(help="plain | glossary | full | google | deepl | full-minus-<feature>")
    ] = Mode.GLOSSARY,
    domain: DomainOption = DEFAULT_DOMAIN,
    genre: GenreOption = None,
    register: Annotated[str | None, typer.Option(help="Target register id (see profile).")] = None,
    context: Annotated[
        str | None, typer.Option(help="Preceding document text (full mode).")
    ] = None,
    source_locale: Annotated[str | None, typer.Option("--from-locale")] = None,
    target_locale: Annotated[str | None, typer.Option("--to-locale")] = None,
    file: Annotated[
        Path | None, typer.Option(exists=True, dir_okay=False, help="PDF/DOCX instead of TEXT.")
    ] = None,
    features: Annotated[str | None, typer.Option(help=FeaturesHelp + " Overrides --mode.")] = None,
    model: Annotated[
        str | None,
        typer.Option(help="LiteLLM model string instead of PARLANCE_LLM_MODEL for this call."),
    ] = None,
    glossary_csv: GlossaryCsvOption = None,
    memory_file: MemoryFileOption = None,
    as_json: Annotated[bool, typer.Option("--json", help="Print the full result as JSON.")] = False,
    quality_estimate: QualityEstimateOption = None,
    review_threshold: Annotated[
        float | None,
        typer.Option(
            min=0.0,
            max=1.0,
            help="Segments with a confidence below this need review "
            "(default PARLANCE_REVIEW_THRESHOLD, 0.7).",
        ),
    ] = None,
    refine_scope: Annotated[
        RefineScope | None,
        typer.Option(
            help="With --features ...,refine: critique and refine every segment (all) or only "
            "those the needs-review flag marks on the draft (needs_review; without "
            "--quality-estimate nearly every segment is flagged). Default "
            "PARLANCE_REFINE_SCOPE (all).",
        ),
    ] = None,
    dry_run: Annotated[
        bool, typer.Option(help="Print the prompt and matched terms; do not call a model.")
    ] = False,
) -> None:
    """Translate TEXT (or --file) and report terminology hits."""
    if (text is None) == (file is None):
        raise typer.BadParameter("Give either TEXT or --file, not both")
    variant = mode_variant(mode) if features is None else parse_feature_set(features)
    try:
        variant = with_model(variant, model)
    except ValueError as exc:
        raise typer.BadParameter(str(exc), param_hint="--model") from exc
    if features is not None and mode is not Mode.GLOSSARY:
        typer.secho(
            f"warning: --features overrides --mode {mode.value}; running {variant.label}",
            fg=typer.colors.YELLOW,
            err=True,
        )
    request = TranslationRequest(
        text=text or "",
        source_lang=source_lang,
        target_lang=target_lang,
        source_locale=source_locale,
        target_locale=target_locale,
        domain=domain,
        genre=genre,
        register_id=register,
        context_before=context,
        mode=mode,
        features=variant.feature_names,
        model=variant.model,
        review_threshold=review_threshold,
        refine_scope=refine_scope,
    )
    source: Source | None = DocumentSource(file) if file else None
    pipeline = build_or_exit(
        get_settings(),
        glossary_csv,
        machines=set() if dry_run else machines_for([variant]),
        memory_file=memory_file,
        models=[variant.model] if variant.model else [],
        tracer=NoopTracer() if dry_run else None,  # a local preview, nothing to trace
        quality_estimate=False if dry_run else quality_estimate,
    )

    if dry_run:
        try:
            prepared = pipeline.prepare(request, source)
        except DocumentSourceError as exc:  # unsupported, unreadable or scanned file
            typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
            raise typer.Exit(2) from exc
        typer.echo(f"# {prepared.pair} | {len(prepared.segments)} segments")
        typer.echo(f"# terms: {', '.join(t.term_id for t in prepared.terms) or '-'}")
        scores = ", ".join(f"{m.score:.2f}" for m in prepared.memory)
        typer.echo(
            f"# memory: {len(prepared.memory)} examples" + (f" ({scores})" if scores else "")
        )
        for note in document_context_notes(request, variant.features):
            typer.echo(f"# {note}")
        for note in genre_notes(
            genre, [resolve(request)], [target_lang]
        ):  # else in the result's warnings
            typer.secho(f"warning: {note}", fg=typer.colors.YELLOW, err=True)
        if prepared.prompt:
            typer.echo(f"# template: {prepared.prompt.template_id}\n")
            typer.echo(f"[system]\n{prepared.prompt.system}\n\n[user]\n{prepared.prompt.user}")
        return

    try:
        with flushing_traces(pipeline):
            result = pipeline.translate(request, source)
    except (ModelCallError, PipelineConfigError, UnknownModelError, DocumentSourceError) as exc:
        typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(2) from exc
    if as_json:
        typer.echo(result.model_dump_json(indent=2))
        return
    typer.echo(result.text)
    terms = result.terms
    cost = (
        (result.usage.pricing or "n/a")
        if result.usage.cost_usd is None
        else f"${result.usage.cost_usd:.5f}"
        + (" configured" if result.usage.pricing == "configured" else "")
    )
    typer.secho(
        f"\n[{result.mode} | {result.model} | {result.latency_ms} ms | "
        f"{result.usage.input_tokens}+{result.usage.output_tokens} tokens"
        + (
            f" ({result.usage.cache_read_input_tokens} cached)"
            if result.usage.cache_read_input_tokens
            else ""
        )
        + f" | {cost}]\n"
        f"[terms hit: {terms.hit or '-'} missed: {terms.missed or '-'} "
        f"forbidden: {terms.forbidden_used or '-'}]",
        fg=typer.colors.BRIGHT_BLACK,
        err=True,
    )
    for warning in result.warnings:
        typer.secho(f"warning: {warning}", fg=typer.colors.YELLOW, err=True)
    for line in _review_lines(result):
        typer.secho(line, fg=typer.colors.YELLOW, err=True)


def _review_lines(result: TranslationResult) -> list[str]:
    """The needs-review count, then one line per flagged segment with its reasons.

    Reasons already printed as a document warning (e.g. numbering lost) are not repeated.
    """
    if result.review is None:
        return []
    review = result.review
    lines = [
        f"review: {review.flagged} of {review.total} segments need a human "
        f"(confidence below {review.threshold:.2f})"
    ]
    for signal in result.segment_signals:
        reasons = [r for r in signal.reasons if r not in result.warnings]
        if signal.needs_review and reasons:
            confidence = "-" if signal.confidence is None else f"{signal.confidence:.2f}"
            lines.append(f"segment {signal.index + 1} ({confidence}): {'; '.join(reasons)}")
    return lines


app.command("translate-document")(translate_document_command)
app.command("download-ocr-models")(download_ocr_models)
app.command("eval")(evaluate)
app.command("eval-write-back")(evaluate_write_back)
app.command("translate-media")(translate_media)
app.command("eval-flagging")(evaluate_flagging)
app.command("eval-speed")(evaluate_speed)
app.command("eval-facts")(evaluate_facts)
app.command("eval-score")(evaluate_score)
app.command("eval-compare")(evaluate_compare)
app.command("eval-naturalness")(evaluate_naturalness)
app.command("eval-accept")(evaluate_accept)
app.command("eval-gate")(evaluate_gate)
app.command("download-speech-models")(download_speech_models)
app.add_typer(speech_app, name="speech-eval")
app.add_typer(experiments_app, name="experiments")
app.add_typer(judge_calibration_app, name="judge-calibration")


@app.command("ui")
def ui(
    port: Annotated[int, typer.Option(help="Port on 127.0.0.1; 0 picks a free one.")] = 0,
) -> None:
    """Open the Parlance UI in a desktop window (needs the `ui` extra). Close it to stop."""
    try:
        url = desktop.run_desktop(port=port)
    except desktop.DesktopUnavailableError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(1) from exc
    typer.echo(f"Closed the Parlance window ({url}).")


@app.command("serve")
def serve(
    host: Annotated[
        str, typer.Option(help="Interface to listen on. Keep the default: it is not secured.")
    ] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="Port to listen on.")] = 8000,
    reload: Annotated[bool, typer.Option(help="Restart on code changes (development).")] = False,
) -> None:
    """Serve the API and UI for a normal browser at http://<host>:<port>/ui."""
    typer.echo(f"Parlance UI: http://{host}:{port}/ui (Ctrl+C to stop)")
    desktop.serve(host=host, port=port, reload=reload)


if __name__ == "__main__":
    app()
