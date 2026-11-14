"""The translation record: what a generated translation of a Markdown file was made from.

One JSON file per target language (e.g. ``README.th.json``) holds the source file's
content hash and commit, the model and date, every segment's source, machine output,
current translation and review status, and each run's cost. The translated page, its
banner and the language switcher are rendered from it, so the review status shown on a
page always comes from here, never from hand-written text.
"""

import hashlib
import re
import unicodedata
from datetime import date
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

SegmentStatus = Literal["unreviewed", "approved", "corrected"]
ReviewState = Literal["reviewed", "partly reviewed", "unreviewed"]
BODY = "body"  # a segment of the source file; banner segments are "banner:<variant>"

# The language switcher at the top of every page. Its region is written by Parlance and
# left out of the content hash: the English page's switcher carries each translation's
# review status, so finishing a review must not make the translations look stale.
SWITCHER_START = "<!-- parlance:languages:start -->"
SWITCHER_END = "<!-- parlance:languages:end -->"
_SWITCHER = re.compile(
    rf"{re.escape(SWITCHER_START)}.*?{re.escape(SWITCHER_END)}[ \t]*\r?\n(?:[ \t]*\r?\n)?",
    re.DOTALL,
)


class SegmentRecord(BaseModel):
    """One translated piece of prose (model-facing text, with ``{{n}}`` tokens)."""

    part: str = BODY
    source: str
    machine_output: str  # what the model wrote
    translation: str  # what the page shows: the machine output, or the reviewer's correction
    status: SegmentStatus = "unreviewed"
    reviewer: str | None = None
    reviewed_on: date | None = None
    warnings: list[str] = Field(default_factory=list)

    @property
    def reviewed(self) -> bool:
        return self.status != "unreviewed"


class RunRecord(BaseModel):
    """One `parlance markdown translate` run for this language."""

    on: date
    model: str | None
    mode: str
    prompt_version: str | None
    translated: int  # segments sent to the model
    reused: int  # segments kept from the record (no model call)
    failed: int
    input_tokens: int
    output_tokens: int
    cost_usd: float | None


class TranslationRecord(BaseModel):
    source_path: str  # relative to the record's project root, e.g. "README.md"
    source_lang: str
    target_lang: str
    domain: str
    order: int = 0  # position in the language switcher (languages in the order first added)
    source_sha256: str  # content hash, switcher region excluded (`source_hash`)
    source_commit: str  # the commit holding that content (for people; the hash decides)
    model: str  # the model of the latest run that translated anything
    translated_on: date
    segments: list[SegmentRecord] = Field(default_factory=list)
    runs: list[RunRecord] = Field(default_factory=list)

    def body(self) -> list[SegmentRecord]:
        return [s for s in self.segments if s.part == BODY]

    def find(self, part: str, source: str) -> SegmentRecord | None:
        for segment in self.segments:
            if segment.part == part and segment.source == source:
                return segment
        return None

    @property
    def review_state(self) -> ReviewState:
        """Reviewed only when every segment is approved or corrected."""
        reviewed = sum(s.reviewed for s in self.segments)
        if self.segments and reviewed == len(self.segments):
            return "reviewed"
        return "partly reviewed" if reviewed else "unreviewed"

    @property
    def reviewers(self) -> list[str]:
        return sorted({s.reviewer for s in self.segments if s.reviewer})

    @property
    def last_reviewed_on(self) -> date | None:
        return max((s.reviewed_on for s in self.segments if s.reviewed_on), default=None)


def strip_switcher(text: str) -> str:
    """``text`` without the language switcher region (and the blank line after it)."""
    return _SWITCHER.sub("", text, count=1)


def source_hash(text: str) -> str:
    """The content hash of a source file: switcher removed, line endings normalised."""
    body = strip_switcher(text).replace("\r\n", "\n")
    return hashlib.sha256(unicodedata.normalize("NFC", body).encode("utf-8")).hexdigest()


def read_record(path: Path) -> TranslationRecord | None:
    if not path.exists():
        return None
    return TranslationRecord.model_validate_json(path.read_text(encoding="utf-8"))


def write_record(path: Path, record: TranslationRecord) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((record.model_dump_json(indent=2) + "\n").encode("utf-8"))
