"""Document translations the UI runs in the background and keeps for download (ADR 0011).

A document is translated block by block, which can take longer than any request should
wait (PAR-151), and htmx swaps HTML, not files (PAR-150). So the document page starts a
`DocumentJob` on its own thread and polls it; the job counts blocks as they finish, can
be cancelled between blocks, and keeps the finished DOCX and report for download.

Finished, cancelled and failed jobs live for `RETENTION_SECONDS` after they end and at
most `MAX_KEPT` are held (the oldest goes first); at most `MAX_RUNNING` run at once.
Everything is in this process's memory: a restart loses it, and the app runs one worker.
A job's id is the only way to reach it: unguessable (`secrets.token_urlsafe`), and never
written to Parlance's logs (uvicorn's access log records request paths, which hold it;
see ADR 0011). Nothing here logs customer text.
"""

import logging
import secrets
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Literal

from fastapi import Depends

from parlance.api.dependencies import INTERNAL_ERROR_DETAIL
from parlance.documents.report import BlockOutcome
from parlance.documents.service import DocumentTranslation
from parlance.documents.translate import DocumentCancelledError

logger = logging.getLogger(__name__)

RETENTION_SECONDS = 60 * 60
MAX_KEPT = 20
MAX_RUNNING = 4

JobStatus = Literal["reading", "translating", "finished", "cancelled", "failed"]
RUNNING: frozenset[JobStatus] = frozenset({"reading", "translating"})


def retention_label(seconds: int) -> str:
    """``3600`` → ``"1 hour"``, ``5400`` → ``"90 minutes"`` (as the page states it)."""
    if seconds % 3600 == 0:
        hours = seconds // 3600
        return f"{hours} hour" if hours == 1 else f"{hours} hours"
    minutes = max(1, seconds // 60)
    return f"{minutes} minute" if minutes == 1 else f"{minutes} minutes"


class TooManyJobsError(Exception):
    """`MAX_RUNNING` documents are already translating."""


@dataclass(frozen=True)
class JobFailure:
    """Why a job failed, as the error panel shows it (no customer text)."""

    status_code: int
    title: str
    message: str


@dataclass(frozen=True)
class JobView:
    """A consistent snapshot of a job, for one rendering."""

    id: str
    name: str  # the uploaded file name: shown on the page only, never logged or in a header
    source_code: str  # profile codes (``en``, ``th``); the target's names the download
    target_code: str
    domain: str | None
    status: JobStatus
    total: int | None  # blocks to translate; None while the file is being read
    done: int
    translated: int
    skipped: int
    failed: int
    cancelling: bool
    result: DocumentTranslation | None
    failure: JobFailure | None

    @property
    def running(self) -> bool:
        return self.status in RUNNING

    @property
    def percent(self) -> int:
        return int(100 * self.done / self.total) if self.total else 0

    @property
    def download_name(self) -> str:
        return f"translated.{self.target_code}.docx"

    @property
    def report_name(self) -> str:
        return f"translated.{self.target_code}.report.json"


class DocumentJob:
    """One document being translated; its thread reports progress through these methods.

    It is the `DocumentProgress` that `translate_file` calls, so ``should_stop`` is the
    cancel switch, checked before each block's model call.
    """

    def __init__(
        self,
        name: str,
        *,
        source_code: str,
        target_code: str,
        domain: str | None,
    ) -> None:
        self.id = secrets.token_urlsafe(16)
        self._name = name
        self._source_code = source_code
        self._target_code = target_code
        self._domain = domain
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._status: JobStatus = "reading"
        self._total: int | None = None
        self._counts = {"translated": 0, "skipped": 0, "failed": 0}
        self._result: DocumentTranslation | None = None
        self._failure: JobFailure | None = None
        self.ended_at: float | None = None
        self._thread: threading.Thread | None = None

    # --- DocumentProgress -----------------------------------------------------------

    def started(self, blocks: int) -> None:
        with self._lock:
            self._total = blocks
            self._status = "translating"

    def block_done(self, outcome: BlockOutcome) -> None:
        with self._lock:
            self._counts[outcome.status] += 1

    def should_stop(self) -> bool:
        return self._cancel.is_set()

    # --- state ----------------------------------------------------------------------

    def cancel(self) -> None:
        """Ask the job to stop before its next block; calls already in flight finish."""
        self._cancel.set()

    def finish(self, result: DocumentTranslation, now: float) -> None:
        with self._lock:
            self._result = result
            self._status = "finished"
            self.ended_at = now

    def fail(self, failure: JobFailure, now: float) -> None:
        with self._lock:
            self._failure = failure
            self._status = "failed"
            self.ended_at = now

    def mark_cancelled(self, now: float) -> None:
        with self._lock:
            self._status = "cancelled"
            self.ended_at = now

    @property
    def running(self) -> bool:
        with self._lock:
            return self._status in RUNNING

    def join(self, timeout: float | None = None) -> None:
        """Wait for the job's thread (tests and shutdown)."""
        if self._thread is not None:
            self._thread.join(timeout)

    def view(self) -> JobView:
        with self._lock:
            return JobView(
                id=self.id,
                name=self._name,
                source_code=self._source_code,
                target_code=self._target_code,
                domain=self._domain,
                status=self._status,
                total=self._total,
                done=sum(self._counts.values()),
                translated=self._counts["translated"],
                skipped=self._counts["skipped"],
                failed=self._counts["failed"],
                cancelling=self._cancel.is_set() and self._status in RUNNING,
                result=self._result,
                failure=self._failure,
            )


# The work a job runs: translate (reporting to the job) and return the result, or raise
# `JobFailedError` with what the page should show.
Work = Callable[[DocumentJob], DocumentTranslation]


class JobFailedError(Exception):
    def __init__(self, failure: JobFailure) -> None:
        super().__init__(failure.title)
        self.failure = failure


class DocumentJobStore:
    """Jobs by id: running ones until they end, ended ones for a limited time."""

    def __init__(
        self,
        *,
        retention_seconds: int = RETENTION_SECONDS,
        max_kept: int = MAX_KEPT,
        max_running: int = MAX_RUNNING,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.retention_seconds = retention_seconds
        self.max_running = max_running
        self._max_kept = max_kept
        self._clock = clock
        self._unexpected = JobFailure(500, "The translation failed", INTERNAL_ERROR_DETAIL)
        self._jobs: OrderedDict[str, DocumentJob] = OrderedDict()
        self._lock = threading.Lock()

    @property
    def retention(self) -> str:
        return retention_label(self.retention_seconds)

    def start(self, job: DocumentJob, work: Work) -> DocumentJob:
        """Run ``work`` for ``job`` on a daemon thread (closing the app never waits on it)."""
        with self._lock:
            self._expire()
            if sum(j.running for j in self._jobs.values()) >= self.max_running:
                raise TooManyJobsError
            self._jobs[job.id] = job
        thread = threading.Thread(
            target=self._run, args=(job, work), name="parlance-ui-document", daemon=True
        )
        job._thread = thread
        thread.start()
        return job

    def get(self, job_id: str) -> DocumentJob | None:
        with self._lock:
            self._expire()
            return self._jobs.get(job_id)

    def cancel_all(self) -> None:
        """Stop every running job before its next model call (server shutdown)."""
        with self._lock:
            jobs = list(self._jobs.values())
        for job in jobs:
            job.cancel()

    def _run(self, job: DocumentJob, work: Work) -> None:
        try:
            result = work(job)
        except DocumentCancelledError:
            job.mark_cancelled(self._clock())
        except JobFailedError as exc:
            job.fail(exc.failure, self._clock())
        except Exception as exc:  # never let a job die silently in "translating"
            logger.error("UI document job failed: %s", type(exc).__name__)
            job.fail(self._unexpected, self._clock())
        else:
            job.finish(result, self._clock())

    def _expire(self) -> None:
        now = self._clock()
        ended = [
            (key, job.ended_at)
            for key, job in self._jobs.items()
            if not job.running and job.ended_at is not None
        ]
        for key, ended_at in ended:
            if ended_at <= now - self.retention_seconds:
                del self._jobs[key]
        ended = [(k, e) for k, e in ended if k in self._jobs]
        for key, _ in ended[: max(0, len(ended) - self._max_kept)]:
            del self._jobs[key]


@lru_cache
def get_document_jobs() -> DocumentJobStore:
    """One store per process: the app runs one worker (docs/deploy.md, ADR 0011)."""
    return DocumentJobStore()


DocumentJobsDep = Annotated[DocumentJobStore, Depends(get_document_jobs)]
