"""Audio and video input: speech-to-text with timestamps (PAR-90).

A `Transcriber` turns an audio file into timed `TranscriptSegment`s; `AudioSource` turns
those into one ``Block(kind="caption")`` per segment, with the times in
``Block.metadata`` (``start`` / ``end``, seconds with millisecond precision as text), so
translation, glossary and memory work unchanged and a subtitle writer can read the
times on the way out.

Video is reduced to a 16 kHz mono WAV with ffmpeg first (`extract_audio`); audio files
go to the transcriber as they are (faster-whisper decodes them with PyAV).

The recording's length is measured before anything is extracted or transcribed
(`media_duration`: stdlib `wave` for a PCM WAV, PyAV otherwise), so a recording over
``max_seconds`` is refused (`RecordingTooLongError`) without minutes of work.

The real transcriber is `FasterWhisperTranscriber` (``uv sync --extra audio``:
faster-whisper on CTranslate2, no torch), imported lazily. The model per language comes
from the language profile's ``speech_to_text_model`` unless
``PARLANCE_SPEECH_TO_TEXT_MODELS`` overrides it (PAR-89 chose the defaults).
"""

import shutil
import subprocess
import tempfile
import threading
import wave
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from parlance.config import Settings
from parlance.profiles import LanguageProfile
from parlance.sources.base import Block, Document

AUDIO_SETUP_HINT = "install speech-to-text with `uv sync --extra audio`"
FFMPEG_HINT = "install ffmpeg and put it on PATH (https://ffmpeg.org/download.html)"

AUDIO_SUFFIXES = frozenset({".wav", ".mp3", ".m4a", ".flac", ".ogg", ".opus", ".aac", ".wma"})
VIDEO_SUFFIXES = frozenset({".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"})
MEDIA_SUFFIXES = AUDIO_SUFFIXES | VIDEO_SUFFIXES

START_KEY = "start"  # Block.metadata: segment start, seconds ("12.340")
END_KEY = "end"  # Block.metadata: segment end, seconds
WARNING_KEY = "transcription_warning"  # Block.metadata: why a segment may be wrong
REPEATED_TEXT_WARNING = "repeated text: the transcript may repeat or invent words here"
# Text that zlib-compresses this well is usually a decoding loop. Whisper uses 2.4, but
# Thai (3 UTF-8 bytes per character) compresses better: correct Thai transcripts in the
# PAR-89 sample reached 2.49, looping ones 2.69-5.37, English at most 1.54.
REPETITION_COMPRESSION_RATIO = 2.6


class MediaSourceError(RuntimeError):
    """The audio or video file cannot be read or transcribed."""


class TranscriberUnavailableError(MediaSourceError):
    """Speech-to-text is needed but the `audio` extra is not installed."""


class SpeechModelMissingError(TranscriberUnavailableError):
    """Models are kept offline (`speech_to_text_models_dir`) and this one is not there."""


class FfmpegMissingError(MediaSourceError):
    """A video needs ffmpeg to extract its audio, and ffmpeg is not on PATH."""


class RecordingTooLongError(MediaSourceError):
    """The recording runs longer than the configured limit."""

    def __init__(self, seconds: float, max_seconds: float) -> None:
        super().__init__(
            f"the recording runs for {duration_label(seconds)}; "
            f"the limit is {duration_label(max_seconds)}"
        )
        self.seconds = seconds
        self.max_seconds = max_seconds


@dataclass(frozen=True)
class TranscriptSegment:
    """One stretch of speech: times in seconds from the start of the file."""

    start: float
    end: float
    text: str
    warning: str | None = None


class Transcriber(Protocol):
    """Speech-to-text for one audio file in a known language."""

    name: str

    def transcribe(self, audio: Path, profile: LanguageProfile) -> list[TranscriptSegment]:
        """Segments in time order."""
        ...


AudioExtractor = Callable[[Path, Path], None]  # (video, wav to write)
DurationProbe = Callable[[Path], float]  # seconds of an audio or video file


def duration_label(seconds: float) -> str:
    """``8040`` → ``"2 h 14 min"``, ``95`` → ``"1 min 35 s"``, ``7200`` → ``"2 h"``."""
    total = round(seconds)
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours} h {minutes} min" if minutes else f"{hours} h"
    if minutes:
        return f"{minutes} min {secs} s" if secs else f"{minutes} min"
    return f"{secs} s"


def media_duration(path: Path) -> float:
    """How long ``path`` plays, in seconds, read from its header (nothing is decoded).

    A PCM WAV is read with the standard library, so the WAV that ffmpeg writes (and the
    test fixtures) need no extra; any other file (or a WAV that `wave` cannot read, e.g.
    32-bit float) is opened with PyAV from the `audio` extra.
    """
    if path.suffix.lower() == ".wav":
        with path.open("rb") as file:
            header = file.read(12)
        if not (header.startswith(b"RIFF") and header[8:12] == b"WAVE"):
            raise MediaSourceError(f"{path.name} is not a readable WAV file")
        try:
            with wave.open(str(path), "rb") as wav:
                if wav.getframerate() > 0:
                    return wav.getnframes() / wav.getframerate()
        except (wave.Error, EOFError):
            pass  # a WAV encoding `wave` does not know: PyAV reads it
    return _av_duration(path)


def _av_duration(path: Path) -> float:
    try:
        import av  # noqa: PLC0415
    except ImportError as error:
        raise TranscriberUnavailableError(AUDIO_SETUP_HINT) from error
    try:
        with av.open(str(path)) as container:
            if container.duration is not None:
                return float(container.duration) / float(av.time_base)
            for stream in container.streams.audio:
                if stream.duration is not None and stream.time_base is not None:
                    return float(stream.duration * stream.time_base)
    except Exception as error:  # PyAV's errors name the file and codec, never its content
        raise MediaSourceError(
            f"Could not read the audio of {path.name}: {type(error).__name__}"
        ) from error
    raise MediaSourceError(f"Could not tell how long {path.name} plays")


def ffmpeg_extract_audio(video: Path, wav: Path) -> None:
    """Write the first audio stream of ``video`` to ``wav`` as 16 kHz mono PCM."""
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        raise FfmpegMissingError(f"{video.name} is a video: {FFMPEG_HINT}")
    command = [ffmpeg, "-nostdin", "-loglevel", "error", "-y", "-i", str(video)]
    command += ["-vn", "-ac", "1", "-ar", "16000", "-c:a", "pcm_s16le", str(wav)]
    # ffmpeg resolved by shutil.which and no shell, so file names stay plain arguments.
    completed = subprocess.run(command, capture_output=True, text=True, check=False)  # noqa: S603
    if completed.returncode != 0:
        # ffmpeg's message names the file and the codec problem, never its content.
        detail = completed.stderr.strip().splitlines()[-1:] or ["no message"]
        raise MediaSourceError(f"ffmpeg could not read the audio of {video.name}: {detail[0]}")


class AudioSource:
    """Loads an audio or video file as timed caption blocks.

    With ``max_seconds``, a recording longer than that is refused before its audio is
    extracted or transcribed (`RecordingTooLongError`).
    """

    def __init__(
        self,
        path: Path,
        profile: LanguageProfile,
        transcriber: Transcriber,
        extract_audio: AudioExtractor = ffmpeg_extract_audio,
        *,
        max_seconds: float | None = None,
        measure: DurationProbe = media_duration,
    ) -> None:
        self._path = path
        self._profile = profile
        self._transcriber = transcriber
        self._extract_audio = extract_audio
        self._max_seconds = max_seconds
        self._measure = measure
        self._duration: float | None = None

    def duration(self) -> float:
        """The recording's length in seconds (measured once, from the file's header)."""
        self._check_file()
        if self._duration is None:
            self._duration = self._measure(self._path)
        return self._duration

    def load(self) -> Document:
        self._check_file()
        if self._max_seconds is not None:
            seconds = self.duration()
            if seconds > self._max_seconds:
                raise RecordingTooLongError(seconds, self._max_seconds)
        with self._audio_file() as audio:
            segments = self._transcriber.transcribe(audio, self._profile)
        return Document(blocks=segment_blocks(segments), source_name=self._path.name)

    def _check_file(self) -> None:
        suffix = self._path.suffix.lower()
        if suffix not in MEDIA_SUFFIXES:
            supported = ", ".join(sorted(MEDIA_SUFFIXES))
            raise MediaSourceError(f"Unsupported media type: {suffix} (supported: {supported})")
        if not self._path.is_file():
            raise MediaSourceError(f"No such file: {self._path.name}")

    @contextmanager
    def _audio_file(self) -> Iterator[Path]:
        if self._path.suffix.lower() in AUDIO_SUFFIXES:
            yield self._path
            return
        with tempfile.TemporaryDirectory(prefix="parlance-audio-") as folder:
            wav = Path(folder) / "audio.wav"
            self._extract_audio(self._path, wav)
            yield wav


def segment_blocks(segments: list[TranscriptSegment]) -> list[Block]:
    """One caption block per non-empty segment, in time order, with its times."""
    blocks: list[Block] = []
    for segment in sorted(segments, key=lambda s: (s.start, s.end)):
        text = " ".join(segment.text.split())
        if not text:
            continue
        if segment.start < 0 or segment.end < segment.start:
            raise MediaSourceError(
                f"Transcriber returned an invalid time span {segment.start}-{segment.end}"
            )
        metadata = {START_KEY: format_seconds(segment.start), END_KEY: format_seconds(segment.end)}
        if segment.warning:
            metadata[WARNING_KEY] = segment.warning
        blocks.append(Block(kind="caption", text=text, metadata=metadata))
    return blocks


def format_seconds(value: float) -> str:
    """Seconds as text with millisecond precision, e.g. 12.34 -> "12.340"."""
    return f"{round(value, 3):.3f}"


def block_times(block: Block) -> tuple[float, float]:
    """A caption block's (start, end) in seconds; raises if it has none."""
    try:
        return float(block.metadata[START_KEY]), float(block.metadata[END_KEY])
    except (KeyError, ValueError) as error:
        raise MediaSourceError("Block has no start/end time") from error


class FasterWhisperTranscriber:
    """faster-whisper (CTranslate2) transcription; one loaded model per model name.

    VAD skips silence and ``condition_on_previous_text=False`` stops one bad segment
    from seeding the next: both cut the repetition loops PAR-89 saw. Segments whose
    text compresses too well are flagged with `REPEATED_TEXT_WARNING`.
    """

    name = "faster-whisper"

    def __init__(
        self,
        models: dict[str, str] | None = None,
        *,
        device: str = "auto",
        compute_type: str = "default",
        models_dir: Path | None = None,
        offline: bool = False,
    ) -> None:
        self._models = dict(models or {})
        self._device = device
        self._compute_type = compute_type
        self._models_dir = models_dir
        self._offline = offline
        self._loaded: dict[str, Any] = {}
        self._lock = threading.Lock()

    def model_for(self, profile: LanguageProfile) -> str:
        return self._models.get(profile.code, profile.speech_to_text_model)

    def transcribe(self, audio: Path, profile: LanguageProfile) -> list[TranscriptSegment]:
        model = self._load(self.model_for(profile))
        with self._lock:  # one decode at a time per process: the model is not shared-safe
            try:
                raw, _info = model.transcribe(
                    str(audio),
                    language=profile.code,
                    beam_size=5,
                    vad_filter=True,
                    condition_on_previous_text=False,
                )
                segments = list(raw)
            except Exception as error:  # decoder errors carry no customer text
                raise MediaSourceError(
                    f"Could not transcribe {audio.name}: {type(error).__name__}"
                ) from error
        return [
            TranscriptSegment(
                start=float(s.start),
                end=float(s.end),
                text=str(s.text),
                warning=(
                    REPEATED_TEXT_WARNING
                    if float(s.compression_ratio) > REPETITION_COMPRESSION_RATIO
                    else None
                ),
            )
            for s in segments
        ]

    def download(self, profile: LanguageProfile) -> Path:
        """Fetch ``profile``'s model into the models directory; returns where it is."""
        try:
            from faster_whisper.utils import download_model  # noqa: PLC0415
        except ImportError as error:
            raise TranscriberUnavailableError(AUDIO_SETUP_HINT) from error
        name = self.model_for(profile)
        if Path(name).is_dir():
            return Path(name)
        output = self._models_dir / _folder_name(name) if self._models_dir else None
        try:
            return Path(download_model(name, output_dir=str(output) if output else None))
        except Exception as error:  # network, unknown model id, disk
            raise MediaSourceError(
                f"Could not download speech-to-text model {name}: {type(error).__name__}"
            ) from error

    def _load(self, name: str) -> Any:
        with self._lock:
            if name in self._loaded:
                return self._loaded[name]
            try:
                from faster_whisper import WhisperModel  # noqa: PLC0415
            except ImportError as error:
                raise TranscriberUnavailableError(AUDIO_SETUP_HINT) from error
            location = self._local_copy(name)
            try:
                model = WhisperModel(
                    str(location) if location else name,
                    device=self._device,
                    compute_type=self._compute_type,
                    local_files_only=self._offline,
                )
            except Exception as error:
                message = f"Could not load speech-to-text model {name}: {type(error).__name__}"
                if self._offline:  # models are kept on disk and this one is not there
                    raise SpeechModelMissingError(
                        f"{message}; run `parlance download-speech-models`"
                    ) from error
                raise TranscriberUnavailableError(message) from error
            self._loaded[name] = model
            return model

    def _local_copy(self, name: str) -> Path | None:
        if Path(name).is_dir():
            return Path(name)
        if self._models_dir is not None:
            folder = self._models_dir / _folder_name(name)
            if (folder / "model.bin").is_file():
                return folder
        return None


def _folder_name(model: str) -> str:
    return model.replace("/", "--")


def build_transcriber(settings: Settings) -> FasterWhisperTranscriber:
    """The configured transcriber (loads nothing until the first transcription)."""
    return FasterWhisperTranscriber(
        settings.speech_to_text_models,
        device=settings.speech_to_text_device,
        compute_type=settings.speech_to_text_compute_type,
        models_dir=settings.speech_to_text_models_dir,
        offline=settings.speech_to_text_models_dir is not None,
    )
