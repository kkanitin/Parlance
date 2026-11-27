"""L2 terminology (PAR-192): glossary adherence and consistency across the document.

- **Adherence** = correct target terms / expected terms. For the document it is terminology
  QA's own check (`TerminologyChecker`, PAR-23), so it equals that pair's `PairReport`;
  per scoring unit, the glossary terms of the unit's source sentences are checked in its
  translation with `check_terms_detailed`. Nested terms behave as in the term check: a
  target span counts only for the longest glossary term it matches (被保険者 is not a hit
  for 保険者).
- **Consistency** = share of glossary terms occurring two or more times in the source that
  the whole translation renders one way: exactly one of the term's candidate renderings
  (approved target or forbidden variant, `glossary.consistency`, shared with the eval's
  PAR-176 metric) appears in it. Counted over the whole text, not per unit, so a
  translation that merges two sentences is still checked. A term with no rendering at all
  is adherence's business. Document only.
- The document's L2 score combines them with the fixed `scoring_terminology_weights`; a
  part that does not apply leaves the other alone. L2 is None, with a reason, when the
  text has no glossary term.

Expected terms come from the request's inline glossary when it has one, else from the
glossary repository for the request's direction and domain.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from parlance.glossary.consistency import candidates, occurrences, renderings_used
from parlance.glossary.matcher import GlossaryMatcher
from parlance.glossary.repository import GlossaryRepository, InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, LangPair
from parlance.pipeline.term_checker import check_terms_detailed
from parlance.profiles import LanguageProfile
from parlance.scoring.models import InlineTerm, LayerScore
from parlance.terminology_qa.check import TerminologyChecker, TerminologyQaRequest

INLINE_DOMAIN = "inline"  # the domain of a request's own glossary in the in-memory repository
NO_TERM = "no glossary term in the source"
NO_SEGMENT_TERM = "no glossary term in this segment"
NO_REPEATED_TERM = "no glossary term occurs twice in the source"


@dataclass(frozen=True)
class TerminologyScores:
    """The terminology layer of a scorecard."""

    document: LayerScore
    adherence: LayerScore
    consistency: LayerScore
    units: list[LayerScore]
    expected_terms: int
    hit_terms: int


def inline_repository(
    terms: Sequence[InlineTerm], source: LanguageProfile, target: LanguageProfile
) -> InMemoryGlossaryRepository:
    """A request's own glossary as a repository for (source, target, `INLINE_DOMAIN`)."""
    return InMemoryGlossaryRepository(
        GlossaryTerm(
            term_id=f"inline-{number}",
            source_lang=source.code,
            target_lang=target.code,
            domain=INLINE_DOMAIN,
            source_term=term.source_term,
            target_term=term.target_term,
            forbidden_variants=term.forbidden_variants,
        )
        for number, term in enumerate(terms, start=1)
    )


def score_terminology(
    *,
    source_text: str,
    target_text: str,
    units: Sequence[tuple[Sequence[str], str]],
    pair: LangPair,
    domain: str | None,
    glossary: GlossaryRepository,
    source: LanguageProfile,
    target: LanguageProfile,
    weights: Mapping[str, float],
) -> TerminologyScores:
    """Score adherence per unit and for the document, and consistency for the document.

    ``units`` are each scoring unit's source sentences and its translation text.
    """
    report = TerminologyChecker(glossary).check(
        TerminologyQaRequest(
            source_text=source_text,
            target_text=target_text,
            source_lang=pair.source_lang,
            target_lang=pair.target_lang,
            source_locale=pair.source_locale,
            target_locale=pair.target_locale,
            domain=domain,
        )
    )
    terms = glossary.terms_for(pair, domain)
    matcher = GlossaryMatcher(terms, source)
    unit_scores = []
    for sentences, translation in units:
        expected: dict[str, GlossaryTerm] = {}
        for sentence in sentences:
            for term in matcher.find_terms(sentence):
                expected.setdefault(term.term_id, term)
        if not expected:
            unit_scores.append(LayerScore.missing(NO_SEGMENT_TERM))
            continue
        accuracy = check_terms_detailed(
            list(expected.values()), translation, target, glossary=terms
        ).report.accuracy
        unit_scores.append(LayerScore.of(100.0 * (accuracy or 0.0)))
    adherence = report.report.accuracy
    if adherence is None:
        missing = LayerScore.missing(NO_TERM)
        return TerminologyScores(missing, missing, missing, unit_scores, 0, 0)
    found = {f.term_id for f in report.terms}
    repeated = [
        (term, options)
        for term, options in candidates([t for t in terms if t.term_id in found]).items()
        if occurrences(term, source_text, source) >= 2
    ]
    one_way = [len(renderings_used(target_text, options, target)) == 1 for _t, options in repeated]
    consistency = (
        LayerScore.of(100.0 * sum(one_way) / len(one_way))
        if one_way
        else LayerScore.missing(NO_REPEATED_TERM)
    )
    adherence_score = LayerScore.of(100.0 * adherence)
    return TerminologyScores(
        document=LayerScore.of(
            combine({"adherence": adherence_score.score, "consistency": consistency.score}, weights)
        ),
        adherence=adherence_score,
        consistency=consistency,
        units=unit_scores,
        expected_terms=len(report.report.hit) + len(report.report.missed),
        hit_terms=len(report.report.hit),
    )


def combine(scores: Mapping[str, float | None], weights: Mapping[str, float]) -> float:
    """Weighted mean of the scores that are present (a missing one's weight is spread).

    At least one score must be present.
    """
    present = {name: score for name, score in scores.items() if score is not None}
    total = sum(weights[name] for name in present)
    if total == 0:  # every present part has weight 0: an unweighted mean
        return sum(present.values()) / len(present)
    return sum(weights[name] * score for name, score in present.items()) / total
