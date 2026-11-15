"""Audio and video page (PAR-152): upload, cue table, downloads and readable errors.

Fake transcriber and stubbed model only; the page goes through the same `get_pipeline`,
`get_media_options` and `media_or_http_error` as `parlance translate-media`.
"""

import logging
import re
import shutil
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from parlance.api.app import app, get_media_options, get_pipeline
from parlance.api.upload_limit import ENVELOPE_BYTES
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.pipeline.runner import TranslationPipeline
from parlance.profiles import LanguageProfile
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
from parlance.subtitles.service import MediaLimits, MediaOptions
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from parlance.ui.media import clock, short_clock
from parlance.ui.media_store import MediaJobStore, get_media_jobs
from tests.fakes import FakeChatModel, FakeTranscriber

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
