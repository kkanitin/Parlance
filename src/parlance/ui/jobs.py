"""Background jobs the UI runs and keeps for a while (ADR 0011): documents and recordings.

A document (PAR-151) or a recording (PAR-153) can take longer than any request should
wait, and htmx swaps HTML, not files. So the page starts a `Job` on its own daemon
thread and polls it; the job reports progress, can be cancelled between model calls,
and keeps its finished result for download.

Ended jobs (finished, cancelled, failed) live for the store's ``retention_seconds``
after they end and at most ``max_kept`` are held (the oldest goes first); at most
``max_running`` run at once. Everything is in this process's memory: a restart loses
it, and the app runs one worker. A job's id is the only way to reach it: unguessable
(`secrets.token_urlsafe`), and never written to Parlance's logs (uvicorn's access log
records request paths, which hold it; see ADR 0011). Nothing here logs customer text.

This module is the mechanism only; `document_store.py` and `media_store.py` define what
each kind of job reports.
"""

import logging
import secrets
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from parlance.api.dependencies import INTERNAL_ERROR_DETAIL

logger = logging.getLogger(__name__)

RETENTION_SECONDS = 60 * 60
MAX_KEPT = 20
MAX_RUNNING = 4

ENDED = frozenset({"finished", "cancelled", "failed"})


def retention_label(seconds: int) -> str:
    """``3600`` → ``"1 hour"``, ``5400`` → ``"90 minutes"`` (as the page states it)."""
    if seconds % 3600 == 0:
        hours = seconds // 3600
        return f"{hours} hour" if hours == 1 else f"{hours} hours"
    minutes = max(1, seconds // 60)
    return f"{minutes} minute" if minutes == 1 else f"{minutes} minutes"


class TooManyJobsError(Exception):
    """The store's ``max_running`` jobs are already running."""


@dataclass(frozen=True)
class JobFailure:
    """Why a job failed, as the error panel shows it (no customer text)."""

    status_code: int
    title: str
    message: str


class JobFailedError(Exception):
    """Raised by a job's work with what the page should show."""

    def __init__(self, failure: JobFailure) -> None:
        super().__init__(failure.title)
        self.failure = failure


class Job[R]:
    """One background task: its status, cancel switch, and result or failure.

    A subclass adds its own progress counters (guarded by ``self._lock``) and a view.
    ``status`` is ``initial_status`` until the work moves it on; any status not in
    `ENDED` counts as running.
    """

    thread_name = "parlance-ui-job"

    def __init__(self, name: str, *, initial_status: str) -> None:
        self.id = secrets.token_urlsafe(16)
        self._name = name  # the uploaded file name: shown on the page only, never logged
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._status = initial_status
        self._result: R | None = None
        self._failure: JobFailure | None = None
        self.ended_at: float | None = None
        self._thread: threading.Thread | None = None

    def should_stop(self) -> bool:
        return self._cancel.is_set()

    def cancel(self) -> None:
        """Ask the job to stop before its next model call; calls in flight finish."""
        self._cancel.set()

    def _set_status(self, status: str) -> None:
        with self._lock:
            if self._status not in ENDED:
                self._status = status

    def finish(self, result: R, now: float) -> None:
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
            return self._status not in ENDED

    def join(self, timeout: float | None = None) -> None:
        """Wait for the job's thread (tests and shutdown)."""
        if self._thread is not None:
            self._thread.join(timeout)


class JobStore[J: Job[Any]]:
    """Jobs by id: running ones until they end, ended ones for a limited time.

    ``cancelled`` are the exceptions a job's work raises when it stopped because it was
    asked to (the job ends "cancelled", not "failed").
    """

    def __init__(
        self,
        *,
        cancelled: tuple[type[BaseException], ...],
        retention_seconds: int = RETENTION_SECONDS,
        max_kept: int = MAX_KEPT,
        max_running: int = MAX_RUNNING,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.retention_seconds = retention_seconds
        self.max_running = max_running
        self._cancelled = cancelled
        self._max_kept = max_kept
        self._clock = clock
        self._unexpected = JobFailure(500, "The translation failed", INTERNAL_ERROR_DETAIL)
        self._jobs: OrderedDict[str, J] = OrderedDict()
        self._lock = threading.Lock()

    @property
    def retention(self) -> str:
        return retention_label(self.retention_seconds)

    def start(self, job: J, work: Callable[[J], Any]) -> J:
        """Run ``work`` for ``job`` on a daemon thread (closing the app never waits on it)."""
        with self._lock:
            self._expire()
            if sum(j.running for j in self._jobs.values()) >= self.max_running:
                raise TooManyJobsError
            self._jobs[job.id] = job
        thread = threading.Thread(
            target=self._run, args=(job, work), name=job.thread_name, daemon=True
        )
        job._thread = thread
        thread.start()
        return job

    def get(self, job_id: str) -> J | None:
        with self._lock:
            self._expire()
            return self._jobs.get(job_id)

    def cancel_all(self) -> None:
        """Stop every running job before its next model call (server shutdown)."""
        with self._lock:
            jobs = list(self._jobs.values())
        for job in jobs:
            job.cancel()

    def _run(self, job: J, work: Callable[[J], Any]) -> None:
        try:
            result = work(job)
        except self._cancelled:
            job.mark_cancelled(self._clock())
        except JobFailedError as exc:
            job.fail(exc.failure, self._clock())
        except Exception as exc:  # never let a job die silently while "running"
            logger.error("UI job failed: %s", type(exc).__name__)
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
