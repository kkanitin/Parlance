"""Document translations the UI runs in the background and keeps for download (ADR 0011).

A document is translated block by block, which can take longer than any request should
wait (PAR-151), and htmx swaps HTML, not files (PAR-150). So the document page starts a
`DocumentJob` (a `jobs.Job`) on its own thread and polls it; the job counts blocks as
they finish, can be cancelled between blocks, and keeps the finished DOCX and report for
download. The store, retention and limits are `jobs.JobStore`'s.
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated, Literal, cast

from fastapi import Depends

from parlance.documents.report import BlockOutcome
from parlance.documents.service import DocumentTranslation
from parlance.documents.translate import DocumentCancelledError
from parlance.ui.jobs import (
    MAX_KEPT,
    MAX_RUNNING,
    RETENTION_SECONDS,
    Job,
    JobFailedError,
    JobFailure,
    JobStore,
    TooManyJobsError,
    retention_label,
)

__all__ = [
    "MAX_KEPT",
    "MAX_RUNNING",
    "RETENTION_SECONDS",
    "DocumentJob",
    "DocumentJobStore",
    "DocumentJobsDep",
    "JobFailedError",
    "JobFailure",
    "JobView",
    "TooManyJobsError",
    "get_document_jobs",
    "retention_label",
]

JobStatus = Literal["reading", "translating", "finished", "cancelled", "failed"]
RUNNING: frozenset[JobStatus] = frozenset({"reading", "translating"})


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


class DocumentJob(Job[DocumentTranslation]):
    """One document being translated; its thread reports progress through these methods.

    It is the `DocumentProgress` that `translate_file` calls, so ``should_stop`` is the
    cancel switch, checked before each block's model call.
    """

    thread_name = "parlance-ui-document"

    def __init__(
        self,
        name: str,
        *,
        source_code: str,
        target_code: str,
        domain: str | None,
    ) -> None:
        super().__init__(name, initial_status="reading")
        self._source_code = source_code
        self._target_code = target_code
        self._domain = domain
        self._total: int | None = None
        self._counts = {"translated": 0, "skipped": 0, "failed": 0}

    # --- DocumentProgress -----------------------------------------------------------

    def started(self, blocks: int) -> None:
        with self._lock:
            self._total = blocks
        self._set_status("translating")

    def block_done(self, outcome: BlockOutcome) -> None:
        with self._lock:
            self._counts[outcome.status] += 1

    # --- state ----------------------------------------------------------------------

    def view(self) -> JobView:
        with self._lock:
            status = cast(JobStatus, self._status)
            return JobView(
                id=self.id,
                name=self._name,
                source_code=self._source_code,
                target_code=self._target_code,
                domain=self._domain,
                status=status,
                total=self._total,
                done=sum(self._counts.values()),
                translated=self._counts["translated"],
                skipped=self._counts["skipped"],
                failed=self._counts["failed"],
                cancelling=self._cancel.is_set() and status in RUNNING,
                result=self._result,
                failure=self._failure,
            )


class DocumentJobStore(JobStore[DocumentJob]):
    """Document jobs: a cancelled document ends with `DocumentCancelledError`."""

    def __init__(
        self,
        *,
        retention_seconds: int = RETENTION_SECONDS,
        max_kept: int = MAX_KEPT,
        max_running: int = MAX_RUNNING,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        super().__init__(
            cancelled=(DocumentCancelledError,),
            retention_seconds=retention_seconds,
            max_kept=max_kept,
            max_running=max_running,
            clock=clock,
        )


@lru_cache
def get_document_jobs() -> DocumentJobStore:
    """One store per process: the app runs one worker (docs/deploy.md, ADR 0011)."""
    return DocumentJobStore()


DocumentJobsDep = Annotated[DocumentJobStore, Depends(get_document_jobs)]
