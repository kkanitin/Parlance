"""The review loop for a generated Markdown translation (PAR-121).

`review_sheet` writes a CSV in the `parlance review import` format (one row per
segment, ``{{n}}`` tokens as the model saw them). The reviewer fills ``action`` (approve
or correct) and, for a correction, ``target_text``. `import_review` reads it with the
same reader (`translation_memory.review_file`) and validates each decision with the same
rules (`translation_memory.review.review_entry`), then updates the record: a segment is
approved or corrected, with the reviewer and date. A row whose ``machine_output`` no
longer matches the record (the segment was translated again after the sheet was made)
is rejected, so an old sheet cannot approve new wording.

`memory_rows` turns every approved or corrected body segment into a translation memory
row for the domain. The committed memory uses origin ``public`` (the README is the
project's own public text; the data rules allow only ``public`` or ``synthetic``), and
who reviewed what stays in the record.
"""

import csv
import io
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from pathlib import Path

from parlance.markdown_translation.record import TranslationRecord
from parlance.models import ReviewDecision
from parlance.sources.markdown import TOKEN, MarkdownTokenError, restore
from parlance.translation_memory.review import ReviewRejectedError, review_entry
from parlance.translation_memory.review_file import BOM, read_review_file

SHEET_COLUMNS = (
    "segment",
    "part",
    "status",
    "warnings",
    "source_text",
    "machine_output",
    "target_text",
    "action",
    "reviewer",
    "source_lang",
    "target_lang",
    "domain",
)
MEMORY_COLUMNS = (
    "source_lang",
    "target_lang",
    "source_locale",
    "target_locale",
    "domain",
    "source_text",
    "target_text",
    "origin",
)


def review_sheet(record: TranslationRecord, *, include_reviewed: bool = False) -> str:
    """The CSV a reviewer fills in (UTF-8 with BOM, so Excel shows Thai)."""
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, SHEET_COLUMNS, lineterminator="\n")
    writer.writeheader()
    for number, segment in enumerate(record.segments, start=1):
        if segment.reviewed and not include_reviewed:
            continue
        writer.writerow(
            {
                "segment": number,
                "part": segment.part,
                "status": segment.status,
                "warnings": "; ".join(segment.warnings),
                "source_text": segment.source,
                "machine_output": segment.machine_output,
                "target_text": "",
                "action": "",
                "reviewer": segment.reviewer or "",
                "source_lang": record.source_lang,
                "target_lang": record.target_lang,
                "domain": record.domain,
            }
        )
    return BOM + buffer.getvalue()


@dataclass(frozen=True)
class ImportedRow:
    line: int
    status: str  # "approved", "corrected", "skipped" or "rejected"
    reason: str | None = None


def import_review(
    record: TranslationRecord, sheet: Path, *, reviewer: str | None, today: date
) -> tuple[TranslationRecord, list[ImportedRow]]:
    """Apply a filled review sheet to ``record``; returns the new record and each row."""
    defaults = {
        "reviewer": reviewer,
        "source_lang": record.source_lang,
        "target_lang": record.target_lang,
        "domain": record.domain,
    }
    updated = record.model_copy(deep=True)
    rows: list[ImportedRow] = []
    for row in read_review_file(sheet, defaults):
        if row.skipped:
            rows.append(ImportedRow(row.line, "skipped", row.skipped))
        elif row.rejected or row.decision is None:
            rows.append(ImportedRow(row.line, "rejected", row.rejected))
        else:
            rows.append(_apply(updated, row.line, row.decision, today))
    return updated, rows


def _apply(
    record: TranslationRecord, line: int, decision: ReviewDecision, today: date
) -> ImportedRow:
    try:
        entry = review_entry(decision, datetime.combine(today, time(), tzinfo=UTC))
    except ReviewRejectedError as exc:
        return ImportedRow(line, "rejected", str(exc))
    if (entry.target_lang, entry.source_lang) != (record.target_lang, record.source_lang):
        return ImportedRow(line, "rejected", "the sheet is for another language pair")
    matches = [s for s in record.segments if " ".join(s.source.split()) == entry.source_text]
    if not matches:
        return ImportedRow(line, "rejected", "no segment with this source text in the record")
    if decision.machine_output is not None and all(
        " ".join(s.machine_output.split()) != " ".join(decision.machine_output.split())
        for s in matches
    ):
        return ImportedRow(
            line, "rejected", "machine_output differs from the record: make a new sheet"
        )
    tokens = ("",) * len(TOKEN.findall(matches[0].source))
    try:
        restore(entry.target_text, tokens)
    except MarkdownTokenError as exc:
        return ImportedRow(line, "rejected", f"{exc} (keep every {{{{n}}}} exactly once)")
    assert entry.review is not None
    for segment in matches:
        segment.translation = entry.target_text
        segment.status = entry.review.action
        segment.reviewer = entry.review.reviewer
        segment.reviewed_on = today
    return ImportedRow(line, entry.review.action)


def memory_rows(records: Sequence[TranslationRecord]) -> list[dict[str, str]]:
    """Translation memory rows for every reviewed body segment, one per direction stored."""
    rows: dict[tuple[str, str, str, str], dict[str, str]] = {}
    for record in records:
        for segment in record.body():
            if not segment.reviewed:
                continue
            key = (record.source_lang, record.target_lang, record.domain, segment.source)
            rows[key] = {
                "source_lang": record.source_lang,
                "target_lang": record.target_lang,
                "source_locale": "",
                "target_locale": "",
                "domain": record.domain,
                "source_text": segment.source,
                "target_text": segment.translation,
                "origin": "public",
            }
    return [rows[key] for key in sorted(rows)]


def write_memory(path: Path, rows: Sequence[dict[str, str]]) -> None:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(buffer, MEMORY_COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(buffer.getvalue().encode("utf-8"))
