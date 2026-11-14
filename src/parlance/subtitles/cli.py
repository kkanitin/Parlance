"""``parlance translate-media`` and ``parlance download-speech-models``: audio and video."""

from enum import StrEnum
from pathlib import Path
from typing import Annotated

import typer

from parlance.cli_common import (
    DomainOption,
    GlossaryCsvOption,
    MemoryFileOption,
    build_or_exit,
    flushing_traces,
)
from parlance.config import get_settings
from parlance.domains import DEFAULT_DOMAIN
from parlance.models import Mode, TranslationRequest
from parlance.pipeline.modes import mode_variant, with_model
from parlance.pipeline.runner import PipelineConfigError, UnknownModelError
from parlance.profiles import UnknownLanguageError, get_profile
from parlance.sources.audio import AudioSource, MediaSourceError, build_transcriber
from parlance.subtitles.formats import to_srt, to_transcript, to_vtt
from parlance.subtitles.translate import WINDOW_CUES, translate_captions


class SubtitleFormat(StrEnum):
    SRT = "srt"
    VTT = "vtt"
    BOTH = "both"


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
    pipeline = build_or_exit(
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
        with flushing_traces(pipeline):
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
