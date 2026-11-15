"""Translated documents kept for download on the document page (PAR-150, ADR 0011).

htmx swaps HTML, not files, and a translated DOCX is too big to carry in a form as the
terminology QA report does, so the page keeps each finished translation in memory under
a random id and links to it. Entries live for `RETENTION_SECONDS` after they are kept
and at most `MAX_KEPT` are held (the oldest goes first); nothing is written to disk, so
a server restart loses them. The id is the only way to reach an entry: it is unguessable
(`secrets.token_urlsafe`) and never logged.
"""

import secrets
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache
from typing import Annotated

from fastapi import Depends

from parlance.documents.service import DocumentTranslation

RETENTION_SECONDS = 60 * 60
MAX_KEPT = 20


def retention_label(seconds: int) -> str:
    """``3600`` → ``"1 hour"``, ``5400`` → ``"90 minutes"`` (as the page states it)."""
    if seconds % 3600 == 0:
        hours = seconds // 3600
        return f"{hours} hour" if hours == 1 else f"{hours} hours"
    minutes = max(1, seconds // 60)
    return f"{minutes} minute" if minutes == 1 else f"{minutes} minutes"


@dataclass(frozen=True)
class KeptDocument:
    """One finished translation, ready to download."""

    id: str
    name: str  # the uploaded file name: shown on the page only, never logged or in a header
    source_code: str  # profile codes (``en``, ``th``); the target's names the download
    target_code: str
    domain: str | None
    translation: DocumentTranslation
    kept_at: float

    @property
    def download_name(self) -> str:
        return f"translated.{self.target_code}.docx"

    @property
    def report_name(self) -> str:
        return f"translated.{self.target_code}.report.json"


class DocumentStore:
    """Finished translations by id, for a limited time. Safe to call from threads."""

    def __init__(
        self,
        *,
        retention_seconds: int = RETENTION_SECONDS,
        max_kept: int = MAX_KEPT,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.retention_seconds = retention_seconds
        self._max_kept = max_kept
        self._clock = clock
        self._entries: OrderedDict[str, KeptDocument] = OrderedDict()
        self._lock = threading.Lock()

    @property
    def retention(self) -> str:
        return retention_label(self.retention_seconds)

    def keep(
        self,
        name: str,
        *,
        source_code: str,
        target_code: str,
        domain: str | None,
        translation: DocumentTranslation,
    ) -> KeptDocument:
        entry = KeptDocument(
            id=secrets.token_urlsafe(16),
            name=name,
            source_code=source_code,
            target_code=target_code,
            domain=domain,
            translation=translation,
            kept_at=self._clock(),
        )
        with self._lock:
            self._expire()
            self._entries[entry.id] = entry
            while len(self._entries) > self._max_kept:
                self._entries.popitem(last=False)
        return entry

    def get(self, document_id: str) -> KeptDocument | None:
        with self._lock:
            self._expire()
            return self._entries.get(document_id)

    def _expire(self) -> None:
        oldest = self._clock() - self.retention_seconds
        for key in [k for k, e in self._entries.items() if e.kept_at <= oldest]:
            del self._entries[key]


@lru_cache
def get_document_store() -> DocumentStore:
    """One store per process: the app runs one worker (docs/deploy.md, ADR 0011)."""
    return DocumentStore()


DocumentStoreDep = Annotated[DocumentStore, Depends(get_document_store)]
