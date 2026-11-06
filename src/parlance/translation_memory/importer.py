"""Translation memory file import (CSV or JSONL).

Fields: source_lang, target_lang, domain, source_text, target_text, origin
("public" | "synthetic"). Optional: source_locale, target_locale (empty = the
language profile's default locale). One row = one direction; `reverse_entries`
builds the opposite direction, which `parlance memory import` stores by default.
"""

import csv
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from parlance.models import TranslationMemoryEntry
from parlance.profiles import get_profile

REQUIRED_FIELDS = ("source_lang", "target_lang", "domain", "source_text", "target_text", "origin")


class TranslationMemoryImportError(ValueError):
    """Raised for a malformed translation memory file; message names the line."""


def _clean(value: Any) -> str:
    return "" if value is None else " ".join(str(value).split())


def _csv_rows(path: Path) -> Iterator[tuple[int, dict[str, Any]]]:
    with path.open(encoding="utf-8-sig", newline="") as handle:  # -sig tolerates Excel BOMs
        reader = csv.DictReader(handle)
        missing = set(REQUIRED_FIELDS) - set(reader.fieldnames or [])
        if missing:
            raise TranslationMemoryImportError(f"{path}: missing columns {sorted(missing)}")
        yield from enumerate(reader, start=2)


def _jsonl_rows(path: Path) -> Iterator[tuple[int, dict[str, Any]]]:
    for line_no, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise TranslationMemoryImportError(f"{path}:{line_no}: invalid JSON ({exc})") from exc
        if not isinstance(row, dict):
            raise TranslationMemoryImportError(f"{path}:{line_no}: expected a JSON object")
        yield line_no, row


def _entry(row: dict[str, Any]) -> TranslationMemoryEntry:
    missing = [f for f in REQUIRED_FIELDS if not _clean(row.get(f))]
    if missing:
        raise ValueError(f"empty or missing {missing}")
    source = get_profile(_clean(row["source_lang"]).lower())
    target = get_profile(_clean(row["target_lang"]).lower())
    return TranslationMemoryEntry.model_validate(
        {
            "source_lang": source.code,
            "target_lang": target.code,
            "source_locale": _clean(row.get("source_locale")) or source.default_locale,
            "target_locale": _clean(row.get("target_locale")) or target.default_locale,
            "domain": _clean(row["domain"]),
            "source_text": _clean(row["source_text"]),
            "target_text": _clean(row["target_text"]),
            "origin": _clean(row["origin"]),
        }
    )


def read_memory_file(path: Path) -> list[TranslationMemoryEntry]:
    """Parse and validate a ``.csv`` or ``.jsonl`` file. Fails on the first bad row.

    Whitespace inside texts is collapsed; exact duplicate rows are kept once.
    """
    suffix = path.suffix.lower()
    if suffix == ".csv":
        rows = _csv_rows(path)
    elif suffix in {".jsonl", ".ndjson"}:
        rows = _jsonl_rows(path)
    else:
        raise TranslationMemoryImportError(f"{path}: expected a .csv or .jsonl file")

    entries: dict[str, TranslationMemoryEntry] = {}
    for line_no, row in rows:
        try:
            entry = _entry(row)
        except ValueError as exc:  # includes pydantic ValidationError, unknown language
            raise TranslationMemoryImportError(f"{path}:{line_no}: {exc}") from exc
        entries.setdefault(entry.model_dump_json(), entry)
    return list(entries.values())


def reverse_entries(entries: list[TranslationMemoryEntry]) -> list[TranslationMemoryEntry]:
    """The opposite direction of each entry (an approved pair is valid both ways)."""
    return [
        entry.model_copy(
            update={
                "source_lang": entry.target_lang,
                "target_lang": entry.source_lang,
                "source_locale": entry.target_locale,
                "target_locale": entry.source_locale,
                "source_text": entry.target_text,
                "target_text": entry.source_text,
            }
        )
        for entry in entries
    ]
