"""Audio and video service (PAR-152): checks, limits, output names, error codes. Offline."""

import importlib.util
import struct
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi import HTTPException
from typer.testing import CliRunner

from parlance import cli
from parlance.api.dependencies import media_or_http_error
from parlance.config import get_settings
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import TranslationRequest
from parlance.pipeline.runner import TranslationPipeline
from parlance.profiles import LanguageProfile
from parlance.prompt_template import PromptBuilder
from parlance.sources.audio import (
    AUDIO_SETUP_HINT,
    REPEATED_TEXT_WARNING,
    FfmpegMissingError,
    MediaSourceError,
    RecordingTooLongError,
    SpeechModelMissingError,
    TranscriberUnavailableError,
    TranscriptSegment,
    duration_label,
    media_duration,
)
from parlance.subtitles import cli as subtitles_cli
from parlance.subtitles.formats import TOO_MANY_LINES_WARNING
from parlance.subtitles.service import (
    MediaLimits,
    MediaOptions,
    MediaTooLargeError,
    NoSpeechError,
    OutputKind,
    SubtitleFormat,
    UnsupportedMediaError,
    check_upload,
    output_kinds,
    output_name,
    translate_media,
)
from parlance.subtitles.translate import CaptionsCancelledError, TranslatedCaptions
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from tests.fakes import FakeChatModel, FakeTranscriber

# Both methods are off by default (PAR-246).
pytestmark = pytest.mark.usefixtures("translation_methods_on")

ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "tests" / "fixtures" / "audio" / "two_utterances.wav"
LIMITS = MediaLimits(max_bytes=5 * 1024 * 1024, max_seconds=600)
SEGMENTS = [TranscriptSegment(0.25, 1.25, "Hello there."), TranscriptSegment(1.75, 2.75, "Bye.")]
HAS_AV = importlib.util.find_spec("av") is not None


def _pipeline() -> TranslationPipeline:
    return TranslationPipeline(
        glossary=InMemoryGlossaryRepository([]),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(ROOT / "src" / "parlance" / "prompts"),
        chat_model=FakeChatModel(),
    )


def _request() -> TranslationRequest:
    return TranslationRequest(text="", source_lang="en", target_lang="th", mode="glossary")


class _Raising:
    name = "fake/broken"

    def __init__(self, error: Exception) -> None:
        self._error = error

    def transcribe(self, audio: Path, profile: LanguageProfile) -> list[TranscriptSegment]:
        raise self._error


class _Progress:
    """Records what a `MediaProgress` hears; ``stop_after`` stops after that many calls."""

    def __init__(self, stop_after_windows: int | None = None, stop_at_once: bool = False) -> None:
        self.events: list[tuple[str, object]] = []
        self._stop_after = stop_after_windows
        self._stop_at_once = stop_at_once

    def transcribing(self, seconds: float) -> None:
        self.events.append(("transcribing", seconds))

    @contextmanager
    def transcriber_turn(self) -> Iterator[None]:
        self.events.append(("turn", None))
        yield

    def transcribed(self, cues: int) -> None:
        self.events.append(("transcribed", cues))

    def window_done(self, so_far: TranslatedCaptions, total: int) -> None:
        self.events.append(("window", (len(so_far.cues), total, len(so_far.results))))

    def should_stop(self) -> bool:
        windows = sum(1 for name, _ in self.events if name == "window")
        return self._stop_at_once or (self._stop_after is not None and windows >= self._stop_after)


# --- upload checks, names ---------------------------------------------------------------


def test_check_upload_accepts_media_and_refuses_other_types_and_sizes() -> None:
    assert check_upload("Call.MP3", 10, LIMITS) == ".mp3"
    with pytest.raises(UnsupportedMediaError, match=r"'.docx'"):
        check_upload("notes.docx", 10, LIMITS)
    with pytest.raises(UnsupportedMediaError, match=r"\(none\)"):
        check_upload("recording", 10, LIMITS)
    with pytest.raises(MediaTooLargeError, match="the limit is 5 MB"):
        check_upload("call.wav", LIMITS.max_bytes + 1, LIMITS)


def test_output_names_follow_the_cli() -> None:
    assert output_kinds(SubtitleFormat.SRT) == [OutputKind.SRT, OutputKind.TRANSCRIPT]
    assert output_kinds(SubtitleFormat.BOTH) == [
        OutputKind.SRT,
        OutputKind.VTT,
        OutputKind.TRANSCRIPT,
    ]
    assert output_name("call", "en", OutputKind.SRT) == "call.en.srt"
    assert output_name("call", "en", OutputKind.TRANSCRIPT) == "call.en.transcript.txt"


def test_limits_come_from_settings() -> None:
    from parlance.config import Settings  # noqa: PLC0415

    limits = MediaLimits.from_settings(Settings(media_max_mb=2, media_max_minutes=1.5))
    assert limits == MediaLimits(max_bytes=2 * 1024 * 1024, max_seconds=90)
    defaults = MediaLimits.from_settings(Settings())
    assert defaults == MediaLimits(max_bytes=1024 * 1024 * 1024, max_seconds=7200)


# --- recording length --------------------------------------------------------------------


def test_media_duration_reads_a_pcm_wav_without_the_audio_extra() -> None:
    assert media_duration(FIXTURE) == pytest.approx(3.0, abs=0.5)


def test_media_duration_refuses_a_wav_that_is_not_one(tmp_path: Path) -> None:
    fake = tmp_path / "fake.wav"
    fake.write_bytes(b"ID3 an mp3 named .wav")
    with pytest.raises(MediaSourceError, match="not a readable WAV"):
        media_duration(fake)


@pytest.mark.skipif(HAS_AV, reason="checks the message when the audio extra is missing")
def test_a_wav_the_standard_library_cannot_read_needs_pyav(tmp_path: Path) -> None:
    # A RIFF/WAVE header with a 32-bit float format chunk (format tag 3): `wave` refuses it.
    fmt = struct.pack("<HHIIHH", 3, 1, 16000, 64000, 4, 32)
    data = b"\x00" * 64
    body = b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt
    body += b"data" + struct.pack("<I", len(data)) + data
    wav = tmp_path / "float.wav"
    wav.write_bytes(b"RIFF" + struct.pack("<I", len(body)) + body)

    with pytest.raises(TranscriberUnavailableError, match="extra audio"):
        media_duration(wav)


@pytest.mark.skipif(HAS_AV, reason="checks the message when the audio extra is missing")
def test_other_audio_needs_pyav_to_be_measured(tmp_path: Path) -> None:
    mp3 = tmp_path / "call.mp3"
    mp3.write_bytes(b"ID3")
    with pytest.raises(TranscriberUnavailableError) as raised:
        media_duration(mp3)
    assert str(raised.value) == AUDIO_SETUP_HINT


def test_duration_labels() -> None:
    assert duration_label(8040) == "2 h 14 min"
    assert duration_label(7200) == "2 h"
    assert duration_label(95) == "1 min 35 s"
    assert duration_label(1) == "1 s"


def test_a_long_video_is_refused_before_its_audio_is_extracted(tmp_path: Path) -> None:
    video = tmp_path / "talk.mp4"
    video.write_bytes(b"\x00")
    extracted: list[Path] = []
    transcriber = FakeTranscriber(SEGMENTS)
    options = MediaOptions(
        MediaLimits(max_bytes=1024, max_seconds=60),
        transcriber,
        extract_audio=lambda v, _w: extracted.append(v),
        measure=lambda _p: 8040.0,
    )

    with pytest.raises(RecordingTooLongError, match="runs for 2 h 14 min; the limit is 1 min"):
        translate_media(video, _request(), _pipeline(), options)

    assert extracted == []
    assert transcriber.calls == []


# --- translate_media ---------------------------------------------------------------------


def test_translate_media_reports_length_cues_cost_and_checks() -> None:
    transcriber = FakeTranscriber(
        [
            *SEGMENTS,
            TranscriptSegment(3.0, 4.0, "yes yes", warning=REPEATED_TEXT_WARNING),
            TranscriptSegment(4.0, 9.0, " ".join(["policy"] * 40)),
        ]
    )
    progress = _Progress()

    translation = translate_media(
        FIXTURE,
        _request(),
        _pipeline(),
        MediaOptions(LIMITS, transcriber, window=2),
        subtitle_format=SubtitleFormat.BOTH,
        progress=progress,
    )

    # Each step in order, then one report per window of two cues.
    assert progress.events == [
        ("transcribing", pytest.approx(translation.duration)),
        ("turn", None),
        ("transcribed", 4),
        ("window", (2, 4, 1)),
        ("window", (4, 4, 2)),
    ]
    assert translation.source_code == "en"
    assert translation.target_code == "th"
    assert len(translation.cues) == 4
    assert translation.calls == 2
    assert translation.cost == pytest.approx(0.002)
    assert translation.models == ["fake/echo"]
    assert translation.transcriber == "fake/transcriber"
    assert translation.speech_model is None
    assert list(translation.outputs) == [OutputKind.SRT, OutputKind.VTT, OutputKind.TRANSCRIPT]
    # Cues to check include the line-count warning the transcript adds.
    assert translation.checks[2] == (REPEATED_TEXT_WARNING,)
    assert translation.checks[3] == (TOO_MANY_LINES_WARNING,)
    assert translation.to_check == 2
    assert not translation.nothing_translated


def test_a_stop_ends_the_run_before_the_next_model_call() -> None:
    chat = FakeChatModel()
    pipeline = TranslationPipeline(
        glossary=InMemoryGlossaryRepository([]),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(ROOT / "src" / "parlance" / "prompts"),
        chat_model=chat,
    )
    segments = [TranscriptSegment(i, i + 0.5, f"Line {i}.") for i in range(6)]
    options = MediaOptions(LIMITS, FakeTranscriber(segments), window=2)

    with pytest.raises(CaptionsCancelledError):
        translate_media(FIXTURE, _request(), pipeline, options, progress=_Progress(1))

    assert len(chat.prompts) == 1  # the first window only


def test_a_stop_during_transcription_ends_before_any_model_call() -> None:
    chat = FakeChatModel()
    pipeline = TranslationPipeline(
        glossary=InMemoryGlossaryRepository([]),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(ROOT / "src" / "parlance" / "prompts"),
        chat_model=chat,
    )
    transcriber = FakeTranscriber(SEGMENTS)
    progress = _Progress(stop_at_once=True)

    with pytest.raises(CaptionsCancelledError):
        translate_media(
            FIXTURE, _request(), pipeline, MediaOptions(LIMITS, transcriber), progress=progress
        )

    assert transcriber.calls  # transcription itself cannot be interrupted
    assert ("transcribed", 2) in progress.events
    assert chat.prompts == []


def test_no_speech_raises_before_any_model_call() -> None:
    chat = FakeChatModel()
    pipeline = TranslationPipeline(
        glossary=InMemoryGlossaryRepository([]),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(ROOT / "src" / "parlance" / "prompts"),
        chat_model=chat,
    )
    with pytest.raises(NoSpeechError):
        translate_media(FIXTURE, _request(), pipeline, MediaOptions(LIMITS, FakeTranscriber([])))
    assert chat.prompts == []


def test_a_request_error_is_raised_before_transcribing() -> None:
    transcriber = FakeTranscriber(SEGMENTS)
    bad = _request().model_copy(update={"register_id": "no_such_register"})
    with pytest.raises(ValueError, match="no_such_register"):
        translate_media(FIXTURE, bad, _pipeline(), MediaOptions(LIMITS, transcriber))
    assert transcriber.calls == []


# --- error codes: each MediaSourceError subclass before the base class --------------------


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (SpeechModelMissingError("model x missing"), 503),
        (TranscriberUnavailableError(AUDIO_SETUP_HINT), 503),
        (FfmpegMissingError("talk.mp4 is a video"), 503),
        (MediaSourceError("Could not transcribe recording.wav: RuntimeError"), 422),
    ],
)
def test_transcriber_errors_map_to_their_status(error: Exception, status: int) -> None:
    options = MediaOptions(LIMITS, _Raising(error))
    with pytest.raises(HTTPException) as raised:
        media_or_http_error(
            _pipeline(), options, FIXTURE, _request(), subtitle_format=SubtitleFormat.SRT
        )
    assert raised.value.status_code == status
    assert raised.value.__cause__ is error


@pytest.mark.parametrize(
    ("options", "path_name", "status", "cause"),
    [
        (MediaOptions(LIMITS, FakeTranscriber(SEGMENTS)), "notes.docx", 415, UnsupportedMediaError),
        (
            MediaOptions(MediaLimits(max_bytes=10, max_seconds=600), FakeTranscriber(SEGMENTS)),
            "call.wav",
            413,
            MediaTooLargeError,
        ),
        (
            MediaOptions(
                MediaLimits(max_bytes=LIMITS.max_bytes, max_seconds=1), FakeTranscriber([])
            ),
            "call.wav",
            413,
            RecordingTooLongError,
        ),
        (MediaOptions(LIMITS, FakeTranscriber([])), "call.wav", 422, NoSpeechError),
    ],
)
def test_upload_and_content_errors_map_to_their_status(
    tmp_path: Path, options: MediaOptions, path_name: str, status: int, cause: type
) -> None:
    path = tmp_path / path_name
    path.write_bytes(FIXTURE.read_bytes())
    with pytest.raises(HTTPException) as raised:
        media_or_http_error(
            _pipeline(), options, path, _request(), subtitle_format=SubtitleFormat.SRT
        )
    assert raised.value.status_code == status
    assert isinstance(raised.value.__cause__, cause)


def test_an_unexpected_error_is_a_500_that_logs_only_its_type(
    caplog: pytest.LogCaptureFixture,
) -> None:
    options = MediaOptions(LIMITS, _Raising(RuntimeError("secret spoken words")))
    with pytest.raises(HTTPException) as raised:
        media_or_http_error(
            _pipeline(), options, FIXTURE, _request(), subtitle_format=SubtitleFormat.SRT
        )
    assert raised.value.status_code == 500
    assert "secret" not in caplog.text
    assert "RuntimeError" in caplog.text


# --- the CLI uses the same limits --------------------------------------------------------


def test_translate_media_cli_refuses_a_recording_over_the_length_limit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    transcriber = FakeTranscriber(SEGMENTS)
    monkeypatch.setattr(subtitles_cli, "build_transcriber", lambda _settings: transcriber)
    monkeypatch.setattr(subtitles_cli, "build_or_exit", lambda *_a, **_k: _pipeline())
    monkeypatch.setenv("PARLANCE_MEDIA_MAX_MINUTES", "0.01")  # 0.6 s
    get_settings.cache_clear()
    try:
        result = CliRunner().invoke(
            cli.app,
            [
                "translate-media",
                str(FIXTURE),
                "--from",
                "en",
                "--to",
                "th",
                "--output-dir",
                str(tmp_path),
            ],
        )
    finally:
        get_settings.cache_clear()

    assert result.exit_code == 1
    assert "the limit is 1 s" in result.output
    assert transcriber.calls == []
    assert list(tmp_path.iterdir()) == []
