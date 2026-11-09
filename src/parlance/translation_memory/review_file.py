"""Read a reviewed sheet (CSV or JSONL) into review decisions, one row per segment.

Columns: ``source_text`` (required), ``machine_output``, ``target_text`` (the
approved or corrected translation), ``action`` (approve | correct | skip | blank),
``reviewer``, ``source_lang``, ``target_lang``, ``source_locale``,
``target_locale``, ``domain``, ``request_id``. Missing values fall back to the
defaults the caller passes (the CLI options).

A row nobody decided on is skipped, never approved: blank ``action`` with a blank
``target_text``, or ``action=skip``. With a blank ``action``, a target equal to
the machine output means approve and a different one means correct.
"""

import csv
import io
import json
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from parlance.models import ReviewDecision

TEXT_COLUMNS = ("target_text", "machine_output")
BOM = "\ufeff"  # Excel writes one at the start of a UTF-8 CSV
ACTIONS = ("approve", "correct", "skip")


class ReviewFileError(ValueError):
    """The file as a whole cannot be read (wrong type, missing columns)."""


@dataclass(frozen=True)
class ReviewRow:
    """One data row: a decision to write, or why it was skipped or rejected."""

    line: int
    decision: ReviewDecision | None = None
    skipped: str | None = None  # reason the row was left out on purpose
    rejected: str | None = None  # reason the row is invalid


def _clean(value: Any) -> str:
    return "" if value is None else " ".join(str(value).split())


def _csv_rows(name: str, text: str) -> Iterator[tuple[int, dict[str, Any] | str]]:
    reader = csv.DictReader(io.StringIO(text, newline=""))
    columns = set(reader.fieldnames or [])
    if "source_text" not in columns or not columns & set(TEXT_COLUMNS):
        raise ReviewFileError(
            f"{name}: needs a source_text column and target_text or machine_output"
        )
    yield from enumerate(reader, start=2)


def _jsonl_rows(text: str) -> Iterator[tuple[int, dict[str, Any] | str]]:
    for line_no, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            yield line_no, f"invalid JSON ({exc.msg})"
            continue
        yield line_no, row if isinstance(row, dict) else "expected a JSON object"


def read_sheet_rows(name: str, text: str) -> list[tuple[int, dict[str, Any] | str]]:
    """Raw rows of a sheet's text with their line numbers; a string is a row's error.

    ``name`` picks the format by its suffix (.csv, .jsonl, .ndjson) and names the
    sheet in errors. The UI reads uploaded sheets with this; ``read_review_file``
    turns the rows into decisions.
    """
    suffix = Path(name).suffix.lower()
    if suffix == ".csv":
        return list(_csv_rows(name, text.removeprefix(BOM)))
    if suffix in {".jsonl", ".ndjson"}:
        return list(_jsonl_rows(text.removeprefix(BOM)))
    raise ReviewFileError(f"{name}: expected a .csv or .jsonl file")


def _decision(row: Mapping[str, Any], defaults: Mapping[str, str | None]) -> ReviewRow | str:
    """A decision, a skip reason (``ReviewRow`` with ``skipped``), or a rejection message."""
    action = _clean(row.get("action")).lower()
    target = _clean(row.get("target_text"))
    machine = _clean(row.get("machine_output"))
    if action not in ("", *ACTIONS):
        return f"unknown action {action!r}; use approve, correct, skip or leave it blank"
    if action == "skip" or (not action and not target):
        return ReviewRow(line=0, skipped="no decision" if not action else "action is skip")
    if not action:
        if not machine:
            return "action is blank and there is no machine_output to compare with; set action"
        action = "approve" if target == machine else "correct"
    values: dict[str, Any] = {
        key: _clean(row.get(key)) or default for key, default in defaults.items()
    }
    values |= {
        "action": action,
        "source_text": _clean(row.get("source_text")),
        "target_text": target or None,
        "machine_output": machine or None,
    }
    try:
        decision = ReviewDecision.model_validate(values)
    except ValidationError as exc:
        fields = ", ".join(str(error["loc"][0]) for error in exc.errors())
        return f"missing or invalid {fields}"
    return ReviewRow(line=0, decision=decision)


def read_review_file(path: Path, defaults: Mapping[str, str | None]) -> list[ReviewRow]:
    """Every data row with its line number; invalid rows are reported, not raised.

    ``defaults`` maps decision fields (``reviewer``, ``source_lang``, ``domain``, …)
    to the value used when a row leaves them blank.
    """
    if path.suffix.lower() not in {".csv", ".jsonl", ".ndjson"}:
        raise ReviewFileError(f"{path}: expected a .csv or .jsonl file")
    # -sig tolerates Excel BOMs; newline="" keeps line breaks inside quoted CSV fields.
    with path.open(encoding="utf-8-sig", newline="") as handle:
        rows = read_sheet_rows(str(path), handle.read())
    result: list[ReviewRow] = []
    for line, row in rows:
        parsed = row if isinstance(row, str) else _decision(row, defaults)
        if isinstance(parsed, str):
            result.append(ReviewRow(line=line, rejected=parsed))
        else:
            result.append(ReviewRow(line, parsed.decision, parsed.skipped, parsed.rejected))
    return result
