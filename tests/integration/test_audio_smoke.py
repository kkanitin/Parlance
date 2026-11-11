"""Audio source against real ffmpeg and faster-whisper (PAR-90).

Run with ``uv run --extra audio pytest -m audio``. Needs network the first time: the
Whisper test downloads the ``tiny`` model (about 75 MB) to check wiring, not accuracy.
"""

import shutil
import subprocess
import wave
from pathlib import Path

import pytest

from parlance.profiles import LanguageProfile, get_profile
from parlance.sources.audio import AudioSource, FasterWhisperTranscriber, TranscriptSegment
from tests.fakes import FakeTranscriber

pytestmark = pytest.mark.audio

FIXTURE = Path(__file__).parents[1] / "fixtures" / "audio" / "two_utterances.wav"


def test_real_ffmpeg_extracts_video_audio(tmp_path: Path) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if ffmpeg is None:
        pytest.skip("ffmpeg is not on PATH")
    video = tmp_path / "clip.mkv"
    subprocess.run(
        [ffmpeg, "-loglevel", "error", "-i", str(FIXTURE), "-c:a", "aac", str(video)], check=True
    )
    durations: list[float] = []

    class DurationTranscriber(FakeTranscriber):
        def transcribe(self, audio: Path, profile: LanguageProfile) -> list[TranscriptSegment]:
            with wave.open(str(audio), "rb") as wav:
                durations.append(wav.getnframes() / wav.getframerate())
            return super().transcribe(audio, profile)

    segments = [TranscriptSegment(0.25, 1.25, "one"), TranscriptSegment(1.75, 2.75, "two")]
    doc = AudioSource(video, get_profile("en"), DurationTranscriber(segments)).load()
    assert len(doc.blocks) == 2
    assert durations[0] == pytest.approx(3.0, abs=0.1)


def test_real_faster_whisper_runs_on_the_fixture() -> None:
    pytest.importorskip("faster_whisper")
    transcriber = FasterWhisperTranscriber({"en": "tiny"})  # smallest model: wiring only
    segments = transcriber.transcribe(FIXTURE, get_profile("en"))
    assert all(0 <= s.start <= s.end <= 3.1 for s in segments)  # tones, so usually none
