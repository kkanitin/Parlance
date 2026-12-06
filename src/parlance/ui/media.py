"""Audio and video page (PAR-152): upload a recording, check the cues, download subtitles.

The Audio or video tab of Translate. Same code as `parlance translate-media`:
`get_pipeline`, `get_media_options` and `media_or_http_error` (which runs
`subtitles/service.py: translate_media`, the one entry point for a recording), so the
file types, limits, error codes and file names cannot differ. The page only picks a
readable title for each error.

A recording takes minutes to transcribe and translate, and its subtitles are files, so
the page runs it as a `MediaJob` (ADR 0011): the upload returns a progress panel at once,
which polls `GET .../jobs/{id}` until the job ends, then shows the cues with links to
the files the job keeps for an hour. The recording is saved under a generic name and
deleted once it is transcribed; its name is shown on the page only (escaped), never
logged or put in a header.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

from fastapi import APIRouter, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import HTMLResponse, Response
from pydantic import ValidationError

from parlance.api.dependencies import (
    DocumentDomainDep,
    MediaOptionsDep,
    PipelineDep,
    media_or_http_error,
)
from parlance.domains import DEFAULT_DOMAIN
from parlance.errors import RequestError
from parlance.models import Mode, TranslationRequest
from parlance.pipeline.runner import TranslationPipeline
from parlance.profiles import LanguageProfile, available_languages, get_profile
from parlance.sources.audio import (
    AUDIO_SETUP_HINT,
    AUDIO_SUFFIXES,
    REPEATED_TEXT_WARNING,
    VIDEO_SUFFIXES,
    FfmpegMissingError,
    MediaSourceError,
    RecordingTooLongError,
    SpeechModelMissingError,
    TranscriberUnavailableError,
    duration_label,
)
from parlance.subtitles.formats import TOO_MANY_LINES_WARNING, SubtitleCue, cue_lines
from parlance.subtitles.service import (
    SUPPORTED_SUFFIXES,
    MediaLimits,
    MediaTooLargeError,
    MediaTranslation,
    NoSpeechError,
    SubtitleFormat,
    UnsupportedMediaError,
    check_upload,
)
from parlance.ui.common import (
    FALLBACK_DOMAINS,
    Choice,
    error,
    model_choices,
    register_groups,
    templates,
)
from parlance.ui.jobs import JobFailedError, JobFailure, TooManyJobsError
from parlance.ui.media_store import DOWNLOADS, MediaJob, MediaJobsDep, MediaJobView
from parlance.ui.translate import MODES

router = APIRouter(include_in_schema=False)

PAGE_URL = "/ui/translate/media"
JOBS_URL = PAGE_URL + "/jobs"
ACCEPT = ",".join(SUPPORTED_SUFFIXES)
DEFAULT_MODE = Mode.GLOSSARY.value  # as `translate-media`
DEFAULT_SOURCE, DEFAULT_TARGET = "th", "en"
CUES_PER_PAGE = 50
COPY_CHUNK_BYTES = 1024 * 1024

FORMATS = [
    Choice(SubtitleFormat.SRT.value, "SRT"),
    Choice(SubtitleFormat.VTT.value, "WebVTT"),
    Choice(SubtitleFormat.BOTH.value, "Both"),
]
# The labels the help text gives each suffix (`MEDIA_SUFFIXES` decides what is accepted).
SUFFIX_LABELS = {
    ".wav": "WAV",
    ".mp3": "MP3",
    ".m4a": "M4A",
    ".flac": "FLAC",
    ".ogg": "OGG",
    ".opus": "Opus",
    ".aac": "AAC",
    ".wma": "WMA",
    ".mp4": "MP4",
    ".mov": "MOV",
    ".mkv": "MKV",
    ".webm": "WebM",
    ".avi": "AVI",
    ".m4v": "M4V",
}

ERROR_TITLES = {
    413: "The recording is over a limit",
    415: "This file type is not supported",
    422: "The recording could not be translated",
    500: "The translation failed",
    502: "The translation back-end failed",
    503: "A service is not available",
}
GONE_TITLE = "These subtitles are no longer here"
UNSUPPORTED = (
    ERROR_TITLES[415],
    "This is not an audio or video file. For a DOCX or PDF, use the Document tab.",
)
NOT_SET_UP = (
    "Audio and video are not set up here",
    "Transcribing needs the audio extra, which is not installed. Ask whoever runs Parlance "
    "to run: uv sync --extra audio",
)
NO_FFMPEG = (
    "Video needs ffmpeg",
    "ffmpeg is not installed here, so the audio of this video cannot be read. Upload the "
    "audio as MP3 or WAV, or ask whoever runs Parlance to install ffmpeg.",
)
UNREADABLE = (
    "The audio in this file could not be read",
    "It may be damaged, or the video may have no audio track. Export it again and upload that.",
)
CUT_IT = "Cut it into parts and translate them one at a time."


def _sentence(detail: str) -> str:
    """``"the file is 9 MB; the limit is 5 MB"`` → ``"The file is 9 MB; the limit is 5 MB."``"""
    text = detail.strip().rstrip(".")
    return f"{text[:1].upper()}{text[1:]}." if text else ""


def _transcriber_missing(detail: str, _spoken: LanguageProfile) -> tuple[str, str]:
    if detail == AUDIO_SETUP_HINT:
        return NOT_SET_UP
    return "The speech model could not be loaded", _sentence(detail)


# Wording per cause, most specific class first: every subclass of `MediaSourceError` comes
# before the base class (unreadable audio). (detail, spoken language) → (title, message).
WORDING: list[tuple[type[Exception], Callable[[str, LanguageProfile], tuple[str, str]]]] = [
    (UnsupportedMediaError, lambda _detail, _spoken: UNSUPPORTED),
    (
        RecordingTooLongError,
        lambda detail, _spoken: ("The recording is too long", f"{_sentence(detail)} {CUT_IT}"),
    ),
    (
        MediaTooLargeError,
        lambda detail, _spoken: (ERROR_TITLES[413], f"{_sentence(detail)} {CUT_IT}"),
    ),
    (
        SpeechModelMissingError,
        lambda _detail, spoken: (
            f"The {spoken.name} speech model is not downloaded",
            "This server keeps its speech models offline. Ask whoever runs Parlance to run: "
            "parlance download-speech-models",
        ),
    ),
    (TranscriberUnavailableError, _transcriber_missing),
    (FfmpegMissingError, lambda _detail, _spoken: NO_FFMPEG),
    (
        NoSpeechError,
        lambda _detail, spoken: (
            "No speech was found",
            f"The recording is silent, or the speech is not {spoken.name}. Check the spoken "
            "language and try again. Nothing was sent to the translation model.",
        ),
    ),
    (MediaSourceError, lambda _detail, _spoken: UNREADABLE),
]


def error_text(exc: HTTPException, spoken: LanguageProfile) -> tuple[str, str]:
    """A title and message for the error panel; the cause only picks the wording.

    Messages are fixed text or the shared error's own detail, never customer text.
    """
    detail = str(exc.detail)
    for kind, wording in WORDING:
        if isinstance(exc.__cause__, kind):
            return wording(detail, spoken)
    return ERROR_TITLES.get(exc.status_code, "Error"), detail


def _languages() -> list[Choice]:
    return [Choice(code, get_profile(code).name) for code in available_languages()]


def _formats_help() -> str:
    def names(suffixes: frozenset[str]) -> str:
        labels = [SUFFIX_LABELS.get(s, s.lstrip(".").upper()) for s in sorted(suffixes)]
        return ", ".join(labels[:-1]) + f" or {labels[-1]}"

    return f"Audio: {names(AUDIO_SUFFIXES)}. Video: {names(VIDEO_SUFFIXES)}."


def _limits_help(limits: MediaLimits) -> str:
    return f"Up to {limits.max_bytes / 1024 / 1024:g} MB and {limits.max_seconds / 60:g} minutes."


def _page(
    request: Request,
    pipeline: TranslationPipeline,
    limits: MediaLimits,
    retention: str,
    *,
    job_id: str | None = None,
    notice: tuple[str, str] | None = None,
    status_code: int = 200,
) -> HTMLResponse:
    return templates.TemplateResponse(
        request,
        "translate_media.html",
        {
            "page": "translate",
            "languages": _languages(),
            "default_source": DEFAULT_SOURCE,
            "default_target": DEFAULT_TARGET,
            "formats": FORMATS,
            "modes": [m for m in MODES if m.value not in (Mode.GOOGLE.value, Mode.DEEPL.value)],
            "default_mode": DEFAULT_MODE,
            "domains": FALLBACK_DOMAINS,
            "selected_domain": DEFAULT_DOMAIN,
            "loading": True,
            "available": True,
            "register_groups": register_groups(available_languages()),
            "models": model_choices(pipeline),
            "accept": ACCEPT,
            "formats_help": _formats_help(),
            "limits_help": _limits_help(limits),
            "retention": retention,
            "job_id": job_id,
            "notice": notice,
        },
        status_code=status_code,
    )


@router.get(PAGE_URL, response_class=HTMLResponse)
def media_page(
    request: Request,
    pipeline: PipelineDep,
    options: MediaOptionsDep,
    jobs: MediaJobsDep,
    job: Annotated[str | None, Query()] = None,
) -> HTMLResponse:
    """The form at once; with ``?job=<id>`` the result area loads that job after the page."""
    return _page(request, pipeline, options.limits, jobs.retention, job_id=job)


@router.post(PAGE_URL, response_class=HTMLResponse)
def start_media(
    request: Request,
    pipeline: PipelineDep,
    options: MediaOptionsDep,
    jobs: MediaJobsDep,
    *,
    domain: DocumentDomainDep,
    file: Annotated[UploadFile | None, File()] = None,
    source_lang: Annotated[str, Form()] = DEFAULT_SOURCE,
    target_lang: Annotated[str, Form()] = DEFAULT_TARGET,
    subtitle_format: Annotated[str, Form(alias="format")] = SubtitleFormat.SRT.value,
    register_id: Annotated[str, Form(alias="register")] = "",
    mode: Annotated[str, Form()] = DEFAULT_MODE,
    model: Annotated[str, Form()] = "",
) -> HTMLResponse:
    """Start transcribing and translating one recording in the background.

    The type and size are checked here, before the upload is copied or a job starts; the
    length is checked by the job, before anything is transcribed.
    """
    form = _Form(file, source_lang, target_lang, subtitle_format, domain, register_id, mode, model)
    try:
        job, path, translation_request = _receive(form, options.limits)
    except _RefusedError as refused:
        return error(request, refused.status_code, refused.title, refused.message)
    spoken = get_profile(translation_request.source_lang)
    chosen_format = SubtitleFormat(subtitle_format)

    def work(job: MediaJob) -> MediaTranslation:
        try:
            return media_or_http_error(
                pipeline,
                options,
                path,
                translation_request,
                subtitle_format=chosen_format,
                progress=job,
            )
        except HTTPException as exc:
            raise JobFailedError(JobFailure(exc.status_code, *error_text(exc, spoken))) from exc
        finally:
            job.delete_recording()

    try:
        jobs.start(job, work)
    except TooManyJobsError:
        job.delete_recording()
        return error(
            request,
            429,
            "Recordings are already in progress",
            f"{jobs.max_running} recordings are in progress now. Wait for one to finish, "
            "then try again.",
        )
    response = _job_state(request, job.view(), jobs.retention)
    response.headers["HX-Push-Url"] = f"{PAGE_URL}?job={job.id}"
    return response


@dataclass(frozen=True)
class _Form:
    file: UploadFile | None
    source_lang: str
    target_lang: str
    subtitle_format: str
    domain: str | None
    register_id: str
    mode: str
    model: str


class _RefusedError(Exception):
    """The upload cannot start a job: the error panel to show instead (no customer text)."""

    def __init__(self, status_code: int, title: str, message: str) -> None:
        super().__init__(title)
        self.status_code, self.title, self.message = status_code, title, message


def _receive(form: _Form, limits: MediaLimits) -> tuple[MediaJob, Path, TranslationRequest]:
    """Validate the form and the upload, and copy the recording into a new job's folder."""
    if form.file is None or not form.file.filename:
        raise _RefusedError(422, ERROR_TITLES[422], "Choose a recording to translate.")
    try:
        chosen_format = SubtitleFormat(form.subtitle_format)
        spoken, subtitles = get_profile(form.source_lang), get_profile(form.target_lang)
        request = TranslationRequest(
            text="",
            source_lang=form.source_lang,
            target_lang=form.target_lang,
            domain=form.domain,
            register_id=form.register_id or None,
            mode=form.mode,  # validated by pydantic
            model=form.model or None,
        )
    except RequestError as exc:  # unknown language: the profiles' own message, no text
        raise _RefusedError(422, ERROR_TITLES[422], str(exc)) from exc
    except (ValueError, ValidationError) as exc:
        # Only fixed text: nothing from the form is echoed.
        message = "Choose a mode and format from the list."
        raise _RefusedError(422, ERROR_TITLES[422], message) from exc
    filename = form.file.filename
    try:
        suffix = check_upload(filename, form.file.size or 0, limits)
    except UnsupportedMediaError as exc:
        raise _RefusedError(415, *UNSUPPORTED) from exc
    except MediaTooLargeError as exc:
        raise _RefusedError(413, ERROR_TITLES[413], f"{_sentence(str(exc))} {CUT_IT}") from exc
    job = MediaJob(
        _display_name(filename),
        source_code=spoken.code,
        target_code=subtitles.code,
        domain=form.domain,
        mode=request.mode.value,
        subtitle_format=chosen_format,
    )
    path = job.recording_path(suffix)
    try:
        _copy_upload(form.file, path, limits.max_bytes)
    except MediaTooLargeError as exc:
        job.delete_recording()
        raise _RefusedError(413, ERROR_TITLES[413], f"{_sentence(str(exc))} {CUT_IT}") from exc
    return job, path, request


def _copy_upload(file: UploadFile, path: Path, max_bytes: int) -> None:
    """Copy the spooled upload to ``path`` in chunks, refusing it once over ``max_bytes``."""
    copied = 0
    with path.open("wb") as out:
        while chunk := file.file.read(COPY_CHUNK_BYTES):
            copied += len(chunk)
            if copied > max_bytes:
                raise MediaTooLargeError(
                    f"the file is over {max_bytes / 1024 / 1024:.0f} MB, the limit"
                )
            out.write(chunk)


@router.get(JOBS_URL + "/{job_id}", response_class=HTMLResponse)
def job_state(request: Request, job_id: str, jobs: MediaJobsDep) -> HTMLResponse:
    """Where a job is (the progress panel polls this): progress, result, or why it ended."""
    job = jobs.get(job_id)
    if job is None:
        return _gone(request, jobs.retention)
    return _job_state(request, job.view(), jobs.retention)


@router.post(JOBS_URL + "/{job_id}/cancel", response_class=HTMLResponse)
def cancel_job(request: Request, job_id: str, jobs: MediaJobsDep) -> HTMLResponse:
    """Stop before the next model call; during transcription, once it ends (PAR-153)."""
    job = jobs.get(job_id)
    if job is None:
        return _gone(request, jobs.retention)
    job.cancel()
    return _job_state(request, job.view(), jobs.retention)


@router.get(JOBS_URL + "/{job_id}/cues", response_class=HTMLResponse)
def job_cues(
    request: Request,
    job_id: str,
    jobs: MediaJobsDep,
    show: Annotated[Literal["check", "all"], Query()] = "check",
    page: Annotated[int, Query(ge=1)] = 1,
) -> HTMLResponse:
    """One page of the cue table: every cue, or only those to check."""
    job = jobs.get(job_id)
    view = job.view() if job is not None else None
    if view is None or view.result is None:
        return _gone(request, jobs.retention)
    return templates.TemplateResponse(
        request, "_media_cues.html", _cues_context(view, view.result, show, page)
    )


@router.get(JOBS_URL + "/{job_id}/{file_name}", response_model=None)
def download(
    request: Request,
    job_id: str,
    file_name: str,
    *,
    pipeline: PipelineDep,
    options: MediaOptionsDep,
    jobs: MediaJobsDep,
) -> Response:
    """A subtitle or transcript file. The route's name is generic (``subtitles.en.srt``);
    the page's link asks the browser to save it under the recording's own name."""
    job = jobs.get(job_id)
    view = job.view() if job is not None else None
    if view is None or view.result is None:
        return _gone_page(request, pipeline, options.limits, jobs.retention)
    for offered in view.downloads():
        if offered.url_name == file_name:
            return Response(
                content=view.result.outputs[offered.kind].encode("utf-8"),
                media_type=DOWNLOADS[offered.kind][1],
                headers={"Content-Disposition": "attachment"},
            )
    return _gone_page(request, pipeline, options.limits, jobs.retention)


# --- rendering ------------------------------------------------------------------------


@dataclass(frozen=True)
class Check:
    pill: str  # CSS class: "missing" (not translated) or "wrong"
    label: str
    hint: str


@dataclass(frozen=True)
class CueRow:
    number: int
    start: str
    end: str
    source_text: str
    text: str
    translated: bool
    checks: list[Check]


def clock(milliseconds: int) -> str:
    """``252080`` → ``"00:04:12.080"`` (as the subtitles write it, with a dot)."""
    hours, rest = divmod(milliseconds, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    seconds, millis = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{millis:03d}"


def short_clock(milliseconds: int) -> str:
    """``764000`` → ``"12:44"``, ``3_725_000`` → ``"1:02:05"``."""
    hours, rest = divmod(round(milliseconds / 1000), 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes}:{seconds:02d}"


def _checks(cue: SubtitleCue, reasons: tuple[str, ...], target: LanguageProfile) -> list[Check]:
    checks = []
    for reason in reasons:
        if reason.startswith("not translated"):
            checks.append(Check("missing", "✗ not translated", _sentence(reason)))
        elif reason == REPEATED_TEXT_WARNING:
            checks.append(
                Check("wrong", "repeated text", "The transcript may repeat or invent words here.")
            )
        elif reason == TOO_MANY_LINES_WARNING:
            lines = len(cue_lines(cue, target))
            checks.append(Check("wrong", f"{lines} lines", _sentence(reason)))
        else:  # a model warning on this cue (e.g. a glossary term not used)
            checks.append(Check("wrong", "check", _sentence(reason)))
    return checks


def _rows(result: MediaTranslation, target: LanguageProfile) -> list[CueRow]:
    return [
        CueRow(
            number=number,
            start=clock(cue.start_ms),
            end=clock(cue.end_ms),
            source_text=cue.source_text,
            text=cue.text,
            translated=not any(r.startswith("not translated") for r in reasons),
            checks=_checks(cue, reasons, target),
        )
        for number, (cue, reasons) in enumerate(zip(result.cues, result.checks, strict=True), 1)
    ]


def _cues_context(
    job: MediaJobView, result: MediaTranslation, show: str, page: int
) -> dict[str, object]:
    target = get_profile(job.target_code)
    rows = _rows(result, target)
    shown = [row for row in rows if row.checks] if show == "check" else rows
    pages = max(1, -(-len(shown) // CUES_PER_PAGE))
    page = min(page, pages)
    first = (page - 1) * CUES_PER_PAGE
    return {
        "job": job,
        "rows": shown[first : first + CUES_PER_PAGE],
        "show": show,
        "page": page,
        "pages": pages,
        "shown": len(shown),
        "total": len(rows),
        "to_check": result.to_check,
        "source_name": get_profile(job.source_code).name,
        "target_name": target.name,
        "jobs_url": JOBS_URL,
    }


def _summary(result: MediaTranslation) -> dict[str, int]:
    repeated = sum(1 for reasons in result.checks if REPEATED_TEXT_WARNING in reasons)
    long_cues = sum(1 for reasons in result.checks if TOO_MANY_LINES_WARNING in reasons)
    return {
        "untranslated": result.untranslated,
        "repeated": repeated,
        "long": long_cues,
        "with_warning": result.to_check - result.untranslated,
    }


def _job_state(request: Request, job: MediaJobView, retention: str) -> HTMLResponse:
    if job.failure is not None:
        failure = job.failure
        return error(request, failure.status_code, failure.title, failure.message)
    if job.result is not None:
        result = job.result
        show = "check" if result.to_check else "all"
        context = {
            **_cues_context(job, result, show, 1),
            "result": result,
            "summary": _summary(result),
            "downloads": job.downloads(),
            "last_end": short_clock(result.cues[-1].end_ms) if result.cues else "",
            "retention": retention,
        }
        return templates.TemplateResponse(request, "_media_result.html", context)
    template = "_media_cancelled.html" if job.status == "cancelled" else "_media_job.html"
    return templates.TemplateResponse(
        request,
        template,
        {
            "job": job,
            "retention": retention,
            "jobs_url": JOBS_URL,
            "duration": duration_label(job.duration) if job.duration is not None else None,
            "source_name": get_profile(job.source_code).name,
        },
    )


def gone_message(retention: str) -> str:
    return (
        f"Results are kept for {retention} and do not survive a server restart. "
        "Upload the recording again."
    )


def _gone(request: Request, retention: str) -> HTMLResponse:
    """A job that expired or was lost in a restart: a 404 panel (which ends the polling)."""
    return error(request, 404, GONE_TITLE, gone_message(retention))


def _gone_page(
    request: Request, pipeline: TranslationPipeline, limits: MediaLimits, retention: str
) -> HTMLResponse:
    """A download link followed after the result expired: the page, saying so."""
    notice = (GONE_TITLE, gone_message(retention))
    return _page(request, pipeline, limits, retention, notice=notice, status_code=404)


def _display_name(filename: str) -> str:
    """The file's own name, without any folder a browser sent along."""
    return filename.replace("\\", "/").rsplit("/", maxsplit=1)[-1]
