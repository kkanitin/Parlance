"""Glossary CSV import.

Required columns: term_id, source_lang, target_lang, domain, source_term,
target_term, forbidden_variants (pipe-separated), notes.
Optional columns: source_locale, target_locale (empty = any locale).

Optional ``decision`` column (a reviewed candidates file from ``parlance glossary
extract``, PAR-69): when the column is present, only rows marked ``accept`` are loaded,
``reject`` rows are skipped, and any other value, empty included, fails with the line
number, so an unreviewed candidates file cannot be imported. Other extra columns
(score, examples...) are ignored. A file without the column loads every row.
"""

import csv
from pathlib import Path

from pydantic import ValidationError

from parlance.models import GlossaryTerm

REQUIRED_COLUMNS = (
    "term_id",
    "source_lang",
    "target_lang",
    "domain",
    "source_term",
    "target_term",
    "forbidden_variants",
    "notes",
)
REVERSE_SUFFIX = "~rev"
DECISION_COLUMN = "decision"
ACCEPT = "accept"
REJECT = "reject"


class GlossaryImportError(ValueError):
    """Raised for a malformed glossary file; message names the line."""


def _split_variants(value: str) -> list[str]:
    return [v.strip() for v in value.split("|") if v.strip()]


def read_glossary_csv(path: Path) -> list[GlossaryTerm]:
    """Parse and validate a glossary CSV. Fails on the first bad row.

    With a ``decision`` column, only accepted rows are returned (see the module docs).
    """
    with path.open(encoding="utf-8-sig", newline="") as handle:  # -sig tolerates Excel BOMs
        reader = csv.DictReader(handle)
        missing = set(REQUIRED_COLUMNS) - set(reader.fieldnames or [])
        if missing:
            raise GlossaryImportError(f"{path}: missing columns {sorted(missing)}")

        reviewed = DECISION_COLUMN in (reader.fieldnames or [])
        terms: list[GlossaryTerm] = []
        seen: set[str] = set()
        for line_no, row in enumerate(reader, start=2):
            if reviewed:
                decision = (row[DECISION_COLUMN] or "").strip().lower()
                if decision == REJECT:
                    continue
                if decision != ACCEPT:
                    shown = repr(decision) if decision else "empty"
                    raise GlossaryImportError(
                        f"{path}:{line_no}: decision is {shown}; mark every row "
                        f"{ACCEPT!r} or {REJECT!r} before importing"
                    )
            try:
                term = GlossaryTerm(
                    term_id=row["term_id"].strip(),
                    source_lang=row["source_lang"].strip().lower(),
                    target_lang=row["target_lang"].strip().lower(),
                    source_locale=(row.get("source_locale") or "").strip() or None,
                    target_locale=(row.get("target_locale") or "").strip() or None,
                    domain=row["domain"].strip(),
                    source_term=row["source_term"].strip(),
                    target_term=row["target_term"].strip(),
                    forbidden_variants=_split_variants(row["forbidden_variants"] or ""),
                    notes=(row["notes"] or "").strip(),
                )
            except ValidationError as exc:
                raise GlossaryImportError(f"{path}:{line_no}: {exc}") from exc
            if not term.term_id or not term.source_term or not term.target_term:
                raise GlossaryImportError(f"{path}:{line_no}: empty term_id or term")
            if term.term_id in seen:
                raise GlossaryImportError(f"{path}:{line_no}: duplicate term_id {term.term_id}")
            seen.add(term.term_id)
            terms.append(term)
    return terms


def reverse_terms(terms: list[GlossaryTerm]) -> list[GlossaryTerm]:
    """Build the opposite-direction entries (``--bidirectional``).

    Forbidden variants are target-language strings, so they cannot be carried
    over to the reverse direction and are dropped.
    """
    return [
        GlossaryTerm(
            term_id=f"{t.term_id}{REVERSE_SUFFIX}",
            source_lang=t.target_lang,
            target_lang=t.source_lang,
            source_locale=t.target_locale,
            target_locale=t.source_locale,
            domain=t.domain,
            source_term=t.target_term,
            target_term=t.source_term,
            forbidden_variants=[],
            notes=f"Reverse of {t.term_id}. {t.notes}".strip(),
        )
        for t in terms
    ]
