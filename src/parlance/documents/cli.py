"""``parlance translate-document`` and ``parlance download-ocr-models``."""

from pathlib import Path
from typing import Annotated

import typer

from parlance.cli_common import (
    FeaturesHelp,
    GlossaryCsvOption,
    MemoryFileOption,
    build_or_exit,
    exit_if_off,
    flushing_traces,
    parse_feature_set,
)
from parlance.config import get_settings
from parlance.documents.service import DocumentLimits, OcrOptions, translate_file
from parlance.models import Mode, TranslationRequest
from parlance.pipeline.modes import machines_for, mode_variant, with_model
from parlance.pipeline.runner import PipelineConfigError
from parlance.sources.base import DocumentSourceError
from parlance.sources.ocr import OcrUnavailableError, RapidOcrEngine, build_ocr_engine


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
        typer.Option(
            help="document = full + a document summary + neighbouring blocks, translated one "
            "block at a time (ADR 0013); full uses the heading path and previous block only."
        ),
    ] = Mode.DOCUMENT,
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
    window_size: Annotated[
        int | None,
        typer.Option(
            min=1,
            help="With the window feature: blocks shown before and after each one "
            "[default: PARLANCE_WINDOW_SIZE]. The window translates blocks one at a time.",
        ),
    ] = None,
) -> None:
    """Translate a DOCX, PDF or page image into a DOCX that keeps its layout, plus a report.

    A DOCX keeps its styles, numbering and tables; a PDF is rebuilt from its
    structure (headings, clauses, tables). Scanned PDFs and PNG/JPG images are read
    by OCR (`uv sync --extra ocr`). Off unless PARLANCE_DOCUMENT_TRANSLATION_ENABLED=true.
    """
    settings = get_settings()
    exit_if_off(
        settings.document_translation_enabled,
        "document translation",
        "PARLANCE_DOCUMENT_TRANSLATION_ENABLED",
    )
    variant = mode_variant(mode) if features is None else parse_feature_set(features)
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
    out = out or file.with_name(f"{file.stem}.{target_lang}.docx")
    if out.resolve() == file.resolve():
        raise typer.BadParameter("--out must not overwrite the input file", param_hint="--out")
    report_path = report_path or out.with_name(f"{out.name}.report.json")
    pipeline = build_or_exit(
        settings,
        glossary_csv,
        machines=machines_for([variant]),
        memory_file=memory_file,
        models=[variant.model] if variant.model else [],
    )
    try:
        with flushing_traces(pipeline):
            result = translate_file(
                file.read_bytes(),
                file.name,
                request,
                pipeline,
                DocumentLimits.from_settings(settings),
                concurrency=concurrency or settings.document_concurrency,
                prefer_docling=docling,
                ocr=OcrOptions(build_ocr_engine(settings), settings.ocr_dpi),
                window_size=window_size or settings.window_size,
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
    for warning in report.document_warnings:
        typer.secho(f"warning: {warning}", fg=typer.colors.YELLOW, err=True)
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
