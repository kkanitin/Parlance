"""Check one source/target pair against the approved glossary (PAR-38).

The same stages as the translation pipeline, minus the model call: the source
is segmented and looked up exactly as `TranslationPipeline.prepare` does, and
the target goes through the pipeline's own post-check (`check_terms_detailed`).
So a pair's report equals `TranslationResult.terms` for a translation that
produced the same target text.
"""

from typing import Literal

from pydantic import BaseModel, Field, computed_field

from parlance.domains import DEFAULT_DOMAIN, describe_domain
from parlance.glossary.matcher import GlossaryMatcher
from parlance.glossary.repository import GlossaryRepository
from parlance.glossary.term_checker import check_terms_detailed
from parlance.models import (
    DOMAIN_DESCRIPTION,
    GlossaryTerm,
    LangPair,
    LanguageTag,
    RequestDomain,
    TermReport,
)
from parlance.profiles import LanguageProfile, get_profile
from parlance.sources import segmentation
from parlance.sources.plain_text import PlainTextSource

TermStatus = Literal["hit", "missed"]


class TerminologyQaRequest(BaseModel):
    """One existing translation to check (CLI, batch files and `POST /qa`)."""

    id: str | None = None  # caller's id, echoed in the report (batch rows)
    source_text: str = Field(min_length=1)
    target_text: str = Field(min_length=1)
    source_lang: LanguageTag
    target_lang: LanguageTag
    source_locale: LanguageTag | None = None  # defaults to the language profile's locale
    target_locale: LanguageTag | None = None
    domain: RequestDomain = Field(
        default=DEFAULT_DOMAIN,
        description=DOMAIN_DESCRIPTION.split(" Any other")[0]
        + " With no domain there is no glossary to check against, and the report's `note` "
        "says so.",
    )


class TermFinding(BaseModel):
    """One glossary term found in the source, and what the target did with it."""

    term_id: str
    source_term: str
    target_term: str  # the approved translation
    status: TermStatus  # hit: the approved term is in the target; missed: it is not
    # A banned variant found in the target (as written in the glossary). Independent of
    # `status`: the target can use the approved term in one place and a banned one elsewhere.
    forbidden_variant: str | None = None
    # Where the term was first found: the source segment (sentence) index, and offsets
    # into that segment's *normalized* text (the profile's normalize()), as the matcher sees it.
    segment: int
    start: int
    end: int
    fuzzy_score: float = 100.0  # 100 = exact (normalized) match


class PairReport(BaseModel):
    """Terminology QA outcome for one pair."""

    id: str | None = None
    lang_pair: str  # e.g. "en-GB->th-TH"
    domain: str | None  # None: checked with no domain
    # Why nothing could be checked: no domain, or no glossary entries for this direction and
    # domain. None when the glossary has entries (even if this source contains none of them).
    # Left out of the JSON when None, so reports with a glossary read as before.
    note: str | None = Field(default=None, exclude_if=lambda value: value is None)
    segments: int  # source segments checked
    terms: list[TermFinding] = Field(default_factory=list)  # in order of first occurrence
    report: TermReport  # term_ids by outcome, exactly as the pipeline's post-check
    # Glossary target terms the post-check blanked because they contain a reported term
    # (`TermCheckDetail.containing`); the UI marks with them. Not part of the JSON report.
    containing_targets: list[str] = Field(default_factory=list, exclude=True)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def accuracy(self) -> float | None:
        """Share of found terms rendered with the approved target; None when none were found."""
        return self.report.accuracy


class _Direction:
    """Profiles, pair and matcher for one (direction, locales, domain)."""

    def __init__(
        self,
        glossary: GlossaryRepository,
        source: LanguageProfile,
        target: LanguageProfile,
        pair: LangPair,
        domain: str | None,
    ) -> None:
        self.source = source
        self.target = target
        self.pair = pair
        self.terms = glossary.terms_for(pair, domain)
        self.matcher = GlossaryMatcher(self.terms, source)


class TerminologyChecker:
    """Checks pairs against one glossary.

    Glossary terms are fetched and the matcher built once per direction and
    domain, so a batch costs one glossary query per direction, not per pair.
    Not thread-safe: use one checker per request or batch.
    """

    def __init__(self, glossary: GlossaryRepository) -> None:
        self._glossary = glossary
        self._directions: dict[tuple[LangPair, str | None], _Direction] = {}

    def _direction(self, request: TerminologyQaRequest) -> _Direction:
        source = get_profile(request.source_lang)  # UnknownLanguageError (a ValueError)
        target = get_profile(request.target_lang)
        pair = LangPair(
            source_lang=source.code,
            target_lang=target.code,
            source_locale=request.source_locale or source.default_locale,
            target_locale=request.target_locale or target.default_locale,
        )
        key = (pair, request.domain)
        if key not in self._directions:
            self._directions[key] = _Direction(self._glossary, source, target, pair, request.domain)
        return self._directions[key]

    def check(self, request: TerminologyQaRequest) -> PairReport:
        """Find glossary terms in the source and check the target for each one."""
        direction = self._direction(request)
        segments = segmentation.segment(
            PlainTextSource(request.source_text).load(), direction.source
        )

        # Same lookup as `stages.lookup_terms` (per segment, first occurrence wins), keeping
        # where each term was found.
        found: dict[str, tuple[GlossaryTerm, int, int, int, float]] = {}
        for segment in segments:
            for hit in direction.matcher.find(segment.text):
                found.setdefault(
                    hit.term.term_id,
                    (hit.term, segment.index, hit.start, hit.end, hit.fuzzy_score),
                )

        terms = [entry[0] for entry in found.values()]
        detail = check_terms_detailed(
            terms, request.target_text, direction.target, glossary=direction.terms
        )
        hit_ids = set(detail.report.hit)
        findings = [
            TermFinding(
                term_id=term.term_id,
                source_term=term.source_term,
                target_term=term.target_term,
                status="hit" if term.term_id in hit_ids else "missed",
                forbidden_variant=detail.forbidden_found.get(term.term_id),
                segment=segment_index,
                start=start,
                end=end,
                fuzzy_score=fuzzy_score,
            )
            for term, segment_index, start, end, fuzzy_score in found.values()
        ]
        return PairReport(
            id=request.id,
            lang_pair=str(direction.pair),
            domain=request.domain,
            note=_no_glossary_note(direction, request.domain),
            segments=len(segments),
            terms=findings,
            report=detail.report,
            containing_targets=detail.containing,
        )


def _no_glossary_note(direction: _Direction, domain: str | None) -> str | None:
    """Say why nothing could be checked, so an empty report is not read as a clean one."""
    if direction.terms:
        return None
    if domain is None:
        return "No domain given: there is no glossary to check against."
    return (
        f"No glossary entries for {describe_domain(domain)} in {direction.pair}: "
        "nothing to check against."
    )


def check_pair(
    source_text: str,
    target_text: str,
    source_lang: str,
    target_lang: str,
    glossary: GlossaryRepository,
    *,
    domain: str | None = DEFAULT_DOMAIN,
    source_locale: str | None = None,
    target_locale: str | None = None,
) -> PairReport:
    """Check one existing translation against the glossary. No model call."""
    request = TerminologyQaRequest(
        source_text=source_text,
        target_text=target_text,
        source_lang=source_lang,
        target_lang=target_lang,
        source_locale=source_locale,
        target_locale=target_locale,
        domain=domain,
    )
    return TerminologyChecker(glossary).check(request)
