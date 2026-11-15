"""Recordings the UI transcribes and translates in the background (PAR-152, ADR 0011).

A recording is transcribed in one pass and then translated a window of cues at a time,
which takes minutes, and its subtitles are files htmx cannot hand back. So the audio
and video page starts a `MediaJob` (a `jobs.Job`) and polls it, as the document page
does, and the job keeps the subtitles and transcript for download for an hour.

The uploaded recording is copied to a private temporary folder under a generic name
(``recording<suffix>``), so no message or path holds the uploaded name, and the folder
is deleted as soon as transcription ends (or the job ends, whichever comes first).

A job is the `MediaProgress` the service reports to (PAR-153): waiting for the
transcriber (one recording at a time per process: `TRANSCRIPTION_LOCK`, so a second
upload waits, and can be cancelled while it does), transcribing (no percentage: the
speech model reports nothing until it is done), then translating with cues done out of
the total. Cancel stops before the next model call; during transcription it takes
effect when transcription ends.
"""

import shutil
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal, cast

from fastapi import Depends

from parlance.subtitles.service import (
    MediaTranslation,
    OutputKind,
    SubtitleFormat,
    output_kinds,
    output_name,
)
from parlance.subtitles.translate import CaptionsCancelledError, TranslatedCaptions
from parlance.ui.jobs import (
    MAX_KEPT,
    MAX_RUNNING,
    RETENTION_SECONDS,
    Job,
    JobFailure,
    JobStore,
)

MediaStatus = Literal["waiting", "transcribing", "translating", "finished", "cancelled", "failed"]
RUNNING: frozenset[MediaStatus] = frozenset({"waiting", "transcribing", "translating"})
# One transcription at a time per process: the speech model is large and not shared-safe.
TRANSCRIPTION_LOCK = threading.Lock()
WAIT_SLICE_SECONDS = 0.2  # how often a waiting job checks whether it was cancelled

# How each file is served: (route name, media type). The route's last segment is a real
# file name, so a browser that ignores the page's `download` name still saves a usable one.
DOWNLOADS = {
    OutputKind.SRT: ("subtitles.{code}.srt", "application/x-subrip; charset=utf-8"),
    OutputKind.VTT: ("subtitles.{code}.vtt", "text/vtt; charset=utf-8"),
    OutputKind.TRANSCRIPT: ("subtitles.{code}.transcript.txt", "text/plain; charset=utf-8"),
}
BUTTON_LABELS = {
    OutputKind.SRT: "Download SRT",
    OutputKind.VTT: "Download VTT",
    OutputKind.TRANSCRIPT: "Download transcript (TXT)",
}


@dataclass(frozen=True)
class Download:
    kind: OutputKind
    url_name: str  # the route's last segment, e.g. ``subtitles.en.srt``
    file_name: str  # what the page asks the browser to save it as, e.g. ``call.en.srt``
    label: str


@dataclass(frozen=True)
class MediaJobView:
    """A consistent snapshot of a media job, for one rendering."""

    id: str
    name: str  # the uploaded file name: shown on the page only, never logged or in a header
    stem: str  # the uploaded name without its suffix: names the downloads on the page
    source_code: str
    target_code: str
    domain: str | None
    mode: str
    subtitle_format: SubtitleFormat
    status: MediaStatus
    duration: float | None  # seconds; None until measured
    total: int | None  # cues; None while transcribing
    done: int
    untranslated: int
    calls: int
    cancelling: bool
    result: MediaTranslation | None
    failure: JobFailure | None

    @property
    def running(self) -> bool:
        return self.status in RUNNING

    @property
    def percent(self) -> int:
        return int(100 * self.done / self.total) if self.total else 0

    @property
    def translated(self) -> int:
        return self.done - self.untranslated

    def downloads(self) -> list[Download]:
        """What the result offers: the chosen subtitles (unless no cue was translated)
        and always the transcript."""
        kinds = output_kinds(self.subtitle_format)
        if self.result is not None and self.result.nothing_translated:
            kinds = [OutputKind.TRANSCRIPT]
        return [
            Download(
                kind,
                DOWNLOADS[kind][0].format(code=self.target_code),
                output_name(self.stem, self.target_code, kind),
                BUTTON_LABELS[kind],
            )
            for kind in kinds
        ]


class MediaJob(Job[MediaTranslation]):
    """One recording: transcribed, then translated a window of cues at a time."""

    thread_name = "parlance-ui-media"

    def __init__(
        self,
        name: str,
        *,
        source_code: str,
        target_code: str,
        domain: str | None,
        mode: str,
        subtitle_format: SubtitleFormat,
        transcription_lock: threading.Lock = TRANSCRIPTION_LOCK,
    ) -> None:
        super().__init__(name, initial_status="transcribing")
        self._transcription_lock = transcription_lock
        self._mode = mode
        self._stem = Path(name).stem or "recording"
        self._source_code = source_code
        self._target_code = target_code
        self._domain = domain
        self._format = subtitle_format
        self._duration: float | None = None
        self._total: int | None = None
        self._done = 0
        self._untranslated = 0
        self._calls = 0
        self.folder = Path(tempfile.mkdtemp(prefix="parlance-media-"))

    def recording_path(self, suffix: str) -> Path:
        """Where the upload is kept until it is transcribed: a generic name, private folder."""
        return self.folder / f"recording{suffix}"

    def delete_recording(self) -> None:
        """Remove the uploaded recording (and anything extracted from it)."""
        shutil.rmtree(self.folder, ignore_errors=True)

    # --- MediaProgress --------------------------------------------------------------

    def transcribing(self, seconds: float) -> None:
        with self._lock:
            self._duration = seconds

    @contextmanager
    def transcriber_turn(self) -> Iterator[None]:
        """Wait (cancellably) until no other recording is being transcribed, then hold it."""
        if not self._transcription_lock.acquire(blocking=False):
            self._set_status("waiting")
            while not self._transcription_lock.acquire(timeout=WAIT_SLICE_SECONDS):
                if self.should_stop():
                    raise CaptionsCancelledError
        try:
            if self.should_stop():
                raise CaptionsCancelledError
            self._set_status("transcribing")
            yield
        finally:
            self._transcription_lock.release()

    def transcribed(self, cues: int) -> None:
        self.delete_recording()  # not needed any more: only its transcript is used
        with self._lock:
            self._total = cues
        self._set_status("translating")

    def window_done(self, so_far: TranslatedCaptions, total: int) -> None:
        with self._lock:
            self._done = len(so_far.cues)
            self._total = total
            self._untranslated = so_far.untranslated
            self._calls = len(so_far.results)

    # --- state ----------------------------------------------------------------------

    def view(self) -> MediaJobView:
        with self._lock:
            status = cast(MediaStatus, self._status)
            return MediaJobView(
                id=self.id,
                name=self._name,
                stem=self._stem,
                source_code=self._source_code,
                target_code=self._target_code,
                domain=self._domain,
                mode=self._mode,
                subtitle_format=self._format,
                status=status,
                duration=self._duration,
                total=self._total,
                done=self._done,
                untranslated=self._untranslated,
                calls=self._calls,
                cancelling=self._cancel.is_set() and status in RUNNING,
                result=self._result,
                failure=self._failure,
            )


class MediaJobStore(JobStore[MediaJob]):
    """Media jobs (PAR-152): a cancelled recording ends with `CaptionsCancelledError`."""

    def __init__(
        self,
        *,
        retention_seconds: int = RETENTION_SECONDS,
        max_kept: int = MAX_KEPT,
        max_running: int = MAX_RUNNING,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(
            cancelled=(CaptionsCancelledError,),
            retention_seconds=retention_seconds,
            max_kept=max_kept,
            max_running=max_running,
            clock=clock,
        )

    def cancel_all(self) -> None:
        """Stop every job (server shutdown) and delete every recording still on disk.

        Job threads are daemons, so at exit they never reach the ``finally`` that deletes
        their recording; customer audio must not outlive the process in a temp folder.
        """
        super().cancel_all()
        with self._lock:
            jobs = list(self._jobs.values())
        for job in jobs:
            job.delete_recording()


@lru_cache
def get_media_jobs() -> MediaJobStore:
    """One store per process: the app runs one worker (docs/deploy.md, ADR 0011)."""
    return MediaJobStore()


MediaJobsDep = Annotated[MediaJobStore, Depends(get_media_jobs)]
