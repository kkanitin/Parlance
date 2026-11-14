"""Parlance command-line interface."""

import json
import platform
import subprocess
import sys
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from enum import StrEnum
from importlib.metadata import version as package_version
from pathlib import Path
from typing import Annotated

import httpx
import typer

from parlance import __version__
from parlance.config import PROJECT_ROOT, Settings, get_settings
from parlance.corpus.cli import dataset_app
from parlance.corpus.manifest import load_manifest
from parlance.corpus.subset import subset_info
from parlance.db import get_engine
from parlance.documents.service import DocumentLimits, OcrOptions, translate_file
from parlance.domains import DEFAULT_DOMAIN
from parlance.eval.dataset import (
    DatasetError,
    EvalItem,
    dataset_sha256,
    label_problems,
    load_dataset,
)
from parlance.eval.flagging import (
    BAD_CHRF_BELOW,
    DEFAULT_TARGET_RECALL,
    DEFAULT_THRESHOLDS,
    flagging_rows,
    held_out_rows,
    quality_coverage,
    render_flagging,
)
from parlance.eval.metrics import CometUnavailableError, comet_scores
from parlance.eval.progress import ProgressReporter
from parlance.eval.report import write_run
from parlance.eval.runner import DEFAULT_BACKOFF, LEAKAGE_RULE, ItemResult, run_eval
from parlance.eval.significance import DEFAULT_SEED, SignificanceConfig
from parlance.eval.speech import (
    SpeechSampleError,
    load_speech_sample,
    run_speech_eval,
    write_speech_run,
)
from parlance.eval.speech_sample import prepare_sample
from parlance.eval.writeback import render_write_back_report, run_write_back_experiment
from parlance.glossary.importer import GlossaryImportError, read_glossary_csv, reverse_terms
from parlance.glossary.repository import PostgresGlossaryRepository
from parlance.markdown_translation.cli import markdown_app
from parlance.models import GlossaryTerm, LangPair, Mode, TranslationRequest, TranslationResult
from parlance.pipeline.factory import build_glossary, build_memory, build_pipeline, memory_source
from parlance.pipeline.modes import (
    ABLATION_MODES,
    Variant,
    feature_variant,
    mode_variant,
    parse_mode_variant,
    with_model,
    without_domain,
)
from parlance.pipeline.runner import (
    ModelCallError,
    PipelineConfigError,
    TranslationPipeline,
    UnknownModelError,
)
from parlance.profiles import UnknownLanguageError, get_profile
from parlance.sources.audio import AudioSource, MediaSourceError, build_transcriber
from parlance.sources.base import DocumentSourceError, Source
from parlance.sources.document import DocumentSource
from parlance.sources.ocr import OcrUnavailableError, RapidOcrEngine, build_ocr_engine
from parlance.subtitles.formats import to_srt, to_transcript, to_vtt
from parlance.subtitles.translate import WINDOW_CUES, translate_captions
from parlance.terminology_qa.cli import qa
from parlance.tracing import NoopTracer, Tracer, TracingConfigError
from parlance.translation_memory.cli import review_app
from parlance.translation_memory.embedder import EmbedderUnavailableError, build_embedder
from parlance.translation_memory.importer import (
    TranslationMemoryImportError,
    read_memory_file,
    reverse_entries,
)
from parlance.translation_memory.repository import (
    EmptyTranslationMemoryRepository,
    InMemoryTranslationMemoryRepository,
    PostgresTranslationMemoryRepository,
    TranslationMemoryRepository,
)
from parlance.translators.google_translate import GoogleTranslateError
from parlance.translators.local import describe_local_model, model_endpoint
from parlance.ui import desktop

app = typer.Typer(help="Context-aware translation for regulated industries.", no_args_is_help=True)
glossary_app = typer.Typer(help="Manage glossaries.", no_args_is_help=True)
app.add_typer(glossary_app, name="glossary")
memory_app = typer.Typer(help="Manage the translation memory.", no_args_is_help=True)
app.add_typer(memory_app, name="memory")
app.add_typer(dataset_app, name="dataset")
app.add_typer(review_app, name="review")
app.add_typer(markdown_app, name="markdown")
app.command("qa")(qa)

GlossaryCsvOption = Annotated[
    Path | None,
    typer.Option(
        "--glossary-csv",
        exists=True,
        dir_okay=False,
        help="Read the glossary from this CSV (both directions) instead of Postgres.",
    ),
]
FeaturesHelp = (
    "Custom LLM feature set instead of a named mode, e.g. glossary,memory "
    "(domain, glossary, register, context, memory)."
)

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
DomainOption = Annotated[
    str,
    typer.Option(help='Glossary/TM domain; "" = no domain (no glossary or memory).'),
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
    models: list[str] | None = None,
    tracer: Tracer | None = None,
    quality_estimate: bool | None = None,
) -> TranslationPipeline:
    try:
        return build_pipeline(
            settings,
            glossary_csv=glossary_csv,
            with_google=with_google,
            memory_file=memory_file,
            memory=memory,
            models=models or [],
            tracer=tracer,
            quality_estimate=quality_estimate,
        )
    except (GoogleTranslateError, EmbedderUnavailableError, TracingConfigError) as exc:
        typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(2) from exc
    except TranslationMemoryImportError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc


def _run_id(started: datetime) -> str:
    """Names the run directory and, when tracing, the run's trace session."""
    return started.strftime("%Y%m%dT%H%M%SZ")


def _new_run_dir(parent: Path, name: str) -> Path:
    """Create and return ``parent/name``, or ``name-2``, ``name-3``... if it exists.

    Two runs started in the same second (e.g. one per test set, side by side) would
    otherwise share a directory, and the last to finish would overwrite the other.
    """
    parent.mkdir(parents=True, exist_ok=True)
    suffix = 1
    while True:
        candidate = parent / (name if suffix == 1 else f"{name}-{suffix}")
        try:
            candidate.mkdir()
        except FileExistsError:
            suffix += 1
            continue
        return candidate


def _announce_run(variants: list[Variant], items: int, *, ablation: bool, concurrency: int) -> None:
    labels = ", ".join(v.label for v in variants)
    typer.echo(
        f"{'Ablation: ' if ablation else ''}{len(variants)} modes ({labels}) x {items} items "
        f"= about {len(variants) * items} model calls (one per item; retries not counted)"
        + (f", {concurrency} at a time" if concurrency > 1 else ""),
        err=True,
    )


@contextmanager
def _flushing_traces(pipeline: TranslationPipeline) -> Iterator[None]:
    """Send the run's trace spans at the end, even when it fails (those matter most)."""
    try:
        yield
    finally:
        pipeline.flush_traces()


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


QualityEstimateOption = Annotated[
    bool | None,
    typer.Option(
        "--quality-estimate/--no-quality-estimate",
        help="Rate each segment with the LLM judge (one extra call; PARLANCE_JUDGE_MODEL). "
        "Default: PARLANCE_QUALITY_ESTIMATE (off).",
    ),
]


@app.command()
def translate(
    text: Annotated[str | None, typer.Argument(help="Text to translate.")] = None,
    source_lang: Annotated[str, typer.Option("--from", help="Source language, e.g. en")] = "en",
    target_lang: Annotated[str, typer.Option("--to", help="Target language, e.g. th")] = "th",
    mode: Annotated[
        Mode, typer.Option(help="plain | glossary | full | google | full-minus-<feature>")
    ] = Mode.GLOSSARY,
    domain: DomainOption = DEFAULT_DOMAIN,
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
    dry_run: Annotated[
        bool, typer.Option(help="Print the prompt and matched terms; do not call a model.")
    ] = False,
) -> None:
    """Translate TEXT (or --file) and report terminology hits."""
    if (text is None) == (file is None):
        raise typer.BadParameter("Give either TEXT or --file, not both")
    variant = mode_variant(mode) if features is None else _parse_feature_set(features)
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
        register_id=register,
        context_before=context,
        mode=mode,
        features=variant.feature_names,
        model=variant.model,
        review_threshold=review_threshold,
    )
    source: Source | None = DocumentSource(file) if file else None
    pipeline = _build_or_exit(
        get_settings(),
        glossary_csv,
        with_google=variant.features.engine == "machine" and not dry_run,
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
        if prepared.prompt:
            typer.echo(f"# template: {prepared.prompt.template_id}\n")
            typer.echo(f"[system]\n{prepared.prompt.system}\n\n[user]\n{prepared.prompt.user}")
        return

    try:
        with _flushing_traces(pipeline):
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


@app.command("translate-document")
def translate_document_command(
    file: Annotated[
        Path,
        typer.Argument(exists=True, dir_okay=False, help="DOCX, PDF, PNG or JPG to translate."),
    ],
    source_lang: Annotated[str, typer.Option("--from", help="Source language, e.g. en")] = "en",
    target_lang: Annotated[str, typer.Option("--to", help="Target language, e.g. th")] = "th",
    out: Annotated[
        Path | None,
        typer.Option("--out", dir_okay=False, help="Translated DOCX [default: <FILE>.<to>.docx]"),
    ] = None,
    report_path: Annotated[
        Path | None,
        typer.Option("--report", dir_okay=False, help="Report JSON [default: <out>.report.json]"),
    ] = None,
    mode: Annotated[
        Mode,
        typer.Option(help="full uses document context (headings, previous block); see translate"),
    ] = Mode.FULL,
    domain: Annotated[str, typer.Option(help="Glossary/TM domain.")] = "insurance",
    register: Annotated[str | None, typer.Option(help="Target register id (see profile).")] = None,
    source_locale: Annotated[str | None, typer.Option("--from-locale")] = None,
    target_locale: Annotated[str | None, typer.Option("--to-locale")] = None,
    features: Annotated[str | None, typer.Option(help=FeaturesHelp + " Overrides --mode.")] = None,
    model: Annotated[
        str | None,
        typer.Option(help="LiteLLM model string instead of PARLANCE_LLM_MODEL."),
    ] = None,
    glossary_csv: GlossaryCsvOption = None,
    memory_file: MemoryFileOption = None,
    concurrency: Annotated[
        int | None,
        typer.Option(
            min=1, help="Blocks translated at once [default: PARLANCE_DOCUMENT_CONCURRENCY]"
        ),
    ] = None,
    docling: Annotated[
        bool,
        typer.Option(help="Read PDF structure with Docling when installed (--extra docs)."),
    ] = True,
) -> None:
    """Translate a DOCX, PDF or page image into a DOCX that keeps its layout, plus a report.

    A DOCX keeps its styles, numbering and tables; a PDF is rebuilt from its
    structure (headings, clauses, tables). Scanned PDFs and PNG/JPG images are read
    by OCR (`uv sync --extra ocr`).
    """
    variant = mode_variant(mode) if features is None else _parse_feature_set(features)
    try:
        variant = with_model(variant, model)
    except ValueError as exc:
        raise typer.BadParameter(str(exc), param_hint="--model") from exc
    request = TranslationRequest(
        text="",
        source_lang=source_lang,
        target_lang=target_lang,
        source_locale=source_locale,
        target_locale=target_locale,
        domain=domain,
        register_id=register,
        mode=mode,
        features=variant.feature_names,
        model=variant.model,
    )
    settings = get_settings()
    out = out or file.with_name(f"{file.stem}.{target_lang}.docx")
    if out.resolve() == file.resolve():
        raise typer.BadParameter("--out must not overwrite the input file", param_hint="--out")
    report_path = report_path or out.with_name(f"{out.name}.report.json")
    pipeline = _build_or_exit(
        settings,
        glossary_csv,
        with_google=variant.features.engine == "machine",
        memory_file=memory_file,
        models=[variant.model] if variant.model else [],
    )
    try:
        with _flushing_traces(pipeline):
            result = translate_file(
                file.read_bytes(),
                file.name,
                request,
                pipeline,
                DocumentLimits.from_settings(settings),
                concurrency=concurrency or settings.document_concurrency,
                prefer_docling=docling,
                ocr=OcrOptions(build_ocr_engine(settings), settings.ocr_dpi),
            )
    except (DocumentSourceError, PipelineConfigError, ValueError) as exc:
        typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(2) from exc

    out.write_bytes(result.docx)
    report_path.write_text(result.report.model_dump_json(indent=2) + "\n", encoding="utf-8")
    report = result.report
    cost = "n/a" if report.usage.cost_usd is None else f"${report.usage.cost_usd:.5f}"
    accuracy = "-" if report.term_accuracy is None else f"{report.term_accuracy:.0%}"
    typer.echo(f"{out}\n{report_path}")
    typer.secho(
        f"[{report.mode} | {report.model or '-'} | blocks: {report.translated} translated, "
        f"{report.skipped} skipped, {report.failed} failed | term accuracy {accuracy} | "
        f"{report.usage.input_tokens}+{report.usage.output_tokens} tokens | {cost}]",
        fg=typer.colors.BRIGHT_BLACK,
        err=True,
    )
    if report.ocr_blocks:
        typer.secho(
            f"note: {report.ocr_blocks} blocks were read by OCR; check them against the scan",
            fg=typer.colors.YELLOW,
            err=True,
        )
    if report.unread_pages:
        pages = ", ".join(map(str, report.unread_pages))
        typer.secho(
            f"warning: pages with no text were not read (no OCR installed): {pages}",
            fg=typer.colors.YELLOW,
            err=True,
        )
    if report.failed:
        indices = ", ".join(str(f.index) for f in report.failed_blocks)
        typer.secho(
            f"warning: {report.failed} blocks failed and were left untranslated: {indices}",
            fg=typer.colors.YELLOW,
            err=True,
        )


@app.command("download-ocr-models")
def download_ocr_models() -> None:
    """Download the OCR models (Thai and Latin) now, into PARLANCE_OCR_MODELS_DIR if set.

    Run it once while online; with PARLANCE_OCR_MODELS_DIR set, OCR then works offline.
    """
    settings = get_settings()
    engine = build_ocr_engine(settings)
    if not isinstance(engine, RapidOcrEngine):
        typer.secho(
            "error: OCR is not installed or is off: run `uv sync --extra ocr` "
            "and leave PARLANCE_OCR unset",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(2)
    try:
        engine.prepare()
    except OcrUnavailableError as exc:
        typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(2) from exc
    where = settings.ocr_models_dir or "RapidOCR's package directory"
    typer.echo(f"OCR models ready in {where}")


def _parse_modes(value: str) -> list[Variant]:
    """Named modes, each optionally on a model: ``plain,full@ollama_chat/qwen3:8b``."""
    try:
        return [parse_mode_variant(m) for m in value.split(",") if m.strip()]
    except ValueError as exc:
        raise typer.BadParameter(str(exc), param_hint="--modes") from exc


def _parse_feature_set(value: str) -> Variant:
    try:
        return feature_variant(value.split(","))
    except ValueError as exc:
        raise typer.BadParameter(str(exc), param_hint="--features") from exc


def _variants(
    modes: str | None,
    feature_sets: list[str],
    ablation: bool,
    models: list[str] | None = None,
    no_domain: str | None = None,
) -> list[Variant]:
    """Named modes then custom sets, without duplicate labels; plain,glossary by default.

    ``no_domain`` names modes to run again with no domain (``full`` → ``full-no-domain``).
    With ``models``, every LLM variant on the default model also runs on each of
    those models (``full`` → ``full`` and ``full@<model>``), so the run compares them.
    """
    if ablation and modes is not None:
        raise typer.BadParameter("use either --modes or --ablation", param_hint="--ablation")
    if modes is None and not feature_sets and not ablation:
        modes = "plain,glossary"
    variants = [mode_variant(m) for m in ABLATION_MODES] if ablation else _parse_modes(modes or "")
    variants += [_parse_feature_set(value) for value in feature_sets]
    if no_domain is not None:
        try:
            variants += [without_domain(v) for v in _parse_modes(no_domain)]
        except ValueError as exc:
            raise typer.BadParameter(str(exc), param_hint="--no-domain") from exc
    on_default = [v for v in variants if v.model is None and v.features.engine == "llm"]
    for model in models or []:
        try:
            variants += [with_model(v, model) for v in on_default]
        except ValueError as exc:
            raise typer.BadParameter(str(exc), param_hint="--models") from exc
    return list({v.label: v for v in variants}.values())


def _eval_glossary(items: list[EvalItem], glossary_csv: Path | None) -> list[GlossaryTerm]:
    """Every term an item's pair and domain can use; warns about bad expected_terms labels."""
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
    return list(glossary.values())


def _git_sha() -> str | None:
    try:
        sha = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],  # noqa: S607 - git from PATH
            capture_output=True,
            text=True,
            check=True,
            cwd=PROJECT_ROOT,
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "status", "--porcelain", "--untracked-files=no"],  # noqa: S607 - git from PATH
            capture_output=True,
            text=True,
            check=True,
            cwd=PROJECT_ROOT,
        ).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return None
    return f"{sha}-dirty" if dirty else sha


def _dataset_version(test_set: Path) -> str | None:
    """``<dataset>@<version>`` from a manifest (sources.json) next to the test set, if any."""
    manifest_path = test_set.parent / "sources.json"
    if not manifest_path.exists():
        return None
    manifest = load_manifest(manifest_path)
    return f"{manifest.dataset}@{manifest.version}"


@app.command("eval")
def evaluate(
    test_set: Annotated[
        Path, typer.Option("--set", exists=True, dir_okay=False, help="Test set JSONL.")
    ],
    modes: Annotated[
        str | None,
        typer.Option(help="Comma-separated modes (default plain,glossary unless --features)."),
    ] = None,
    feature_sets: Annotated[
        list[str] | None,
        typer.Option("--features", help=FeaturesHelp + " Repeat for several sets."),
    ] = None,
    ablation: Annotated[
        bool,
        typer.Option(
            help="Run glossary, full and every full-minus-<feature> mode; the summary then "
            "reports each feature's contribution. Replaces --modes."
        ),
    ] = False,
    models: Annotated[
        str | None,
        typer.Option(
            help="Comma-separated LiteLLM model strings to compare with PARLANCE_LLM_MODEL: "
            "every LLM mode also runs as <mode>@<model>. Or name one per mode in --modes, "
            "e.g. full,full@ollama_chat/qwen3:8b."
        ),
    ] = None,
    no_domain: Annotated[
        str | None,
        typer.Option(
            "--no-domain",
            help="Comma-separated modes to run again with no domain (no glossary or memory, "
            "neutral register), e.g. full → full-no-domain; the summary compares each with "
            "its mode. Term accuracy is still scored against the item's domain.",
        ),
    ] = None,
    glossary_csv: GlossaryCsvOption = None,
    memory_file: MemoryFileOption = None,
    out_dir: Annotated[Path | None, typer.Option("--out", help="Runs directory.")] = None,
    limit: Annotated[int | None, typer.Option(help="Only the first N items.")] = None,
    comet: Annotated[bool, typer.Option(help="Also score COMET (needs --extra comet).")] = False,
    bootstrap_resamples: Annotated[
        int, typer.Option(help="Paired bootstrap resamples for confidence intervals.")
    ] = 1000,
    permutation_trials: Annotated[
        int, typer.Option(help="Approximate randomization trials for p-values.")
    ] = 10000,
    seed: Annotated[
        int, typer.Option(help="Seed for resampling; recorded in the manifest.")
    ] = DEFAULT_SEED,
    quiet: Annotated[
        bool,
        typer.Option(help="No per-item progress lines (warnings and errors still print)."),
    ] = False,
    concurrency: Annotated[
        int,
        typer.Option(
            min=1,
            help="Model calls in flight at once. Results are written in item order and are "
            "the same as with 1 (the default); only the order of progress lines changes.",
        ),
    ] = 1,
    quality_estimate: QualityEstimateOption = None,
) -> None:
    """Translate a test set in each mode; write results, summary table and manifest."""
    model_list = [m.strip() for m in models.split(",") if m.strip()] if models else None
    variants = _variants(modes, feature_sets or [], ablation, model_list, no_domain)
    try:
        significance = SignificanceConfig(
            bootstrap_resamples=bootstrap_resamples,
            permutation_trials=permutation_trials,
            seed=seed,
        )
    except ValueError as exc:
        raise typer.BadParameter(str(exc)) from exc
    try:
        items = load_dataset(test_set)[:limit]
    except DatasetError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc

    settings = get_settings()
    glossary = _eval_glossary(items, glossary_csv)

    uses_memory = any(v.features.memory for v in variants) and settings.memory_limit > 0
    # Modes without the memory feature never touch Postgres or load an embedder.
    memory: TranslationMemoryRepository = (
        _build_memory_or_exit(settings, memory_file, glossary_csv)
        if uses_memory
        else EmptyTranslationMemoryRepository()
    )
    pipeline = _build_or_exit(
        settings,
        glossary_csv,
        with_google=any(v.features.engine == "machine" for v in variants),
        memory=memory,
        models=[v.model for v in variants if v.model],
        quality_estimate=quality_estimate,
    )
    memory_snapshot = memory.snapshot()
    uses_llm = any(v.features.engine == "llm" for v in variants)
    variant_models = {
        v.label: v.model or settings.llm_model for v in variants if v.features.engine == "llm"
    }

    reporter = ProgressReporter(total=len(variants) * len(items))

    def progress(r: ItemResult) -> None:
        line = reporter.line(r)  # always counted, so --quiet changes nothing but output
        if not quiet:
            typer.echo(line, err=True)

    _announce_run(variants, len(items), ablation=ablation, concurrency=concurrency)
    started = datetime.now(UTC)
    with _flushing_traces(pipeline):
        results = run_eval(
            items,
            variants,
            pipeline.translate,
            glossary,
            progress,
            concurrency=concurrency,
            tracer=pipeline.tracer,
            run_id=_run_id(started),
        )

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
        "dataset_version": _dataset_version(test_set),
        # A smaller fixed test set (`dataset subset`): name, size, source, seed; else None.
        "subset": subset_info(test_set),
        "items": len(items),
        "review_status": dict(Counter(i.review_status or "none" for i in items)),
        "origins": sorted({i.origin for i in items}),
        "modes": [v.label for v in variants],
        # Model calls in flight at once (--concurrency); results are in item order either way.
        "concurrency": concurrency,
        # Calls retried after a rate limit (HTTP 429), and the backoff used (PAR-54).
        "rate_limit_retries": sum(r.rate_limit_retries for r in results),
        "rate_limit_backoff": asdict(DEFAULT_BACKOFF),
        # Exact flags per mode / feature set, so the run can be reproduced.
        "feature_sets": {v.label: asdict(v.features) for v in variants},
        # Variants whose requests had no domain (`--no-domain`); scored on the item's domain.
        "no_domain_variants": [v.label for v in variants if v.no_domain],
        "llm_model": settings.llm_model,
        "llm_temperature": settings.llm_temperature,
        # Scheme, host and port only (no credentials or path); None = a cloud provider's
        # default endpoint. An Ollama model without one records Ollama's default.
        "llm_endpoint": model_endpoint(settings.llm_model, settings.llm_api_base),
        # Digest and quantization when a local server reports them (Ollama), else None.
        "llm_model_details": describe_local_model(settings.llm_model, settings.llm_api_base)
        if uses_llm
        else None,
        # The model each LLM variant ran on; a `<mode>@<model>` label names a non-default one.
        "variant_models": variant_models,
        # Every model the run used, with its endpoint and (Ollama) weights.
        "llm_models": {
            model: {
                "endpoint": model_endpoint(model, settings.api_base_for(model)),
                "details": describe_local_model(model, settings.api_base_for(model)),
                # Extra litellm.completion arguments (PARLANCE_LLM_COMPLETION_PARAMS).
                "completion_params": settings.completion_params_for(model),
            }
            for model in dict.fromkeys(variant_models.values())
        },
        # Rates for models LiteLLM has no price for; each summary row's `pricing`
        # says which source its costs came from (provider, configured, not priced).
        "pricing": {
            "usd_per_1k_input_tokens": settings.llm_usd_per_1k_input_tokens,
            "usd_per_1k_output_tokens": settings.llm_usd_per_1k_output_tokens,
            "applies_to": "models without a LiteLLM price (a 0.0 price for a local model "
            "counts as none)",
        },
        "prompt_template": pipeline.prompt_template_id if uses_llm else None,
        # Reference-free quality estimate per segment (PAR-65); None when it was off.
        "quality_estimate": pipeline.quality_estimator_info,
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
            "numpy": package_version("numpy"),
            "pythainlp": package_version("pythainlp"),
        },
    }
    run_dir = _new_run_dir(out_dir or settings.runs_dir, _run_id(started))
    write_run(run_dir, results, manifest, significance)
    typer.echo((run_dir / "summary.md").read_text(encoding="utf-8"))
    typer.echo(f"Wrote {run_dir}")
    if all(r.error for r in results):
        typer.secho("Every item failed; see results.jsonl", fg=typer.colors.RED, err=True)
        raise typer.Exit(1)


if __name__ == "__main__":
    app()


@app.command("eval-write-back")
def evaluate_write_back(
    test_set: Annotated[
        Path, typer.Option("--set", exists=True, dir_okay=False, help="Test set JSONL.")
    ],
    memory_file: Annotated[
        Path,
        typer.Option(
            "--memory-file",
            exists=True,
            dir_okay=False,
            help="Translation memory (.csv/.jsonl) both conditions start from.",
        ),
    ],
    glossary_csv: GlossaryCsvOption = None,
    review_fraction: Annotated[
        float, typer.Option(help="Share of each document's units written back as reviewed.")
    ] = 0.5,
    concurrency: Annotated[int, typer.Option(min=1, help="Model calls in flight at once.")] = 1,
    out_dir: Annotated[Path | None, typer.Option("--out", help="Runs directory.")] = None,
    seed: Annotated[int, typer.Option(help="Seed for resampling.")] = DEFAULT_SEED,
) -> None:
    """Measure review write-back: does memory with reviewed earlier units help later ones?

    Splits the test set by unit (both directions of a clause together), writes the
    first part's references back as reviewed translations, then translates the rest
    in full mode with and without them and compares item by item. Memory is held in
    memory (from --memory-file); nothing is written to Postgres.
    """
    try:
        items = load_dataset(test_set)
    except DatasetError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc
    settings = get_settings()
    glossary = _eval_glossary(items, glossary_csv)
    memories = [_build_memory_or_exit(settings, memory_file, glossary_csv) for _ in range(2)]
    baseline_memory, write_back_memory = memories
    if not isinstance(write_back_memory, InMemoryTranslationMemoryRepository):
        raise typer.BadParameter("needs a memory file", param_hint="--memory-file")
    pipelines = [
        _build_or_exit(settings, glossary_csv, with_google=False, memory=memory)
        for memory in memories
    ]
    snapshot_before = write_back_memory.snapshot()
    significance = SignificanceConfig(seed=seed)
    reporter = ProgressReporter(total=2 * len(items))  # an upper bound: one part is translated

    started = datetime.now(UTC)
    with _flushing_traces(pipelines[0]), _flushing_traces(pipelines[1]):
        run = run_write_back_experiment(
            items,
            baseline_translate=pipelines[0].translate,
            write_back_translate=pipelines[1].translate,
            write_back_memory=write_back_memory,
            glossary=glossary,
            review_fraction=review_fraction,
            concurrency=concurrency,
            significance=significance,
            request_id=_run_id(started),
            on_progress=lambda r: typer.echo(reporter.line(r), err=True),
        )
    manifest = {
        "experiment": "write-back (PAR-63)",
        "started_at": started.isoformat(timespec="seconds"),
        "finished_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "dataset": test_set.as_posix(),
        "dataset_sha256": dataset_sha256(test_set),
        "dataset_version": _dataset_version(test_set),
        "review_status": dict(Counter(i.review_status or "none" for i in items)),
        "split": {
            "rule": "units (item id without direction) in test set order; the first "
            "review_fraction of each document's units is written back",
            "review_fraction": review_fraction,
            "reviewed_items": len(run.split.reviewed),
            "evaluated_items": len(run.split.evaluated),
            "reviewed_item_ids": [i.id for i in run.split.reviewed],
        },
        "write_back": dict(Counter(o.status for o in run.review_outcomes)),
        "llm_model": settings.llm_model,
        "llm_temperature": settings.llm_temperature,
        "prompt_template": pipelines[0].prompt_template_id,
        "glossary_source": glossary_csv.as_posix() if glossary_csv else "postgres",
        "translation_memory": {
            "source": memory_file.as_posix(),
            "limit": settings.memory_limit,
            "min_score": settings.memory_min_score,
            "snapshot_without": baseline_memory.snapshot(),
            "snapshot_before_write_back": snapshot_before,
            "snapshot_with": write_back_memory.snapshot(),
            "leakage_rule": LEAKAGE_RULE,
        },
        "concurrency": concurrency,
        "significance": significance.to_manifest(),
        "git_sha": _git_sha(),
        "versions": {"parlance": __version__, "python": platform.python_version()},
        "summary": [row.model_dump() for row in run.rows],
    }
    header = [
        f"# Review write-back experiment — {manifest['started_at']}",
        "",
        f"- Dataset: `{test_set.as_posix()}` (version `{manifest['dataset_version']}`, "
        f"sha256 `{str(manifest['dataset_sha256'])[:12]}`)",
        f"- LLM: `{settings.llm_model}`; mode `full`; prompt `{manifest['prompt_template']}`",
        f"- Memory: `{memory_file.as_posix()}` + {len(run.split.reviewed)} reviewed entries "
        f"(write-back condition only); limit {settings.memory_limit}, "
        f"min score {settings.memory_min_score}; leakage guard on",
        f"- Git: `{manifest['git_sha']}`",
    ]
    run_dir = _new_run_dir(out_dir or settings.runs_dir, f"{_run_id(started)}-write-back")
    run_dir.mkdir(parents=True, exist_ok=True)
    with (run_dir / "results.jsonl").open("w", encoding="utf-8") as handle:
        for r in run.results:
            handle.write(r.model_dump_json() + "\n")
    (run_dir / "comparisons.json").write_text(
        json.dumps([c.model_dump() for c in run.comparisons], indent=2), encoding="utf-8"
    )
    (run_dir / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    summary = render_write_back_report(run, header)
    (run_dir / "summary.md").write_text(summary, encoding="utf-8")
    typer.echo(summary)
    typer.echo(f"Wrote {run_dir}")


class SubtitleFormat(StrEnum):
    SRT = "srt"
    VTT = "vtt"
    BOTH = "both"


@app.command("translate-media")
def translate_media(
    file: Annotated[Path, typer.Argument(exists=True, dir_okay=False, help="Audio or video file.")],
    source_lang: Annotated[str, typer.Option("--from", help="Spoken language, e.g. th")],
    target_lang: Annotated[str, typer.Option("--to", help="Subtitle language, e.g. en")],
    subtitle_format: Annotated[
        SubtitleFormat, typer.Option("--format", help="srt | vtt | both")
    ] = SubtitleFormat.SRT,
    output_dir: Annotated[
        Path | None, typer.Option(file_okay=False, help="Where to write (default: next to FILE).")
    ] = None,
    mode: Annotated[
        Mode, typer.Option(help="plain | glossary | full (adds the previous cues as context)")
    ] = Mode.GLOSSARY,
    domain: DomainOption = DEFAULT_DOMAIN,
    register: Annotated[str | None, typer.Option(help="Target register id (see profile).")] = None,
    model: Annotated[
        str | None,
        typer.Option(help="LiteLLM model string instead of PARLANCE_LLM_MODEL."),
    ] = None,
    window: Annotated[
        int, typer.Option(min=1, help="Cues per model call (neighbours give context).")
    ] = WINDOW_CUES,
    glossary_csv: GlossaryCsvOption = None,
    memory_file: MemoryFileOption = None,
) -> None:
    """Transcribe FILE, translate it, and write subtitles plus a review transcript.

    Needs the `audio` extra (and ffmpeg for video). Writes <name>.<to>.srt/.vtt with the
    source's cue times and <name>.<to>.transcript.txt with source, translation and
    warnings per cue.
    """
    try:
        source_profile, target_profile = get_profile(source_lang), get_profile(target_lang)
    except UnknownLanguageError as exc:
        raise typer.BadParameter(str(exc)) from exc
    variant = mode_variant(mode)
    try:
        variant = with_model(variant, model)
    except ValueError as exc:
        raise typer.BadParameter(str(exc), param_hint="--model") from exc
    settings = get_settings()
    pipeline = _build_or_exit(
        settings,
        glossary_csv,
        with_google=variant.features.engine == "machine",
        memory_file=memory_file,
        models=[variant.model] if variant.model else [],
    )
    typer.echo(f"Transcribing {file.name} ({source_profile.name}) ...", err=True)
    try:
        document = AudioSource(file, source_profile, build_transcriber(settings)).load()
    except MediaSourceError as exc:
        typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc
    if not document.blocks:
        typer.secho("error: no speech found in the file", fg=typer.colors.RED, err=True)
        raise typer.Exit(1)
    request = TranslationRequest(
        text="",
        source_lang=source_lang,
        target_lang=target_lang,
        domain=domain,
        register_id=register,
        mode=mode,
        features=variant.feature_names,
        model=variant.model,
    )
    typer.echo(f"Translating {len(document.blocks)} cues ...", err=True)
    try:
        with _flushing_traces(pipeline):
            translated = translate_captions(pipeline, document, request, window=window)
    except (PipelineConfigError, UnknownModelError) as exc:
        typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(2) from exc

    folder = output_dir or file.parent
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{file.stem}.{target_profile.code}"
    outputs: dict[str, str] = {}
    if subtitle_format in (SubtitleFormat.SRT, SubtitleFormat.BOTH):
        outputs[f"{stem}.srt"] = to_srt(translated.cues, target_profile)
    if subtitle_format in (SubtitleFormat.VTT, SubtitleFormat.BOTH):
        outputs[f"{stem}.vtt"] = to_vtt(translated.cues, target_profile)
    outputs[f"{stem}.transcript.txt"] = to_transcript(
        translated.cues, source_profile, target_profile
    )
    for name, content in outputs.items():
        (folder / name).write_text(content, encoding="utf-8")
        typer.echo(f"Wrote {folder / name}")

    flagged = sum(1 for cue in translated.cues if cue.warnings)
    cost = sum(r.usage.cost_usd or 0.0 for r in translated.results)
    typer.secho(
        f"[{len(translated.cues)} cues | {len(translated.results)} model calls | "
        f"${cost:.5f} | {translated.untranslated} untranslated | {flagged} with warnings "
        "(see the transcript)]",
        fg=typer.colors.BRIGHT_BLACK,
        err=True,
    )
    for warning in translated.warnings:
        typer.secho(f"warning: {warning}", fg=typer.colors.YELLOW, err=True)


speech_app = typer.Typer(
    help="Measure transcription and translation quality apart (PAR-92).", no_args_is_help=True
)
app.add_typer(speech_app, name="speech-eval")
SPEECH_SAMPLE = PROJECT_ROOT / "data" / "public" / "speech-v0.1" / "sample.jsonl"
SPEECH_AUDIO = PROJECT_ROOT / "data" / "raw" / "fleurs"


@speech_app.command("prepare")
def speech_prepare(
    sample: Annotated[
        Path, typer.Option(help="sample.jsonl (written if missing).")
    ] = SPEECH_SAMPLE,
    audio_dir: Annotated[Path, typer.Option(help="Where the audio goes.")] = SPEECH_AUDIO,
) -> None:
    """Fetch the FLEURS recordings the sample lists and verify their checksums."""
    try:
        prepare_sample(sample, audio_dir, log=lambda line: typer.echo(line, err=True))
    except (httpx.HTTPError, OSError, ValueError) as exc:
        typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc


@speech_app.command("run")
def speech_run(
    sample: Annotated[Path, typer.Option(exists=True, dir_okay=False)] = SPEECH_SAMPLE,
    audio_dir: Annotated[Path, typer.Option(file_okay=False)] = SPEECH_AUDIO,
    mode: Annotated[Mode, typer.Option(help="Translation mode for both transcripts.")] = Mode.PLAIN,
    model: Annotated[
        str | None, typer.Option(help="LiteLLM model string instead of PARLANCE_LLM_MODEL.")
    ] = None,
    limit: Annotated[int | None, typer.Option(min=1, help="Only the first N items.")] = None,
    glossary_csv: GlossaryCsvOption = None,
    memory_file: MemoryFileOption = None,
) -> None:
    """Transcribe each recording, score it, translate both transcripts, write runs/<id>-speech/.

    Needs the `audio` extra and `speech-eval prepare` first. Makes two translation calls
    per recording (human and model transcript).
    """
    try:
        items = load_speech_sample(sample)[:limit]
    except SpeechSampleError as exc:
        typer.secho(str(exc), fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc
    variant = mode_variant(mode)
    try:
        variant = with_model(variant, model)
    except ValueError as exc:
        raise typer.BadParameter(str(exc), param_hint="--model") from exc
    settings = get_settings()
    pipeline = _build_or_exit(
        settings,
        glossary_csv,
        with_google=variant.features.engine == "machine",
        memory_file=memory_file,
        models=[variant.model] if variant.model else [],
    )
    transcriber = build_transcriber(settings)
    request = TranslationRequest(
        text="",
        source_lang="en",
        target_lang="th",
        mode=mode,
        features=variant.feature_names,
        model=variant.model,
    )
    started = datetime.now(UTC)
    typer.echo(f"{len(items)} recordings x 2 translations", err=True)
    try:
        with _flushing_traces(pipeline):
            results = run_speech_eval(
                items,
                audio_dir,
                transcriber,
                pipeline,
                request,
                on_item=lambda done, total: typer.echo(f"  {done}/{total}", err=True),
            )
    except MediaSourceError as exc:
        typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc
    except (PipelineConfigError, UnknownModelError) as exc:
        typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(2) from exc
    run_dir = _new_run_dir(settings.runs_dir, f"{_run_id(started)}-speech")
    languages = sorted({item.source_lang for item in items})
    summary = write_speech_run(
        run_dir,
        results,
        {
            "started_at": started.isoformat(),
            "finished_at": datetime.now(UTC).isoformat(),
            "sample": (
                sample.relative_to(PROJECT_ROOT) if sample.is_relative_to(PROJECT_ROOT) else sample
            ).as_posix(),
            "sample_sha256": dataset_sha256(sample),
            "items": len(items),
            "review_status": items[0].review_status if items else "",
            "transcriber": transcriber.name,
            "models": {code: transcriber.model_for(get_profile(code)) for code in languages},
            "speech_to_text_device": settings.speech_to_text_device,
            "mode": variant.label,
            "llm_model": variant.model or settings.llm_model,
            "parlance_version": __version__,
        },
    )
    typer.echo(summary)
    typer.echo(f"Wrote {run_dir}")


@app.command("eval-flagging")
def evaluate_flagging(
    run_dir: Annotated[
        Path,
        typer.Argument(exists=True, file_okay=False, help="An eval run directory (results.jsonl)."),
    ],
    thresholds: Annotated[
        str, typer.Option(help="Comma-separated confidence thresholds to evaluate.")
    ] = ",".join(f"{t:g}" for t in DEFAULT_THRESHOLDS),
    bad_chrf: Annotated[
        float, typer.Option(help="An item whose sentence chrF is below this is bad.")
    ] = BAD_CHRF_BELOW,
    tune_set: Annotated[
        Path | None,
        typer.Option(
            exists=True,
            dir_okay=False,
            help="Choose the threshold on these items (a test set JSONL, e.g. the S subset) "
            "and report it on the other items.",
        ),
    ] = None,
    target_recall: Annotated[
        float,
        typer.Option(min=0.0, max=1.0, help="Share of bad items the chosen threshold must catch."),
    ] = DEFAULT_TARGET_RECALL,
) -> None:
    """Flag rate vs bad items caught per threshold, from a run's stored segment signals.

    No model call: decisions are re-made from results.jsonl. Writes flagging.md and
    flagging.json into the run directory.
    """
    try:
        levels = [float(t) for t in thresholds.split(",") if t.strip()]
    except ValueError as exc:
        raise typer.BadParameter(str(exc), param_hint="--thresholds") from exc
    results_file = run_dir / "results.jsonl"
    if not results_file.is_file():
        typer.secho(f"error: no results.jsonl in {run_dir}", fg=typer.colors.RED, err=True)
        raise typer.Exit(1)
    with results_file.open(encoding="utf-8") as handle:
        results = [ItemResult.model_validate_json(line) for line in handle if line.strip()]
    rows = flagging_rows(results, levels, bad_chrf)
    if not rows:
        typer.secho(
            "error: no item has segment signals (a run written before PAR-64?)",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(1)
    held_out = (
        held_out_rows(
            results,
            {item.id for item in load_dataset(tune_set)},
            levels,
            bad_chrf,
            target_recall,
        )
        if tune_set is not None
        else []
    )
    coverage = quality_coverage(results, bad_chrf)
    text = "\n".join(render_flagging(rows, bad_chrf, held_out, coverage)).strip() + "\n"
    (run_dir / "flagging.md").write_text(text, encoding="utf-8")
    (run_dir / "flagging.json").write_text(
        json.dumps(
            {
                "bad_chrf_below": bad_chrf,
                "thresholds": levels,
                "tune_set": tune_set.as_posix() if tune_set else None,
                "target_recall": target_recall if tune_set else None,
                "rows": [row.model_dump() for row in rows],
                "held_out": [row.model_dump() for row in held_out],
                "quality_coverage": [c.model_dump() for c in coverage],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    typer.echo(text)
    typer.echo(f"Wrote {run_dir / 'flagging.md'} and flagging.json")


@app.command("download-speech-models")
def download_speech_models(
    languages: Annotated[
        str, typer.Option("--languages", help="Comma-separated source languages.")
    ] = "th,en",
) -> None:
    """Fetch the speech-to-text model of each language (needs the `audio` extra).

    Into PARLANCE_SPEECH_TO_TEXT_MODELS_DIR when set (then transcription never downloads),
    otherwise into the Hugging Face cache.
    """
    transcriber = build_transcriber(get_settings())
    for code in [c.strip() for c in languages.split(",") if c.strip()]:
        try:
            profile = get_profile(code)
            typer.echo(f"{code}: {transcriber.model_for(profile)} ...")
            typer.echo(f"{code}: {transcriber.download(profile)}")
        except (UnknownLanguageError, MediaSourceError) as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(1) from exc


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
