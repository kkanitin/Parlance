"""``parlance speech-eval ...``: transcription and translation quality apart (PAR-92)."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

import httpx
import typer

from parlance import __version__
from parlance.cli_common import (
    GlossaryCsvOption,
    MemoryFileOption,
    build_or_exit,
    flushing_traces,
    new_run_dir,
    run_id,
)
from parlance.config import PROJECT_ROOT, get_settings
from parlance.eval.dataset import dataset_sha256
from parlance.eval.speech import (
    SpeechSampleError,
    load_speech_sample,
    run_speech_eval,
    write_speech_run,
)
from parlance.eval.speech_sample import prepare_sample
from parlance.models import Mode, TranslationRequest
from parlance.pipeline.modes import mode_variant, with_model
from parlance.pipeline.runner import PipelineConfigError, UnknownModelError
from parlance.profiles import get_profile
from parlance.sources.audio import MediaSourceError, build_transcriber

speech_app = typer.Typer(
    help="Measure transcription and translation quality apart (PAR-92).", no_args_is_help=True
)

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
    pipeline = build_or_exit(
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
        with flushing_traces(pipeline):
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
    run_dir = new_run_dir(settings.runs_dir, f"{run_id(started)}-speech")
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
