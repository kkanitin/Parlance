"""An audio or video file in, translated subtitles and a review transcript out (PAR-152).

The one entry point `parlance translate-media` and the UI's audio and video page share,
as `documents/service.py` is for documents, so they check the same file types and
limits, and name and write the same files. Steps: check the upload (type, size),
validate the request, measure the recording (refused over ``max_seconds`` before
anything is extracted or transcribed), transcribe it (`AudioSource`), and translate the
cues (`translate_captions`).

Errors raised here (all `MediaSourceError`) carry no customer text, so callers may
show them: `UnsupportedMediaError` (wrong type), `MediaTooLargeError` (over the size
limit), `RecordingTooLongError` (over the length limit), `TranscriberUnavailableError`
(the `audio` extra is missing) and its `SpeechModelMissingError` (models kept offline
and this one not downloaded), `FfmpegMissingError` (a video and no ffmpeg),
`NoSpeechError` (nothing was said) and `MediaSourceError` (unreadable audio). The file
name in a message is the path's own name, so a caller that must not echo the uploaded
name saves the upload under a generic one first.

A `MediaProgress` (the UI's background job, PAR-153) hears each step: the recording's
length, its turn at the transcriber (one recording at a time per process), the cue
count once transcribed, and every window of translated cues. Its ``should_stop`` is
the cancel switch: asked after transcription and before every model call, it ends the
run with `CaptionsCancelledError`.
"""

from contextlib import AbstractContextManager, nullcontext
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Protocol

from parlance.config import Settings
from parlance.documents.translate import validate_request
from parlance.models import TranslationRequest, Usage
from parlance.pipeline.runner import TranslationPipeline
from parlance.profiles import LanguageProfile, get_profile
from parlance.sources.audio import (
    MEDIA_SUFFIXES,
    AudioExtractor,
    AudioSource,
    DurationProbe,
    FasterWhisperTranscriber,
    MediaSourceError,
    Transcriber,
    ffmpeg_extract_audio,
    media_duration,
)
from parlance.subtitles.formats import (
    SubtitleCue,
    cue_warnings,
    to_srt,
    to_transcript,
    to_vtt,
)
from parlance.subtitles.translate import (
    WINDOW_CUES,
    CaptionsCancelledError,
    TranslatedCaptions,
    translate_captions,
)

SUPPORTED_SUFFIXES = tuple(sorted(MEDIA_SUFFIXES))
NO_SPEECH_MESSAGE = "no speech was found in the recording"


class UnsupportedMediaError(MediaSourceError):
    """Not one of the audio or video file types in `MEDIA_SUFFIXES`."""


class MediaTooLargeError(MediaSourceError):
    """Over the upload size limit."""


class NoSpeechError(MediaSourceError):
    """The transcriber found no speech, so there is nothing to translate."""


class MediaProgress(Protocol):
    """What a long-running caller hears while a recording is transcribed and translated."""

    def transcribing(self, seconds: float) -> None:
        """The recording is measured (``seconds`` long) and waits for its turn."""
        ...

    def transcriber_turn(self) -> AbstractContextManager[None]:
        """Held while transcribing: one recording at a time. May raise the cancel error."""
        ...

    def transcribed(self, cues: int) -> None:
        """Transcription ended with ``cues`` cues; the recording is no longer needed."""
        ...

    def window_done(self, so_far: TranslatedCaptions, total: int) -> None:
        """Another window of cues is translated (``so_far`` holds every cue and result)."""
        ...

    def should_stop(self) -> bool:
        """True once the caller wants no further model calls."""
        ...


class SubtitleFormat(StrEnum):
    SRT = "srt"
    VTT = "vtt"
    BOTH = "both"


class OutputKind(StrEnum):
    """A file the translation produces; the value is the download route's name."""

    SRT = "srt"
    VTT = "vtt"
    TRANSCRIPT = "transcript"


OUTPUT_SUFFIXES = {
    OutputKind.SRT: ".srt",
    OutputKind.VTT: ".vtt",
    OutputKind.TRANSCRIPT: ".transcript.txt",
}


def output_kinds(subtitle_format: SubtitleFormat) -> list[OutputKind]:
    """The subtitle files ``subtitle_format`` asks for, then the transcript (always)."""
    kinds = []
    if subtitle_format in (SubtitleFormat.SRT, SubtitleFormat.BOTH):
        kinds.append(OutputKind.SRT)
    if subtitle_format in (SubtitleFormat.VTT, SubtitleFormat.BOTH):
        kinds.append(OutputKind.VTT)
    return [*kinds, OutputKind.TRANSCRIPT]


def output_name(stem: str, target_code: str, kind: OutputKind) -> str:
    """``("call", "en", SRT)`` → ``"call.en.srt"``: how the CLI and the page name files."""
    return f"{stem}.{target_code}{OUTPUT_SUFFIXES[kind]}"


@dataclass(frozen=True)
class MediaLimits:
    max_bytes: int
    max_seconds: float

    @classmethod
    def from_settings(cls, settings: Settings) -> "MediaLimits":
        return cls(
            max_bytes=int(settings.media_max_mb * 1024 * 1024),
            max_seconds=settings.media_max_minutes * 60,
        )


@dataclass(frozen=True)
class MediaOptions:
    """Limits and back-ends for audio and video; tests inject a fake transcriber."""

    limits: MediaLimits
    transcriber: Transcriber
    extract_audio: AudioExtractor = ffmpeg_extract_audio
    measure: DurationProbe = media_duration
    window: int = WINDOW_CUES

    @classmethod
    def from_settings(cls, settings: Settings, transcriber: Transcriber) -> "MediaOptions":
        return cls(limits=MediaLimits.from_settings(settings), transcriber=transcriber)


@dataclass(frozen=True)
class MediaTranslation:
    """The translated cues, the files made from them and what the run cost."""

    source_code: str
    target_code: str
    duration: float  # seconds the recording plays
    translated: TranslatedCaptions
    outputs: dict[OutputKind, str]  # file content by kind, in `output_kinds` order
    transcriber: str  # e.g. "faster-whisper"
    speech_model: str | None  # the transcriber's model for the spoken language, if known
    checks: list[tuple[str, ...]]  # per cue: every reason to check it (incl. line count)

    @property
    def cues(self) -> list[SubtitleCue]:
        return self.translated.cues

    @property
    def calls(self) -> int:
        return len(self.translated.results)

    @property
    def usage(self) -> Usage:
        total = Usage()
        for result in self.translated.results:
            total = total + result.usage
        return total

    @property
    def cost(self) -> float:
        return sum(result.usage.cost_usd or 0.0 for result in self.translated.results)

    @property
    def untranslated(self) -> int:
        return self.translated.untranslated

    @property
    def to_check(self) -> int:
        """Cues with any reason to check them: the count the CLI and the page both show."""
        return sum(1 for reasons in self.checks if reasons)

    @property
    def nothing_translated(self) -> bool:
        """Every cue kept its source text: the subtitles would only repeat the speech."""
        return bool(self.cues) and self.untranslated == len(self.cues)

    @property
    def models(self) -> list[str]:
        """The translation models that answered, in first-use order."""
        return list(dict.fromkeys(result.model for result in self.translated.results))


def check_upload(filename: str, size: int, limits: MediaLimits) -> str:
    """The file's suffix, once its type and size are acceptable."""
    suffix = Path(filename).suffix.lower()
    if suffix not in MEDIA_SUFFIXES:
        raise UnsupportedMediaError(
            f"unsupported file type {suffix or '(none)'!r}; use an audio or video file "
            f"({', '.join(SUPPORTED_SUFFIXES)})"
        )
    if size > limits.max_bytes:
        raise MediaTooLargeError(
            f"the file is {size / 1024 / 1024:.1f} MB; the limit is "
            f"{limits.max_bytes / 1024 / 1024:.0f} MB"
        )
    return suffix


def translate_media(
    path: Path,
    request: TranslationRequest,
    pipeline: TranslationPipeline,
    options: MediaOptions,
    *,
    subtitle_format: SubtitleFormat = SubtitleFormat.SRT,
    progress: MediaProgress | None = None,
) -> MediaTranslation:
    """Transcribe ``path`` in ``request.source_lang`` and translate its cues.

    ``request.text`` and ``request.context_before`` are replaced per window. Raises the
    errors in the module docstring, and the pipeline's request errors (`RequestError`;
    no back-end: `PipelineConfigError`) before anything is transcribed.
    ``progress`` hears each step and can stop the run (`CaptionsCancelledError`);
    transcription itself cannot be interrupted, so a stop asked for during it takes
    effect when it ends, before any model call.
    """
    check_upload(path.name, path.stat().st_size, options.limits)
    validate_request(pipeline, request)
    source_profile = get_profile(request.source_lang)
    target_profile = get_profile(request.target_lang)
    source = AudioSource(
        path,
        source_profile,
        options.transcriber,
        options.extract_audio,
        max_seconds=options.limits.max_seconds,
        measure=options.measure,
    )
    duration = source.duration()
    if progress is not None:
        progress.transcribing(duration)
    turn = progress.transcriber_turn() if progress is not None else nullcontext()
    with turn:
        document = source.load()
    if progress is not None:
        progress.transcribed(len(document.blocks))
        if progress.should_stop():
            raise CaptionsCancelledError
    if not document.blocks:
        raise NoSpeechError(NO_SPEECH_MESSAGE)
    translated = translate_captions(
        pipeline,
        document,
        request,
        window=options.window,
        on_window=progress.window_done if progress is not None else None,
        stop=progress.should_stop if progress is not None else None,
    )
    return MediaTranslation(
        source_code=source_profile.code,
        target_code=target_profile.code,
        duration=duration,
        translated=translated,
        outputs=render_outputs(
            translated.cues, source_profile, target_profile, output_kinds(subtitle_format)
        ),
        transcriber=options.transcriber.name,
        speech_model=_speech_model(options.transcriber, source_profile),
        checks=[tuple(cue_warnings(cue, target_profile)) for cue in translated.cues],
    )


def render_outputs(
    cues: list[SubtitleCue],
    source: LanguageProfile,
    target: LanguageProfile,
    kinds: list[OutputKind],
) -> dict[OutputKind, str]:
    writers = {
        OutputKind.SRT: lambda: to_srt(cues, target),
        OutputKind.VTT: lambda: to_vtt(cues, target),
        OutputKind.TRANSCRIPT: lambda: to_transcript(cues, source, target),
    }
    return {kind: writers[kind]() for kind in kinds}


def _speech_model(transcriber: Transcriber, profile: LanguageProfile) -> str | None:
    if isinstance(transcriber, FasterWhisperTranscriber):
        return transcriber.model_for(profile)
    return None
