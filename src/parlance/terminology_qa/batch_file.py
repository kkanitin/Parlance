"""Read aligned pairs for batch terminology QA (CSV or JSONL, one pair per row).

Columns: ``id``; ``source`` (or ``source_text``); ``target`` (or ``target_text``,
or ``reference``, so an eval test set can be checked as is); and optionally
``direction`` (``en->th``, ``en-th`` or ``en-GB->th-TH``) or ``source_lang`` and
``target_lang``, ``source_locale``, ``target_locale`` and ``domain``. Missing
optional values fall back to the defaults the caller passes (the CLI options).
A missing ``id`` becomes ``line-<n>``.

The file is checked in full before any pair is: the first bad row stops the
read with its line number, so a report never covers only part of a file.
"""

import csv
import io
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from parlance.profiles import get_profile
from parlance.terminology_qa.check import TerminologyQaRequest

BOM = "﻿"  # Excel writes one at the start of a UTF-8 CSV
SOURCE_COLUMNS = ("source", "source_text")
TARGET_COLUMNS = ("target", "target_text", "reference")
OPTIONAL_COLUMNS = ("source_lang", "target_lang", "source_locale", "target_locale", "domain")
SUFFIXES = (".csv", ".jsonl", ".ndjson")


class PairFileError(ValueError):
    """The pairs file cannot be checked; the message names the file and line."""


def _first(row: dict[str, Any], columns: tuple[str, ...]) -> str | None:
    for column in columns:
        value = row.get(column)
        if value is not None and str(value).strip():
            return str(value)
    return None


def _apply_direction(
    where: str, direction: str, given: dict[str, str | None]
) -> dict[str, str | None]:
    """Fill source/target language (and locale) from ``en->th``, ``en-th`` or ``en-GB->th-TH``.

    A ``source_lang``/``target_lang`` on the same row must agree with it.
    """
    value = direction.strip()
    parts = value.split("->") if "->" in value else value.split("-")
    if len(parts) != 2 or not all(part.strip() for part in parts):
        raise PairFileError(
            f"{where}: direction {direction!r} is not like en->th, en-th or en-GB->th-TH"
        )
    filled = dict(given)
    for side, part in zip(("source", "target"), parts, strict=True):
        locale = part.strip()
        language = locale.split("-", maxsplit=1)[0].lower()
        stated = given[f"{side}_lang"]
        if stated is not None and stated.split("-", maxsplit=1)[0].lower() != language:
            raise PairFileError(
                f"{where}: direction {direction!r} contradicts {side}_lang {stated!r}"
            )
        filled[f"{side}_lang"] = stated or language
        if "-" in locale and given[f"{side}_locale"] is None:
            filled[f"{side}_locale"] = locale
    return filled


def _csv_rows(name: str, text: str) -> Iterator[tuple[int, dict[str, Any]]]:
    reader = csv.DictReader(io.StringIO(text, newline=""))
    columns = set(reader.fieldnames or [])
    if not columns & set(SOURCE_COLUMNS) or not columns & set(TARGET_COLUMNS):
        raise PairFileError(
            f"{name}: needs a source (or source_text) column and a target "
            "(or target_text, reference) column"
        )
    yield from enumerate(reader, start=2)


def _jsonl_rows(name: str, text: str) -> Iterator[tuple[int, dict[str, Any]]]:
    for line_no, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as exc:
            raise PairFileError(f"{name}:{line_no}: invalid JSON ({exc.msg})") from exc
        if not isinstance(row, dict):
            raise PairFileError(f"{name}:{line_no}: expected a JSON object")
        yield line_no, row


def read_pairs_file(
    path: Path,
    *,
    source_lang: str,
    target_lang: str,
    domain: str | None,
    source_locale: str | None = None,
    target_locale: str | None = None,
) -> list[TerminologyQaRequest]:
    """Every pair in the file, validated; raises `PairFileError` on the first bad row."""
    _check_suffix(str(path))
    return read_pairs_text(
        str(path),
        path.read_text(encoding="utf-8"),
        source_lang=source_lang,
        target_lang=target_lang,
        domain=domain,
        source_locale=source_locale,
        target_locale=target_locale,
    )


def _check_suffix(name: str) -> str:
    suffix = Path(name).suffix.lower()
    if suffix not in SUFFIXES:
        raise PairFileError(f"{name}: unsupported file type {suffix!r}; use .csv or .jsonl")
    return suffix


def read_pairs_text(
    name: str,
    text: str,
    *,
    source_lang: str,
    target_lang: str,
    domain: str | None,
    source_locale: str | None = None,
    target_locale: str | None = None,
) -> list[TerminologyQaRequest]:
    """`read_pairs_file` for text already read (an upload); ``name`` gives the type and messages."""
    suffix = _check_suffix(name)
    text = text.removeprefix(BOM)
    rows = _csv_rows(name, text) if suffix == ".csv" else _jsonl_rows(name, text)
    defaults: dict[str, str | None] = {
        "source_lang": source_lang,
        "target_lang": target_lang,
        "source_locale": source_locale,
        "target_locale": target_locale,
        "domain": domain,
    }

    pairs: list[TerminologyQaRequest] = []
    seen: set[str] = set()
    for line_no, row in rows:
        where = f"{name}:{line_no}"
        source = _first(row, SOURCE_COLUMNS)
        target = _first(row, TARGET_COLUMNS)
        if source is None:
            raise PairFileError(f"{where}: empty source")
        if target is None:
            raise PairFileError(f"{where}: empty target")
        given = {column: _first(row, (column,)) for column in defaults}
        direction = _first(row, ("direction",))
        if direction is not None:
            given = _apply_direction(where, direction, given)
        values = {column: given[column] or default for column, default in defaults.items()}
        pair_id = _first(row, ("id",)) or f"line-{line_no}"
        if pair_id in seen:
            raise PairFileError(f"{where}: duplicate id {pair_id!r}")
        seen.add(pair_id)
        try:
            get_profile(values["source_lang"] or "")
            get_profile(values["target_lang"] or "")
            pairs.append(
                TerminologyQaRequest.model_validate(
                    {"id": pair_id, "source_text": source, "target_text": target, **values}
                )
            )
        except (ValidationError, ValueError) as exc:
            raise PairFileError(f"{where}: {exc}") from exc
    if not pairs:
        raise PairFileError(f"{name}: no pairs")
    return pairs
