"""Audio/video source (PAR-90): offline, with a fake transcriber, no extra, no ffmpeg."""

import builtins
import wave
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from parlance import cli
from parlance.config import Settings
from parlance.profiles import LanguageProfile, get_profile
from parlance.sources.audio import (
    END_KEY,
    REPEATED_TEXT_WARNING,
    START_KEY,
    WARNING_KEY,
    AudioSource,
    FasterWhisperTranscriber,
    FfmpegMissingError,
    MediaSourceError,
    TranscriberUnavailableError,
    TranscriptSegment,
    block_times,
    build_transcriber,
    ffmpeg_extract_audio,
)
from parlance.subtitles import cli as subtitles_cli
from tests.fakes import FakeTranscriber

FIXTURE = Path(__file__).parents[1] / "fixtures" / "audio" / "two_utterances.wav"
SEGMENTS = [
    TranscriptSegment(0.25, 1.25, " กรมธรรม์นี้คุ้มครอง "),
    TranscriptSegment(1.75, 2.7499, "อุบัติเหตุ  ทุกกรณี"),
]


def _duration(path: Path) -> float:
    with wave.open(str(path), "rb") as wav:
        return wav.getnframes() / wav.getframerate()


def test_audio_fixture_becomes_caption_blocks_with_times() -> None:
    transcriber = FakeTranscriber(SEGMENTS)
    doc = AudioSource(FIXTURE, get_profile("th"), transcriber).load()

    assert doc.source_name == "two_utterances.wav"
    assert [(b.kind, b.text) for b in doc.blocks] == [
        ("caption", "กรมธรรม์นี้คุ้มครอง"),
        ("caption", "อุบัติเหตุ ทุกกรณี"),
    ]
    assert [b.metadata for b in doc.blocks] == [
        {START_KEY: "0.250", END_KEY: "1.250"},
        {START_KEY: "1.750", END_KEY: "2.750"},
    ]
    assert transcriber.calls == [("two_utterances.wav", "th")]
    assert all(block_times(b)[1] <= _duration(FIXTURE) for b in doc.blocks)


def test_segments_are_sorted_and_empty_ones_dropped() -> None:
    segments = [TranscriptSegment(2.0, 3.0, "second"), TranscriptSegment(0.0, 1.0, "first")]
    segments.append(TranscriptSegment(1.0, 2.0, "   "))
    doc = AudioSource(FIXTURE, get_profile("en"), FakeTranscriber(segments)).load()
    assert [b.text for b in doc.blocks] == ["first", "second"]
    assert [block_times(b) for b in doc.blocks] == [(0.0, 1.0), (2.0, 3.0)]


def test_transcriber_warning_is_kept_on_the_block() -> None:
    segment = TranscriptSegment(0.0, 1.0, "again again", warning=REPEATED_TEXT_WARNING)
    doc = AudioSource(FIXTURE, get_profile("en"), FakeTranscriber([segment])).load()
    assert doc.blocks[0].metadata[WARNING_KEY] == REPEATED_TEXT_WARNING


def test_invalid_time_span_is_refused() -> None:
    source = AudioSource(
        FIXTURE, get_profile("en"), FakeTranscriber([TranscriptSegment(2.0, 1.0, "x")])
    )
    with pytest.raises(MediaSourceError, match="invalid time span"):
        source.load()


def test_video_audio_is_extracted_first(tmp_path: Path) -> None:
    video = tmp_path / "call.mp4"
    video.write_bytes(b"not really a video")
    extracted: list[tuple[str, str]] = []

    def extract(source: Path, wav: Path) -> None:
        extracted.append((source.name, wav.suffix))
        wav.write_bytes(FIXTURE.read_bytes())

    transcriber = FakeTranscriber(SEGMENTS)
    doc = AudioSource(video, get_profile("th"), transcriber, extract_audio=extract).load()

    assert extracted == [("call.mp4", ".wav")]
    assert transcriber.calls == [("audio.wav", "th")]
    assert doc.source_name == "call.mp4"
    assert len(doc.blocks) == 2


def test_unsupported_and_missing_files(tmp_path: Path) -> None:
    text = tmp_path / "notes.txt"
    text.write_text("x", encoding="utf-8")
    with pytest.raises(MediaSourceError, match="Unsupported media type"):
        AudioSource(text, get_profile("en"), FakeTranscriber([])).load()
    with pytest.raises(MediaSourceError, match="No such file"):
        AudioSource(tmp_path / "gone.wav", get_profile("en"), FakeTranscriber([])).load()


def test_missing_ffmpeg_is_a_clear_error(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr("parlance.sources.audio.shutil.which", lambda _name: None)
    with pytest.raises(FfmpegMissingError, match="install ffmpeg"):
        ffmpeg_extract_audio(tmp_path / "call.mp4", tmp_path / "audio.wav")


def test_missing_extra_is_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    real_import = builtins.__import__

    def no_faster_whisper(name: str, *args: Any, **kwargs: Any) -> Any:
        if name.startswith("faster_whisper"):
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_faster_whisper)
    transcriber = FasterWhisperTranscriber()
    with pytest.raises(TranscriberUnavailableError, match="uv sync --extra audio"):
        transcriber.transcribe(FIXTURE, get_profile("en"))
    with pytest.raises(TranscriberUnavailableError, match="uv sync --extra audio"):
        transcriber.download(get_profile("en"))


def test_model_per_language_from_profile_unless_configured() -> None:
    settings = Settings(speech_to_text_models={"th": "large-v3"})
    transcriber = build_transcriber(settings)
    assert transcriber.model_for(get_profile("th")) == "large-v3"
    assert transcriber.model_for(get_profile("en")) == get_profile("en").speech_to_text_model


class _FakeWhisperSegment:
    def __init__(self, start: float, end: float, text: str, compression_ratio: float) -> None:
        self.start, self.end, self.text = start, end, text
        self.compression_ratio = compression_ratio


class _FakeWhisperModel:
    def __init__(self) -> None:
        self.kwargs: dict[str, Any] = {}

    def transcribe(self, path: str, **kwargs: Any) -> tuple[Any, None]:
        self.kwargs = kwargs
        segments = [
            _FakeWhisperSegment(0.0, 1.0, " hello", 1.2),
            _FakeWhisperSegment(1.0, 2.0, " la la la la la la", 3.1),
        ]
        return iter(segments), None


def test_faster_whisper_options_and_repetition_flag() -> None:
    transcriber = FasterWhisperTranscriber()
    model = _FakeWhisperModel()
    transcriber._loaded[transcriber.model_for(get_profile("en"))] = model

    segments = transcriber.transcribe(FIXTURE, get_profile("en"))

    assert model.kwargs["language"] == "en"
    assert model.kwargs["vad_filter"] is True
    assert model.kwargs["condition_on_previous_text"] is False
    assert [(s.text, s.warning) for s in segments] == [
        (" hello", None),
        (" la la la la la la", REPEATED_TEXT_WARNING),
    ]


class _RecordingDownloader(FasterWhisperTranscriber):
    def __init__(self) -> None:
        super().__init__()
        self.downloaded: list[str] = []

    def download(self, profile: LanguageProfile) -> Path:
        self.downloaded.append(profile.code)
        return Path("models") / profile.code


def test_download_speech_models_command(monkeypatch: pytest.MonkeyPatch) -> None:
    downloader = _RecordingDownloader()
    monkeypatch.setattr(subtitles_cli, "build_transcriber", lambda _settings: downloader)

    result = CliRunner().invoke(cli.app, ["download-speech-models", "--languages", "th, en"])

    assert result.exit_code == 0, result.output
    assert downloader.downloaded == ["th", "en"]
    unknown = CliRunner().invoke(cli.app, ["download-speech-models", "--languages", "xx"])
    assert unknown.exit_code == 1
