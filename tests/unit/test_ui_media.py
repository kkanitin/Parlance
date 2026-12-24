"""Audio and video page (PAR-152, PAR-153): upload, cue table, downloads, readable errors,
and progress, cancel and one transcription at a time while a recording runs.

Fake transcriber and stubbed model only; the page goes through the same `get_pipeline`,
`get_media_options` and `media_or_http_error` as `parlance translate-media`. Slow steps
are simulated with gated fakes, released by the test, never by sleeping.
"""

import logging
import re
import shutil
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from parlance.api.app import app, get_media_options, get_pipeline
from parlance.api.upload_limit import ENVELOPE_BYTES
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.pipeline.runner import TranslationPipeline
from parlance.profiles import LanguageProfile
from parlance.prompt_template import PromptBuilder
from parlance.sources.audio import (
    AUDIO_SETUP_HINT,
    REPEATED_TEXT_WARNING,
    FfmpegMissingError,
    MediaSourceError,
    SpeechModelMissingError,
    TranscriberUnavailableError,
    TranscriptSegment,
)
from parlance.subtitles.formats import parse_subtitles
from parlance.subtitles.service import MediaLimits, MediaOptions, SubtitleFormat
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from parlance.ui.media import clock, short_clock
from parlance.ui.media_store import MediaJob, MediaJobStore, get_media_jobs
from tests.fakes import FakeChatModel, FakeTranscriber

# Both methods are off by default (PAR-246).
pytestmark = pytest.mark.usefixtures("translation_methods_on")

ROOT = Path(__file__).resolve().parents[2]
PROMPTS_DIR = ROOT / "src" / "parlance" / "prompts"
FIXTURE = ROOT / "tests" / "fixtures" / "audio" / "two_utterances.wav"
WAV = FIXTURE.read_bytes()
LIMITS = MediaLimits(max_bytes=5 * 1024 * 1024, max_seconds=600)
SECRET = "Excess"  # spoken in one cue; the fake model fails on it in some tests
SEGMENTS = [
    TranscriptSegment(0.25, 1.25, "Hello there."),
    TranscriptSegment(1.75, 2.75, f"The {SECRET} applies."),
]


def _thai(text: str) -> str:
    return f"แปล {text}"


def _failing_on_secret(text: str) -> str:
    if SECRET in text:
        raise TimeoutError(f"provider timed out on: {text}")
    return _thai(text)


class _RaisingTranscriber:
    name = "fake/broken"

    def __init__(self, error: Exception) -> None:
        self._error = error

    def transcribe(self, audio: Path, profile: LanguageProfile) -> list[TranscriptSegment]:
        raise self._error


def _copy_fixture(_video: Path, wav: Path) -> None:
    """A stand-in for ffmpeg: the 'extracted' audio is the WAV fixture."""
    shutil.copyfile(FIXTURE, wav)


class _Setup:
    """What a test may change before it posts: the transcriber, model replies, limits."""

    def __init__(self) -> None:
        self.jobs = MediaJobStore()
        self.chat = FakeChatModel(reply=_thai)
        self.transcriber: Any = FakeTranscriber(SEGMENTS)
        self.limits = LIMITS
        self.extract_audio: Callable[[Path, Path], None] = _copy_fixture
        self.measure: Callable[[Path], float] | None = None
        app.dependency_overrides[get_pipeline] = self.pipeline
        app.dependency_overrides[get_media_options] = self.options
        app.dependency_overrides[get_media_jobs] = lambda: self.jobs
        self.client = TestClient(app)

    def pipeline(self) -> TranslationPipeline:
        return TranslationPipeline(
            glossary=InMemoryGlossaryRepository([]),
            memory=EmptyTranslationMemoryRepository(),
            prompt_builder=PromptBuilder(PROMPTS_DIR),
            chat_model=self.chat,
        )

    def options(self) -> MediaOptions:
        options = MediaOptions(self.limits, self.transcriber, extract_audio=self.extract_audio)
        if self.measure is not None:
            options = MediaOptions(
                self.limits, self.transcriber, self.extract_audio, measure=self.measure
            )
        return options

    def start(self, name: str = "claim-call.wav", data: bytes = WAV, **form: str) -> Any:
        fields = {"source_lang": "en", "target_lang": "th", "domain": "insurance"} | form
        response = self.client.post(
            "/ui/translate/media", files={"file": (name, data)}, data=fields
        )
        assert response.headers["content-type"] == "text/html; charset=utf-8"
        return response

    def post(self, name: str = "claim-call.wav", data: bytes = WAV, **form: str) -> Any:
        """Upload, wait for the job to end, and return what the page then shows."""
        started = self.start(name, data, **form)
        job_id = _job_id(started)
        if job_id is None:  # refused before any job started
            return started
        job = self.jobs.get(job_id)
        assert job is not None
        job.join(timeout=30)
        assert not job.running
        return self.client.get(f"/ui/translate/media/jobs/{job_id}")


def _job_id(response: Any) -> str | None:
    pushed = response.headers.get("hx-push-url")
    return pushed.split("?job=", 1)[1] if pushed else None


@pytest.fixture
def setup() -> Iterator[_Setup]:
    yield _Setup()
    app.dependency_overrides.clear()


def _links(html: str) -> dict[str, tuple[str, str]]:
    """Download links on the result: route name → (href, download name)."""
    found = re.findall(
        r'href="(/ui/translate/media/jobs/[\w-]+/(subtitles\.[\w.]+))" download="([^"]+)"', html
    )
    return {name: (href, download) for href, name, download in found}


# --- the page ----------------------------------------------------------------------------


def test_page_renders_the_form_with_limits_labels_and_privacy(setup: _Setup) -> None:
    html = setup.client.get("/ui/translate/media").text

    assert 'hx-post="/ui/translate/media"' in html
    assert 'hx-encoding="multipart/form-data"' in html
    assert '<label for="file">Recording to translate</label>' in html
    assert 'aria-describedby="file-help"' in html
    assert (
        'accept=".aac,.avi,.flac,.m4a,.m4v,.mkv,.mov,.mp3,.mp4,.ogg,.opus,.wav,.webm,.wma"' in html
    )
    assert "Audio: AAC, FLAC, M4A, MP3, OGG, Opus, WAV or WMA." in html
    assert "Video: AVI, M4V, MKV, MOV, MP4 or WebM." in html
    assert "Up to 5 MB and 10 minutes." in html
    # Spoken and subtitle language, the CLI's defaults (glossary mode, SRT).
    assert "Spoken language" in html
    assert "Subtitle language" in html
    assert '<option value="th" selected>Thai</option>' in html
    assert '<option value="en" selected>English</option>' in html
    assert '<option value="srt" selected>SRT</option>' in html
    assert '<option value="glossary" selected>' in html
    assert 'value="google"' not in html  # no machine-translation baseline for cues
    assert 'hx-get="/ui/translate/domains"' in html
    assert '<optgroup label="Into Japanese">' in html
    assert "Only the transcript text goes to the translation model." in html
    assert "Speech-to-text runs on the machine running Parlance." in html
    assert '<a href="/ui/translate/media" aria-current="page">Audio or video</a>' in html


def test_home_page_links_the_media_page(setup: _Setup) -> None:
    assert 'href="/ui/translate/media"' in setup.client.get("/ui").text


# --- results and downloads -----------------------------------------------------------------


def test_upload_shows_the_cues_and_offers_an_srt_with_the_transcriber_times(
    setup: _Setup,
) -> None:
    started = setup.start()
    assert started.status_code == 200
    assert "claim-call.wav" in started.text  # the progress panel names the file
    assert "data-job-running" in started.text

    result = setup.post()

    assert result.status_code == 200
    html = result.text
    assert "Translated subtitles" in html
    assert "✓ finished" in html
    assert '<td lang="en" class="cue-text">Hello there.</td>' in html
    assert '<td lang="th" class="cue-text">แปล Hello there.</td>' in html
    assert "00:00:00.250<br>00:00:01.250" in html
    links = _links(html)
    assert list(links) == ["subtitles.th.srt", "subtitles.th.transcript.txt"]
    href, saved_as = links["subtitles.th.srt"]
    assert saved_as == "claim-call.th.srt"  # named as the CLI names it, by the page only
    download = setup.client.get(href)
    assert download.status_code == 200
    assert download.headers["content-disposition"] == "attachment"  # no file name in it
    srt = download.content.decode("utf-8")
    times = [(c[0], c[1]) for c in parse_subtitles(srt)]
    assert times == [(250, 1250), (1750, 2750)]
    assert "แปล Hello there." in srt


def test_both_formats_offer_srt_and_vtt_and_the_transcript_is_always_offered(
    setup: _Setup,
) -> None:
    html = setup.post(format="both").text

    links = _links(html)
    assert list(links) == [
        "subtitles.th.srt",
        "subtitles.th.vtt",
        "subtitles.th.transcript.txt",
    ]
    assert links["subtitles.th.vtt"][1] == "claim-call.th.vtt"
    vtt = setup.client.get(links["subtitles.th.vtt"][0])
    assert vtt.headers["content-type"].startswith("text/vtt")
    assert vtt.text.startswith("WEBVTT")
    transcript = setup.client.get(links["subtitles.th.transcript.txt"][0]).text
    assert "en: Hello there." in transcript
    assert links["subtitles.th.transcript.txt"][1] == "claim-call.th.transcript.txt"

    vtt_only = _links(setup.post(format="vtt").text)
    assert list(vtt_only) == ["subtitles.th.vtt", "subtitles.th.transcript.txt"]


def test_a_failed_model_call_keeps_the_source_text_and_is_counted(setup: _Setup) -> None:
    setup.chat = FakeChatModel(reply=_failing_on_secret)

    html = setup.post().text

    assert "✗ not translated" in html
    assert "Not translated (TimeoutError): the source text is kept." in html
    # The cue shows its source text, marked with the source language.
    assert f'<td lang="en" class="cue-text muted">The {SECRET} applies.</td>' in html
    assert "Cues to check: 1 not translated, 0 with a warning" in html
    assert "Check 1 cue before you use these subtitles" in html
    assert "provider timed out" not in html  # never the provider's message


def test_no_cue_translated_offers_only_the_transcript(setup: _Setup) -> None:
    def always_fails(text: str) -> str:
        raise TimeoutError(text)

    setup.chat = FakeChatModel(reply=always_fails)

    html = setup.post(format="both").text

    assert "The translation model did not answer" in html
    assert "All 2 cues kept their English text." in html
    assert list(_links(html)) == ["subtitles.th.transcript.txt"]


def test_cues_to_check_filter_and_notes(setup: _Setup) -> None:
    long_text = " ".join(["policy"] * 40)
    setup.transcriber = FakeTranscriber(
        [
            TranscriptSegment(0.0, 1.0, "Hello."),
            TranscriptSegment(1.0, 2.0, "yes yes yes", warning=REPEATED_TEXT_WARNING),
            TranscriptSegment(2.0, 9.0, long_text),
        ]
    )

    html = setup.post().text

    assert "Check 2 cues before you use these subtitles" in html
    assert "1 may repeat or invent words." in html
    assert "1 needs more than two lines." in html
    assert 'aria-pressed="true"' in html.split("To check · 2")[0].rsplit("<button", 1)[1]
    assert "repeated text" in html
    assert "lines</span>" in html
    assert "Hello." not in html  # the filter shows only the cues to check at first
    job_id = re.search(r"/ui/translate/media/jobs/([\w-]+)/cues", html)
    assert job_id
    every = setup.client.get(f"/ui/translate/media/jobs/{job_id.group(1)}/cues?show=all")
    assert every.status_code == 200
    assert "Hello." in every.text
    assert "Showing all 3 cues" in every.text


def test_the_cue_table_pages_by_fifty(setup: _Setup) -> None:
    setup.transcriber = FakeTranscriber(
        [TranscriptSegment(i, i + 0.5, f"Line {i}.") for i in range(120)]
    )
    html = setup.post().text
    job_id = re.search(r"/ui/translate/media/jobs/([\w-]+)/cues", html)
    assert job_id
    url = f"/ui/translate/media/jobs/{job_id.group(1)}/cues?show=all"

    first = setup.client.get(url).text
    last = setup.client.get(url + "&page=3").text

    assert "Page 1 of 3" in first
    assert ">Line 49.<" in first
    assert ">Line 50.<" not in first
    assert "Page 3 of 3" in last
    assert ">Line 119.<" in last
    assert "Page 1 of 3" in html


def test_a_video_is_read_through_the_audio_extractor(setup: _Setup) -> None:
    setup.measure = lambda _path: 3.0
    calls: list[str] = []

    def extract(video: Path, wav: Path) -> None:
        calls.append(video.name)
        _copy_fixture(video, wav)

    setup.extract_audio = extract

    html = setup.post("training.mp4", b"\x00\x00\x00\x18ftypmp42").text

    assert calls == ["recording.mp4"]  # saved under a generic name, never the upload's
    assert "training.mp4" in html
    assert _links(html)["subtitles.th.srt"][1] == "training.th.srt"


def test_the_recording_is_deleted_when_the_job_ends(setup: _Setup) -> None:
    started = setup.start()
    job = setup.jobs.get(_job_id(started) or "")
    assert job is not None
    folder = job.folder

    job.join(timeout=30)

    assert not folder.exists()


def test_an_expired_result_is_gone_and_its_downloads_say_so(setup: _Setup) -> None:
    html = setup.post().text
    href = _links(html)["subtitles.th.srt"][0]
    job_id = href.split("/jobs/", 1)[1].split("/", 1)[0]
    setup.jobs = MediaJobStore()  # a restart: nothing kept

    state = setup.client.get(f"/ui/translate/media/jobs/{job_id}")
    download = setup.client.get(href)

    assert state.status_code == 404
    assert "These subtitles are no longer here" in state.text
    assert download.status_code == 404
    assert "Upload the recording again." in download.text


def test_an_unknown_download_name_is_not_served(setup: _Setup) -> None:
    href = _links(setup.post().text)["subtitles.th.srt"][0]

    response = setup.client.get(href.replace(".srt", ".vtt"))  # SRT only was asked for

    assert response.status_code == 404


# --- errors ------------------------------------------------------------------------------


def _assert_error(response: Any, status: int, title: str) -> None:
    assert response.status_code == status, response.text
    assert 'class="panel error"' in response.text
    assert f"<h3>{title}</h3>" in response.text
    assert "Download" not in response.text
    assert _job_id(response) is None or status >= 400


def test_an_unsupported_file_is_415_before_any_job(setup: _Setup) -> None:
    response = setup.start("call-notes.docx", b"PK\x03\x04")

    _assert_error(response, 415, "This file type is not supported")
    assert "use the Document tab" in response.text
    assert _job_id(response) is None
    assert "call-notes" not in response.text


def test_an_oversized_file_is_413_before_any_job(setup: _Setup) -> None:
    setup.limits = MediaLimits(max_bytes=1024, max_seconds=600)

    response = setup.start()

    _assert_error(response, 413, "The recording is over a limit")
    assert "The file is 0.0 MB; the limit is 0 MB." in response.text  # checked by size
    assert _job_id(response) is None


def test_a_recording_over_the_length_limit_is_413_before_transcribing(setup: _Setup) -> None:
    setup.limits = MediaLimits(max_bytes=LIMITS.max_bytes, max_seconds=1)
    transcriber = FakeTranscriber(SEGMENTS)
    setup.transcriber = transcriber

    response = setup.post()

    _assert_error(response, 413, "The recording is too long")
    assert "the limit is 1 s" in response.text
    assert transcriber.calls == []


@pytest.mark.parametrize(
    ("error", "status", "title", "advice"),
    [
        (
            TranscriberUnavailableError(AUDIO_SETUP_HINT),
            503,
            "Audio and video are not set up here",
            "uv sync --extra audio",
        ),
        (
            SpeechModelMissingError("Could not load speech-to-text model x: OSError"),
            503,
            "The English speech model is not downloaded",
            "parlance download-speech-models",
        ),
        (
            TranscriberUnavailableError("Could not load speech-to-text model x: OSError"),
            503,
            "The speech model could not be loaded",
            "Could not load speech-to-text model x: OSError.",
        ),
        (
            MediaSourceError("Could not transcribe recording.wav: RuntimeError"),
            422,
            "The audio in this file could not be read",
            "Export it again",
        ),
    ],
)
def test_transcriber_problems_get_their_own_panel(
    setup: _Setup, error: Exception, status: int, title: str, advice: str
) -> None:
    setup.transcriber = _RaisingTranscriber(error)

    response = setup.post()

    _assert_error(response, status, title)
    assert advice in response.text


def test_a_video_without_ffmpeg_says_so(setup: _Setup) -> None:
    setup.measure = lambda _path: 3.0

    def no_ffmpeg(video: Path, _wav: Path) -> None:
        raise FfmpegMissingError(f"{video.name} is a video: install ffmpeg")

    setup.extract_audio = no_ffmpeg

    response = setup.post("claim-call.mp4", b"\x00\x00\x00\x18ftypmp42")

    _assert_error(response, 503, "Video needs ffmpeg")
    assert "Upload the audio as MP3 or WAV" in response.text


def test_an_unreadable_wav_is_422(setup: _Setup) -> None:
    response = setup.post("broken.wav", b"not audio at all")

    _assert_error(response, 422, "The audio in this file could not be read")


def test_no_speech_is_422_and_nothing_is_sent_to_the_model(setup: _Setup) -> None:
    setup.transcriber = FakeTranscriber([])

    response = setup.post()

    _assert_error(response, 422, "No speech was found")
    assert "the speech is not English" in response.text
    assert setup.chat.prompts == []


def test_an_unknown_language_is_422_before_any_job(setup: _Setup) -> None:
    response = setup.start(source_lang="xx")

    _assert_error(response, 422, "The recording could not be translated")
    assert _job_id(response) is None


def test_a_missing_file_is_422(setup: _Setup) -> None:
    response = setup.client.post(
        "/ui/translate/media", data={"source_lang": "en", "target_lang": "th"}
    )

    assert response.status_code == 422
    assert "Choose a recording to translate." in response.text


def test_the_upload_limit_for_media_is_its_own(setup: _Setup) -> None:
    """The middleware refuses by the media limit, not the document limit (PAR-143)."""
    setup.limits = MediaLimits(max_bytes=1024, max_seconds=600)
    big = b"\x00" * (1024 + ENVELOPE_BYTES + 1)

    response = setup.client.post(
        "/ui/translate/media", files={"file": ("call.wav", big)}, data={"source_lang": "en"}
    )

    assert response.status_code == 413
    assert "The file was not accepted" in response.text


def test_logs_hold_no_file_name_or_spoken_text(
    setup: _Setup, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    setup.chat = FakeChatModel(reply=_failing_on_secret)

    setup.post("secret-claimant.wav")
    setup.post("secret-claimant.mp4", b"x")

    assert SECRET not in caplog.text
    assert "secret-claimant" not in caplog.text


# --- helpers -----------------------------------------------------------------------------


def test_clocks() -> None:
    assert clock(252_080) == "00:04:12.080"
    assert short_clock(764_000) == "12:44"
    assert short_clock(3_725_000) == "1:02:05"


# --- progress, cancel, one transcription at a time (PAR-153) -------------------------------

GATE_SECONDS = 10  # no fake waits longer than this, so a broken test fails, never hangs


class _GatedTranscriber:
    """Transcribes only once ``go`` is set: a transcription as slow as a test needs."""

    name = "fake/gated"

    def __init__(self, segments: list[TranscriptSegment]) -> None:
        self._segments = segments
        self.started = threading.Event()
        self.go = threading.Event()
        self.calls = 0

    def transcribe(self, audio: Path, profile: LanguageProfile) -> list[TranscriptSegment]:
        self.started.set()
        assert self.go.wait(GATE_SECONDS), "transcription was never released"
        self.calls += 1
        return list(self._segments)


class _GatedChat(FakeChatModel):
    """Answers one model call per permit: a model as slow as a test needs."""

    def __init__(self) -> None:
        super().__init__(reply=_thai)
        self.permits = threading.Semaphore(0)

    def complete(self, system: str, user: str) -> Any:
        assert self.permits.acquire(timeout=GATE_SECONDS), "model call never released"
        return super().complete(system, user)


def _cues(count: int) -> list[TranscriptSegment]:
    return [TranscriptSegment(i * 2.0, i * 2.0 + 1.5, f"Line {i}.") for i in range(count)]


def _until(condition: Callable[[], bool]) -> None:
    deadline = time.monotonic() + GATE_SECONDS
    while not condition():
        assert time.monotonic() < deadline, "the job never got there"
        time.sleep(0.01)


def _started_job(setup: _Setup) -> tuple[str, Any]:
    response = setup.start()
    assert response.status_code == 200
    job_id = _job_id(response)
    assert job_id is not None
    job = setup.jobs.get(job_id)
    assert job is not None
    return job_id, job


def _state(setup: _Setup, job_id: str) -> str:
    response = setup.client.get(f"/ui/translate/media/jobs/{job_id}")
    assert response.status_code == 200
    return str(response.text)


def test_a_slow_recording_answers_at_once_then_shows_both_steps_and_completes(
    setup: _Setup,
) -> None:
    transcriber = _GatedTranscriber(_cues(20))
    chat = _GatedChat()
    setup.transcriber, setup.chat = transcriber, chat

    job_id, job = _started_job(setup)
    # The upload answered while transcription was still blocked: no request waits on it,
    # however far past the UI's request timeout the recording takes.
    assert transcriber.started.wait(GATE_SECONDS)
    assert job.running

    transcribing = _state(setup, job_id)
    assert "Transcribing…" in transcribing
    assert "Step 1 of 2 · Transcribe" in transcribing
    assert "(3 s long)" in transcribing  # the recording's length explains the wait
    assert "shows no percentage" in transcribing
    assert 'hx-trigger="load delay:1s"' in transcribing
    assert "data-job-running" in transcribing
    assert '<button type="button" id="job-cancel" hx-preserve' in transcribing

    transcriber.go.set()
    _until(lambda: job.view().status == "translating")
    assert not job.folder.exists()  # the recording is deleted once transcribed
    chat.permits.release()  # one window of 8 cues
    _until(lambda: job.view().done == 8)
    translating = _state(setup, job_id)
    assert "Translating…" in translating
    assert "✓ done" in translating
    assert "20 cues of English speech found" in translating
    assert "<strong>Cue 8 of 20</strong>" in translating
    assert 'aria-valuenow="8"' in translating
    assert "<b>8</b>Cues translated" in translating
    assert "<b>1</b>Model calls so far" in translating

    chat.permits.release(2)
    job.join(timeout=GATE_SECONDS)
    finished = _state(setup, job_id)
    assert "✓ finished" in finished
    assert "data-job-running" not in finished
    assert "hx-trigger" not in finished  # polling stopped
    assert "<b>20</b>Cues." in finished
    assert "<b>3</b>Model calls" in finished
    assert "Kept here for 1 hour." in finished
    srt = setup.client.get(_links(finished)["subtitles.th.srt"][0]).text
    assert len(parse_subtitles(srt)) == 20


def test_the_cue_count_updates_once_per_window_and_matches_the_result(setup: _Setup) -> None:
    chat = _GatedChat()
    setup.transcriber, setup.chat = FakeTranscriber(_cues(20)), chat

    _id, job = _started_job(setup)
    seen = []
    for expected in (8, 16, 20):
        chat.permits.release()
        _until(lambda expected=expected: job.view().done == expected)  # type: ignore[misc]
        seen.append(job.view().done)
    job.join(timeout=GATE_SECONDS)

    assert seen == [8, 16, 20]
    view = job.view()
    assert view.result is not None
    assert (view.done, view.calls, view.untranslated) == (20, view.result.calls, 0)


def test_cancelling_while_translating_makes_no_further_model_calls(setup: _Setup) -> None:
    chat = _GatedChat()
    setup.transcriber, setup.chat = FakeTranscriber(_cues(40)), chat

    job_id, job = _started_job(setup)
    chat.permits.release()
    _until(lambda: job.view().done == 8)  # window 2 now waits for its permit

    cancelling = setup.client.post(f"/ui/translate/media/jobs/{job_id}/cancel")
    assert "Cancelling…" in cancelling.text
    assert "Stopping before the next model call" in cancelling.text
    chat.permits.release(10)  # the call in flight finishes; nothing after it starts
    job.join(timeout=GATE_SECONDS)

    assert len(chat.prompts) == 2
    cancelled = _state(setup, job_id)
    assert "cancelled" in cancelled
    assert "Stopped at cue 16 of 40." in cancelled
    assert "no subtitles were kept" in cancelled
    assert "data-job-running" not in cancelled
    assert "/ui/translate/media/jobs/" not in cancelled  # no download, no polling


def test_cancelling_while_transcribing_takes_effect_when_it_ends(setup: _Setup) -> None:
    transcriber = _GatedTranscriber(_cues(5))
    setup.transcriber = transcriber

    job_id, job = _started_job(setup)
    assert transcriber.started.wait(GATE_SECONDS)
    cancelling = setup.client.post(f"/ui/translate/media/jobs/{job_id}/cancel").text
    assert "Cancelling…" in cancelling
    assert "Transcribing cannot be interrupted" in cancelling
    assert job.running

    transcriber.go.set()
    job.join(timeout=GATE_SECONDS)

    assert transcriber.calls == 1
    assert setup.chat.prompts == []
    assert "Stopped at cue 0 of 5." in _state(setup, job_id)


def test_a_second_recording_waits_for_the_transcriber_then_runs(setup: _Setup) -> None:
    transcriber = _GatedTranscriber(_cues(3))
    setup.transcriber = transcriber

    first_id, first = _started_job(setup)
    assert transcriber.started.wait(GATE_SECONDS)
    second_id, second = _started_job(setup)
    _until(lambda: second.view().status == "waiting")

    waiting = _state(setup, second_id)
    assert "Waiting for another recording" in waiting
    assert "transcribes one recording at a time" in waiting
    assert "Waiting…" in waiting

    transcriber.go.set()
    first.join(timeout=GATE_SECONDS)
    second.join(timeout=GATE_SECONDS)
    assert "✓ finished" in _state(setup, first_id)
    assert "✓ finished" in _state(setup, second_id)
    assert transcriber.calls == 2


def test_a_waiting_recording_can_be_cancelled_at_once(setup: _Setup) -> None:
    transcriber = _GatedTranscriber(_cues(3))
    setup.transcriber = transcriber
    _first_id, first = _started_job(setup)
    assert transcriber.started.wait(GATE_SECONDS)
    second_id, second = _started_job(setup)
    _until(lambda: second.view().status == "waiting")

    setup.client.post(f"/ui/translate/media/jobs/{second_id}/cancel")
    second.join(timeout=GATE_SECONDS)

    assert second.view().status == "cancelled"  # without waiting for the first one
    assert first.running
    assert "Stopped before translating started." in _state(setup, second_id)
    transcriber.go.set()
    first.join(timeout=GATE_SECONDS)
    assert transcriber.calls == 1


def test_a_failure_shows_its_panel_and_frees_the_transcriber(setup: _Setup) -> None:
    setup.transcriber = _RaisingTranscriber(TranscriberUnavailableError(AUDIO_SETUP_HINT))
    assert setup.post().status_code == 503

    setup.transcriber = FakeTranscriber(SEGMENTS)
    assert "✓ finished" in setup.post().text  # the lock was released


def test_too_many_recordings_at_once_is_429(setup: _Setup) -> None:
    transcriber = _GatedTranscriber(_cues(1))
    setup.transcriber = transcriber
    setup.jobs = MediaJobStore(max_running=1)
    _first_id, first = _started_job(setup)

    refused = setup.start()

    assert refused.status_code == 429
    assert "Recordings are already in progress" in refused.text
    transcriber.go.set()
    first.join(timeout=GATE_SECONDS)


def test_a_lost_connection_names_the_recording() -> None:
    script = (ROOT / "src" / "parlance" / "ui" / "static" / "app.js").read_text(encoding="utf-8")
    assert "The recording may still be in progress. Reload the page" in script
    assert 'job.dataset.jobPoll === "recording"' in script
    template = ROOT / "src" / "parlance" / "ui" / "templates" / "_media_job.html"
    assert 'data-job-poll="recording"' in template.read_text(encoding="utf-8")


def test_a_cancel_for_a_gone_job_is_404(setup: _Setup) -> None:
    response = setup.client.post("/ui/translate/media/jobs/no-such-job/cancel")
    assert response.status_code == 404
    assert "These subtitles are no longer here" in response.text


def test_shutdown_cancels_running_recordings() -> None:
    store = MediaJobStore()
    job = MediaJob(
        "a.wav",
        source_code="en",
        target_code="th",
        domain=None,
        mode="glossary",
        subtitle_format=SubtitleFormat.SRT,
    )
    job.recording_path(".wav").write_bytes(WAV)  # an upload not yet transcribed
    gate = threading.Event()
    store.start(job, lambda _job: gate.wait(GATE_SECONDS))

    store.cancel_all()

    assert job.should_stop()
    assert not job.folder.exists()  # deleted at shutdown, not left to a daemon thread
    gate.set()
    job.join(timeout=GATE_SECONDS)
