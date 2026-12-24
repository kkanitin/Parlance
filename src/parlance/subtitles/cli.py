"""``parlance translate-media`` and ``parlance download-speech-models``: audio and video.

`translate-media` goes through `subtitles/service.py: translate_media`, the same code as
the UI's audio and video page, so file types, limits and file names cannot differ.
"""

from dataclasses import replace
from pathlib import Path
from typing import Annotated

import typer

from parlance.cli_common import (
    DomainOption,
    GlossaryCsvOption,
    MemoryFileOption,
    build_or_exit,
    exit_if_off,
    flushing_traces,
)
from parlance.config import get_settings
from parlance.domains import DEFAULT_DOMAIN
from parlance.errors import RequestError
from parlance.models import Mode, TranslationRequest
from parlance.pipeline.modes import machines_for, mode_variant, with_model
from parlance.pipeline.runner import PipelineConfigError
from parlance.profiles import UnknownLanguageError, get_profile
from parlance.sources.audio import MediaSourceError, build_transcriber
from parlance.subtitles.service import (
    MediaOptions,
    SubtitleFormat,
    output_name,
)
from parlance.subtitles.service import (
    translate_media as translate_media_file,
)
from parlance.subtitles.translate import WINDOW_CUES

__all__ = ["SubtitleFormat", "download_speech_models", "translate_media"]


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
    warnings per cue. Files over PARLANCE_MEDIA_MAX_MB or PARLANCE_MEDIA_MAX_MINUTES are
    refused before transcription. Off unless PARLANCE_MEDIA_TRANSLATION_ENABLED=true.
    """
    settings = get_settings()
    exit_if_off(
        settings.media_translation_enabled,
        "audio and video translation",
        "PARLANCE_MEDIA_TRANSLATION_ENABLED",
    )
    try:
        source_profile, target_profile = get_profile(source_lang), get_profile(target_lang)
    except UnknownLanguageError as exc:
        raise typer.BadParameter(str(exc)) from exc
    variant = mode_variant(mode)
    try:
        variant = with_model(variant, model)
    except ValueError as exc:
        raise typer.BadParameter(str(exc), param_hint="--model") from exc
    pipeline = build_or_exit(
        settings,
        glossary_csv,
        machines=machines_for([variant]),
        memory_file=memory_file,
        models=[variant.model] if variant.model else [],
    )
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
    defaults = MediaOptions.from_settings(settings, build_transcriber(settings))
    options = replace(defaults, window=window)
    typer.echo(f"Transcribing {file.name} ({source_profile.name}) ...", err=True)
    try:
        with flushing_traces(pipeline):
            translation = translate_media_file(
                file,
                request,
                pipeline,
                options,
                subtitle_format=subtitle_format,
            )
    except MediaSourceError as exc:
        typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from exc
    except (PipelineConfigError, RequestError) as exc:
        typer.secho(f"error: {exc}", fg=typer.colors.RED, err=True)
        raise typer.Exit(2) from exc

    folder = output_dir or file.parent
    folder.mkdir(parents=True, exist_ok=True)
    for kind, content in translation.outputs.items():
        path = folder / output_name(file.stem, target_profile.code, kind)
        path.write_text(content, encoding="utf-8")
        typer.echo(f"Wrote {path}")

    typer.secho(
        f"[{len(translation.cues)} cues | {translation.calls} model calls | "
        f"${translation.cost:.5f} | {translation.untranslated} untranslated | "
        f"{translation.to_check} to check (see the transcript)]",
        fg=typer.colors.BRIGHT_BLACK,
        err=True,
    )
    for warning in translation.translated.warnings:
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
