"""Build a public test set and translation memory from aligned source documents.

Every aligned pair from a ``test`` document becomes two items (one per
direction); every pair from a ``memory`` document becomes one translation
memory row (``memory import`` stores the reverse too). Splitting by document
keeps test documents out of memory; on top of that, memory rows whose
normalized text occurs in any test source or reference are dropped here, the
same condition the eval leakage guard (``LEAKAGE_RULE``) enforces at run time.
"""

import csv
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from parlance.corpus.alignment import (
    FORMATS,
    AlignedSegment,
    align_versions,
    number_overlap,
    parse_document,
    segment_problems,
)
from parlance.corpus.extraction import pdf_lines
from parlance.corpus.interleaved import (
    INTERLEAVED_FORMATS,
    align_interleaved,
    interleaved_problems,
    read_interleaved,
)
from parlance.corpus.manifest import CorpusManifest, SourceDocument, SourceFile
from parlance.corpus.sentence_pairs import (
    SENTENCE_PAIR_FORMATS,
    align_by_id,
    has_document_context,
)
from parlance.eval.dataset import EvalItem, load_dataset
from parlance.glossary.importer import reverse_terms
from parlance.glossary.matcher import GlossaryMatcher
from parlance.models import GlossaryTerm
from parlance.pipeline.term_checker import check_terms_detailed
from parlance.profiles import get_profile
from parlance.translation_memory.importer import REQUIRED_FIELDS as MEMORY_FIELDS

LineReader = Callable[[Path, SourceFile], list[str]]  # file -> text lines (PDF by default)
CONTEXT_CHARS = 400  # tail of the previous segment given as context_before
LOW_NUMBER_OVERLAP = 0.5  # reported for review, not dropped


@dataclass
class DocumentReport:
    doc_id: str
    split: str
    aligned: int = 0
    kept: int = 0
    dropped: dict[str, list[str]] = field(default_factory=dict)  # unit -> problems
    warnings: list[str] = field(default_factory=list)
    low_number_overlap: list[str] = field(default_factory=list)


@dataclass
class BuildResult:
    items: list[EvalItem]
    memory_rows: list[dict[str, str]]
    documents: list[DocumentReport]
    memory_dropped_for_leakage: int

    def summary(self) -> dict[str, Any]:
        per_direction: dict[str, int] = {}
        for item in self.items:
            per_direction[item.pair_label] = per_direction.get(item.pair_label, 0) + 1
        return {
            "items": len(self.items),
            "items_per_direction": per_direction,
            "items_with_expected_terms": sum(1 for i in self.items if i.expected_terms),
            "memory_rows": len(self.memory_rows),
            "memory_dropped_for_leakage": self.memory_dropped_for_leakage,
            "documents": [vars(d) for d in self.documents],
        }


def read_pdf(path: Path, source_file: SourceFile) -> list[str]:
    return pdf_lines(path, source_file.pages, source_file.min_font_size, source_file.text_colors)


def is_excluded(unit: str, exclude_units: dict[str, str]) -> str | None:
    """Reason if ``unit`` (or the clause it belongs to, e.g. s07 for s07-i02) is excluded."""
    for key, reason in exclude_units.items():
        if unit == key or unit.startswith(f"{key}-"):
            return reason
    return None


def align_document(
    document: SourceDocument, raw_dir: Path, read_lines: LineReader = read_pdf
) -> tuple[list[AlignedSegment], DocumentReport]:
    """Extract both versions, align them and drop pairs that fail the checks."""
    if document.format in INTERLEAVED_FORMATS:
        return _align_interleaved_document(document, raw_dir)
    if document.format in SENTENCE_PAIR_FORMATS:
        return _align_sentence_pairs(document, raw_dir)
    report = DocumentReport(doc_id=document.doc_id, split=document.split)
    parsed = {}
    for source_file in document.files:
        fmt = FORMATS[document.format].get(source_file.lang)
        if fmt is None:
            raise ValueError(f"no {document.format} format for language {source_file.lang!r}")
        lines = read_lines(raw_dir / source_file.raw_path, source_file)
        parsed[source_file.lang] = parse_document(lines, fmt)
    alignment = align_versions(parsed)
    report.aligned = len(alignment.segments)
    report.warnings = alignment.warnings
    kept: list[AlignedSegment] = []
    for segment in alignment.segments:
        reason = is_excluded(segment.unit, document.exclude_units)
        problems = [f"excluded: {reason}"] if reason else segment_problems(segment)
        if problems:
            report.dropped[segment.unit] = problems
            continue
        if number_overlap(segment) < LOW_NUMBER_OVERLAP:
            report.low_number_overlap.append(segment.unit)
        kept.append(segment)
    report.kept = len(kept)
    return kept, report


def _align_interleaved_document(
    document: SourceDocument, raw_dir: Path
) -> tuple[list[AlignedSegment], DocumentReport]:
    """A pre-aligned file: read its pairs, drop headings and pairs that fail the checks."""
    report = DocumentReport(doc_id=document.doc_id, split=document.split)
    [source_file] = document.files
    pairs = read_interleaved(raw_dir / source_file.raw_path)
    alignment = align_interleaved(pairs, source_file, INTERLEAVED_FORMATS[document.format])
    report.aligned = len(alignment.segments)
    report.warnings = [
        f"{len(alignment.headings)} heading lines dropped",
        *(
            [f"{len(alignment.outside_articles)} pairs outside articles {source_file.articles}"]
            if source_file.articles
            else []
        ),
    ]
    kept: list[AlignedSegment] = []
    for segment in alignment.segments:
        reason = is_excluded(segment.unit, document.exclude_units)
        problems = [f"excluded: {reason}"] if reason else interleaved_problems(segment)
        if problems:
            report.dropped[segment.unit] = problems
            continue
        if number_overlap(segment) < LOW_NUMBER_OVERLAP:
            report.low_number_overlap.append(segment.unit)
        kept.append(segment)
    report.kept = len(kept)
    return kept, report


def _align_sentence_pairs(
    document: SourceDocument, raw_dir: Path
) -> tuple[list[AlignedSegment], DocumentReport]:
    """One file per language, paired by sentence id: join them, drop pairs failing the checks."""
    report = DocumentReport(doc_id=document.doc_id, split=document.split)
    read = SENTENCE_PAIR_FORMATS[document.format]
    alignment = align_by_id({f.lang: read(raw_dir / f.raw_path) for f in document.files})
    report.aligned = len(alignment.segments)
    report.warnings = [
        f"{len(ids)} sentence ids only in the {lang} file: {', '.join(ids[:20])}"
        for lang, ids in sorted(alignment.unpaired.items())
    ]
    kept: list[AlignedSegment] = []
    for segment in alignment.segments:
        reason = is_excluded(segment.unit, document.exclude_units)
        # Publisher-paired, like an interleaved file: the same checks apply.
        problems = [f"excluded: {reason}"] if reason else interleaved_problems(segment)
        if problems:
            report.dropped[segment.unit] = problems
            continue
        if number_overlap(segment) < LOW_NUMBER_OVERLAP:
            report.low_number_overlap.append(segment.unit)
        kept.append(segment)
    report.kept = len(kept)
    return kept, report


TermRule = Literal["source-and-reference", "source"]
TERM_RULES: tuple[TermRule, ...] = ("source-and-reference", "source")


class TermLabeller:
    """Labels expected_terms from a glossary. Exact matching only (no fuzzy pass).

    ``source-and-reference`` (the build's rule up to v0.2): the source term is in the
    source *and* the target term is in the reference, so term accuracy never scores a
    term the human translator did not use. The reference is checked by the eval's own
    post-check (`check_terms_detailed`), so a target term inside a longer glossary term
    (保険者 in 被保険者) does not count. It makes accuracy partly true by construction:
    an item is labelled only where the reference already agrees with the glossary.

    ``source`` (PAR-200, v0.3): the source term is in the source, whatever the reference
    says. Adherence then measures whether a translation uses the glossary term where
    the source has the concept, independently of the reference's wording.
    """

    def __init__(
        self, terms: list[GlossaryTerm], domain: str, rule: TermRule = "source-and-reference"
    ) -> None:
        self._terms = terms + reverse_terms(terms)
        self._domain = domain
        self._rule = rule
        self._matchers: dict[tuple[str, str], GlossaryMatcher] = {}
        self._directions: dict[tuple[str, str], list[GlossaryTerm]] = {}

    def label(self, source_lang: str, target_lang: str, source: str, reference: str) -> list[str]:
        key = (source_lang, target_lang)
        if key not in self._matchers:
            direction = [
                t
                for t in self._terms
                if (t.source_lang, t.target_lang, t.domain)
                == (source_lang, target_lang, self._domain)
            ]
            self._matchers[key] = GlossaryMatcher(
                direction, get_profile(source_lang), fuzzy_threshold=None
            )
            self._directions[key] = direction
        found = self._matchers[key].find_terms(source)
        if self._rule == "source":
            return [t.term_id for t in found]
        hits = set(
            check_terms_detailed(
                found, reference, get_profile(target_lang), glossary=self._directions[key]
            ).report.hit
        )
        return [t.term_id for t in found if t.term_id in hits]


def build_corpus(
    manifest: CorpusManifest,
    raw_dir: Path,
    glossary: list[GlossaryTerm],
    read_lines: LineReader = read_pdf,
) -> BuildResult:
    first, second = manifest.languages
    labeller = TermLabeller(glossary, manifest.domain)
    items: list[EvalItem] = []
    memory_pairs: list[AlignedSegment] = []
    reports: list[DocumentReport] = []

    for document in manifest.documents:
        segments, report = align_document(document, raw_dir, read_lines)
        reports.append(report)
        if document.split == "memory":
            memory_pairs.extend(segments)
            continue
        # Independent sentences (FLEURS) have no document context to give.
        with_context = has_document_context(document.format)
        for source_lang, target_lang in ((first, second), (second, first)):
            previous = ""
            for segment in segments:
                source, reference = segment.texts[source_lang], segment.texts[target_lang]
                items.append(
                    EvalItem(
                        id=f"{document.doc_id}-{segment.unit}-{source_lang}-{target_lang}",
                        source_lang=source_lang,
                        target_lang=target_lang,
                        domain=manifest.domain,
                        doc_id=document.doc_id,
                        context_before=previous[-CONTEXT_CHARS:].lstrip() if with_context else "",
                        source=source,
                        reference=reference,
                        register_id=get_profile(target_lang).default_register,
                        expected_terms=labeller.label(source_lang, target_lang, source, reference),
                        origin="public",
                        review_status="pending",
                    )
                )
                previous = source

    memory_rows, leaked = _memory_rows(memory_pairs, items, manifest)
    return BuildResult(items, memory_rows, reports, leaked)


def _memory_rows(
    pairs: list[AlignedSegment], items: list[EvalItem], manifest: CorpusManifest
) -> tuple[list[dict[str, str]], int]:
    first, second = manifest.languages
    profiles = {lang: get_profile(lang) for lang in manifest.languages}
    # All test text per language, normalized: sources and references alike.
    test_text: dict[str, list[str]] = {lang: [] for lang in manifest.languages}
    for item in items:
        test_text[item.source_lang].append(profiles[item.source_lang].normalize(item.source))
        test_text[item.target_lang].append(profiles[item.target_lang].normalize(item.reference))

    rows: list[dict[str, str]] = []
    leaked = 0
    seen: set[tuple[str, str]] = set()
    for pair in pairs:
        if any(
            _occurs_in(profiles[lang].normalize(pair.texts[lang]), test_text[lang])
            for lang in manifest.languages
        ):
            leaked += 1
            continue
        key = (pair.texts[first], pair.texts[second])
        if key in seen:
            continue
        seen.add(key)
        rows.append(
            {
                "source_lang": first,
                "target_lang": second,
                "domain": manifest.domain,
                "source_text": pair.texts[first],
                "target_text": pair.texts[second],
                "origin": "public",
            }
        )
    return rows, leaked


def _occurs_in(needle: str, haystacks: list[str]) -> bool:
    return any(needle in hay for hay in haystacks)


def write_test_set(items: list[EvalItem], path: Path) -> None:
    """One JSON object per line, LF endings on every OS (the sha256 is recorded in runs)."""
    lines = [
        json.dumps(item.model_dump(mode="json", exclude_none=True), ensure_ascii=False)
        for item in items
    ]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")


def reviewed_item_ids(path: Path) -> list[str]:
    """Ids of items in an existing test set whose review decision a rebuild would discard."""
    if not path.exists():
        return []
    return [i.id for i in load_dataset(path) if i.review_status not in (None, "pending")]


def write_memory_csv(rows: list[dict[str, str]], path: Path) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(MEMORY_FIELDS), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
