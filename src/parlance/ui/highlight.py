"""Glossary term highlights for the terminology QA page (PAR-101).

Each text is shown in its display form (`display_text`: whitespace collapsed,
zero-width characters dropped), and marks are placed on that form's normalized
(casefolded) copy, whose offsets line up with it. If normalizing changes the
length (a decomposed Thai sara am, say), offsets would not line up, so that text
is shown without marks and the term table carries the result.

In the source, each term's first occurrence is marked where the matcher found it:
a `TermFinding` gives the segment and the offsets into that segment's normalized
text, and the segments are rebuilt exactly as the checker builds them. So a fuzzy
or partial-word match (e.g. "license" inside "licensed") is marked where the
matcher saw it, which is what a reviewer needs to spot a false match. Later
occurrences are found with the profile's `term_pattern`.

Target marks follow the post-check (`check_terms_detailed`): the approved term
of each hit is "found"; a banned variant is "wrong" unless it lies inside an
approved term, and an occurrence inside a longer glossary term that contains it
(`PairReport.containing_targets`: 保険者 inside 被保険者) is not marked, as the
post-check does not count it. A missing term has nothing to mark in the target, so it is
listed instead (`MarkedPair.missing`); a wrong one is listed with the term to
use (`MarkedPair.wrong`). Each finding is in exactly one of found, missing and
wrong (`finding_mark`), the same three statuses as the CSV report.

A finding is a *loose* match when the matcher's span is not a whole-term match
of the term's own pattern: a fuzzy match, or a partial word with a perfect score
("license" inside "licensed"). The page flags those, since PAR-41 found such
matches are usually wrong.
"""

from dataclasses import dataclass
from typing import Literal

from parlance.glossary.term_checker import matchable
from parlance.profiles import LanguageProfile
from parlance.profiles.common import display_text, fold_digits
from parlance.sources import segmentation
from parlance.sources.plain_text import PlainTextSource
from parlance.terminology_qa.check import PairReport, TermFinding

Mark = Literal["found", "missing", "wrong"]
STATUS_LABELS: dict[Mark, str] = {"found": "found", "missing": "missing", "wrong": "wrong term"}


def finding_mark(finding: TermFinding) -> Mark:
    """``wrong`` when a banned variant is in the target (even beside the approved term)."""
    if finding.forbidden_variant is not None:
        return "wrong"
    return "found" if finding.status == "hit" else "missing"


@dataclass(frozen=True)
class Piece:
    """A run of text, marked when it is a glossary term."""

    text: str
    mark: Mark | None = None
    title: str = ""  # tooltip: what the mark means for this term


@dataclass(frozen=True)
class MarkedText:
    pieces: list[Piece]
    marked: bool  # False: offsets could not line up, so the text is shown unmarked


@dataclass(frozen=True)
class MarkedPair:
    source: MarkedText
    target: MarkedText
    missing: list[TermFinding]  # approved term absent, no banned variant: in source order
    wrong: list[TermFinding]  # a banned variant used (approved term may be there too)
    loose: frozenset[str]  # term_ids matched fuzzily or inside a longer word


@dataclass(frozen=True)
class _Span:
    start: int
    end: int
    mark: Mark
    title: str
    primary: bool = False  # where the matcher found the term: wins any overlap

    def overlaps(self, other: "_Span") -> bool:
        return self.start < other.end and other.start < self.end


class _Text:
    """One side of a pair: what is shown, and the normalized copy searched (None: unaligned)."""

    def __init__(self, text: str, profile: LanguageProfile) -> None:
        self.display = display_text(text)
        folded = profile.normalize(self.display)
        self.folded = folded if len(folded) == len(self.display) else None
        self.profile = profile

    def find(self, term: str, mark: Mark, title: str) -> list[_Span]:
        if self.folded is None:
            return []
        pattern = self.profile.term_pattern(matchable(term, self.profile))
        return [
            _Span(match.start(), match.end(), mark, title)
            for match in pattern.finditer(fold_digits(self.folded))
            if match.end() > match.start()
        ]

    def marked(self, spans: list[_Span]) -> MarkedText:
        # The matcher's own spans first, then the longest: the matcher prefers longer terms.
        kept: list[_Span] = []
        for span in sorted(spans, key=lambda s: (not s.primary, s.start - s.end, s.start)):
            if not any(span.overlaps(other) for other in kept):
                kept.append(span)
        pieces: list[Piece] = []
        at = 0
        for span in sorted(kept, key=lambda s: s.start):
            if span.start > at:
                pieces.append(Piece(self.display[at : span.start]))
            pieces.append(Piece(self.display[span.start : span.end], span.mark, span.title))
            at = span.end
        if at < len(self.display):
            pieces.append(Piece(self.display[at:]))
        return MarkedText(pieces=pieces, marked=self.folded is not None)


def _segments(text: str, profile: LanguageProfile) -> list[str]:
    """The source's segments, normalized, exactly as the checker splits and matches them."""
    return [
        profile.normalize(s.text)
        for s in segmentation.segment(PlainTextSource(text).load(), profile)
    ]


def _offsets(folded: str | None, segments: list[str]) -> list[int | None]:
    """Where each normalized segment starts in the normalized display text (None: not found)."""
    offsets: list[int | None] = []
    at = 0
    for segment in segments:
        found = -1 if folded is None else folded.find(segment, at)
        offsets.append(None if found < 0 else found)
        at = at if found < 0 else found + len(segment)
    return offsets


def _is_loose(finding: TermFinding, segments: list[str], profile: LanguageProfile) -> bool:
    """True unless the term's own pattern matches the segment at exactly the finding's span.

    The pattern runs over the whole segment, not the slice: its word-boundary lookarounds
    would pass at a slice's edges, so "license" cut out of "licensed" would look exact.
    """
    if finding.segment >= len(segments):
        return True
    pattern = profile.term_pattern(profile.normalize(finding.source_term))
    spans = {(m.start(), m.end()) for m in pattern.finditer(segments[finding.segment])}
    return (finding.start, finding.end) not in spans


def _source_title(finding: TermFinding, mark: Mark, loose: bool) -> str:
    if mark == "found":
        title = f"found: {finding.target_term}"
    elif mark == "wrong":
        title = f"wrong term used: {finding.forbidden_variant}; approved: {finding.target_term}"
    else:
        title = f"missing in target: {finding.target_term}"
    if loose:
        title += f" (loose match, {finding.fuzzy_score:.0f}%: check the source has this term)"
    return title


def _inside_longer(span: _Span, containers: list[_Span]) -> bool:
    return any(
        c.start <= span.start and span.end <= c.end and c.end - c.start > span.end - span.start
        for c in containers
    )


def mark_pair(
    report: PairReport,
    source_text: str,
    target_text: str,
    source_profile: LanguageProfile,
    target_profile: LanguageProfile,
) -> MarkedPair:
    """Source and target with each of the report's glossary terms marked."""
    source = _Text(source_text, source_profile)
    target = _Text(target_text, target_profile)
    source_spans: list[_Span] = []
    approved: list[_Span] = []
    wrong: list[_Span] = []
    segments = _segments(source_text, source_profile)
    offsets = _offsets(source.folded, segments)
    loose = frozenset(f.term_id for f in report.terms if _is_loose(f, segments, source_profile))
    for finding in report.terms:
        mark = finding_mark(finding)
        title = _source_title(finding, mark, finding.term_id in loose)
        offset = offsets[finding.segment] if finding.segment < len(offsets) else None
        if offset is not None:
            start, end = offset + finding.start, offset + finding.end
            source_spans.append(_Span(start, end, mark, title, primary=True))
        source_spans += source.find(finding.source_term, mark, title)
        if finding.status == "hit":
            title = f"approved term for {finding.source_term}"
            approved += target.find(finding.target_term, "found", title)
        if finding.forbidden_variant is not None:
            title = f"wrong term for {finding.source_term}; approved: {finding.target_term}"
            wrong += target.find(finding.forbidden_variant, "wrong", title)
    # As the post-check: an occurrence inside a longer glossary term that contains it
    # does not count, nor does a banned variant inside an approved term.
    containers = [
        span for term in report.containing_targets for span in target.find(term, "found", "")
    ]
    approved = [span for span in approved if not _inside_longer(span, containers)]
    wrong = [span for span in wrong if not _inside_longer(span, containers)]
    wrong = [span for span in wrong if not any(span.overlaps(a) for a in approved)]
    return MarkedPair(
        source=source.marked(source_spans),
        target=target.marked(approved + wrong),
        missing=[f for f in report.terms if finding_mark(f) == "missing"],
        wrong=[f for f in report.terms if finding_mark(f) == "wrong"],
        loose=loose,
    )
