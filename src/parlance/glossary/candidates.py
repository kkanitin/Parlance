"""The reviewable candidates file of ``parlance glossary extract`` (PAR-69).

Input is a translation memory file (`translation_memory.importer`): the customer's
approved pairs. Output is a CSV in the glossary format plus a ``decision`` column the
reviewer fills in (``accept`` / ``reject``) and evidence columns the importer ignores,
so a reviewed file loads with ``parlance glossary import`` unchanged and an undecided
one is refused (`importer.read_glossary_csv`).

Only files are read and written: no database, no model call. Customer text goes to
the output file and nowhere else; callers print counts only.
"""

import csv
import re
from dataclasses import dataclass
from pathlib import Path

from parlance.glossary.extraction import Candidate
from parlance.glossary.importer import DECISION_COLUMN, REVERSE_SUFFIX, reverse_terms
from parlance.models import GlossaryTerm, TranslationMemoryEntry
from parlance.profiles import LanguageProfile

GLOSSARY_COLUMNS = (
    "term_id",
    "source_lang",
    "target_lang",
    "source_locale",
    "target_locale",
    "domain",
    "source_term",
    "target_term",
    "forbidden_variants",
    "notes",
)
EVIDENCE_COLUMNS = (
    "score",
    "source_count",
    "pair_count",
    "alternatives",
    "example_source",
    "example_target",
    # The glossary's current target when this row would change it (a conflict); the
    # row then reuses that entry's term_id, so accepting it replaces the old target.
    "existing_target",
)
CANDIDATE_COLUMNS = (*GLOSSARY_COLUMNS, DECISION_COLUMN, *EVIDENCE_COLUMNS)


@dataclass(frozen=True)
class SelectedPairs:
    """The pairs of one direction and domain, and how many rows were not used."""

    pairs: list[tuple[str, str]]
    flipped: int  # rows in the opposite direction, used reversed
    left_out: int  # rows of another language pair or domain


def select_pairs(
    entries: list[TranslationMemoryEntry], source_lang: str, target_lang: str, domain: str
) -> SelectedPairs:
    """Pairs for ``source_lang -> target_lang`` in ``domain``, duplicates kept once.

    An approved pair is valid both ways, so rows in the opposite direction are flipped.
    """
    pairs: dict[tuple[str, str], None] = {}
    flipped = left_out = 0
    for entry in entries:
        direction = (entry.source_lang, entry.target_lang)
        if entry.domain != domain:
            left_out += 1
        elif direction == (source_lang, target_lang):
            pairs.setdefault((entry.source_text, entry.target_text))
        elif direction == (target_lang, source_lang):
            pairs.setdefault((entry.target_text, entry.source_text))
            flipped += 1
        else:
            left_out += 1
    return SelectedPairs(list(pairs), flipped, left_out)


@dataclass(frozen=True)
class CandidateRow:
    candidate: Candidate
    term_id: str
    existing_target: str | None = None  # set on a conflict with the glossary


@dataclass(frozen=True)
class Selection:
    rows: list[CandidateRow]
    skipped: int  # already in the glossary with the same target
    conflicts: int  # in the glossary with a different target


def _same(profile: LanguageProfile, written: str, candidate: str) -> bool:
    """Whether a glossary term (as written) and a normalized candidate are one term."""
    normalized = profile.normalize(written)
    return normalized == candidate or bool(profile.term_pattern(normalized).fullmatch(candidate))


def _next_number(glossary: list[GlossaryTerm], prefix: str) -> int:
    pattern = re.compile(rf"{re.escape(prefix)}-(\d+)")
    numbers = [int(m.group(1)) for t in glossary if (m := pattern.fullmatch(t.term_id))]
    return max(numbers, default=0) + 1


def select_candidates(
    candidates: list[Candidate],
    glossary: list[GlossaryTerm],
    *,
    source: LanguageProfile,
    target: LanguageProfile,
    domain: str,
    id_prefix: str,
    limit: int | None,
) -> Selection:
    """Compare ranked candidates with an existing glossary and give each a term_id.

    A candidate already in the glossary (either direction) with the same target is
    skipped. One whose source term the glossary has, in this direction, with another
    target is a conflict: it keeps that entry's term_id and shows its target. Every
    other candidate gets ``<prefix>-NNN``, after the highest such number in the
    glossary. ``limit`` caps the rows returned.
    """
    in_domain = [t for t in glossary if t.domain == domain]
    both_ways = [
        t
        for t in [*in_domain, *reverse_terms(in_domain)]
        if (t.source_lang, t.target_lang) == (source.code, target.code)
    ]
    number = _next_number(glossary, id_prefix)
    rows: list[CandidateRow] = []
    skipped = conflicts = 0
    for candidate in candidates:
        if limit is not None and len(rows) >= limit:
            break
        known = [t for t in both_ways if _same(source, t.source_term, candidate.source_term)]
        if any(_same(target, t.target_term, candidate.target_term) for t in known):
            skipped += 1
            continue
        same_direction = [t for t in known if not t.term_id.endswith(REVERSE_SUFFIX)]
        if same_direction:
            conflicts += 1
            existing = same_direction[0]
            rows.append(CandidateRow(candidate, existing.term_id, existing.target_term))
            continue
        rows.append(CandidateRow(candidate, f"{id_prefix}-{number:03d}"))
        number += 1
    return Selection(rows, skipped, conflicts)


def write_candidates_csv(
    path: Path, rows: list[CandidateRow], *, source_lang: str, target_lang: str, domain: str
) -> None:
    """Write the candidates file: UTF-8 with a BOM so Excel shows Thai correctly."""
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(CANDIDATE_COLUMNS), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            candidate = row.candidate
            example = candidate.examples[0] if candidate.examples else None
            writer.writerow(
                {
                    "term_id": row.term_id,
                    "source_lang": source_lang,
                    "target_lang": target_lang,
                    "source_locale": "",
                    "target_locale": "",
                    "domain": domain,
                    "source_term": candidate.source_term,
                    "target_term": candidate.target_term,
                    "forbidden_variants": "",
                    "notes": "",
                    DECISION_COLUMN: "",
                    "score": f"{candidate.score:.4f}",
                    "source_count": candidate.source_count,
                    "pair_count": candidate.pair_count,
                    "alternatives": " | ".join(
                        f"{a.target_term} ({a.pair_count})" for a in candidate.alternatives
                    ),
                    "example_source": example.source_text if example else "",
                    "example_target": example.target_text if example else "",
                    "existing_target": row.existing_target or "",
                }
            )
