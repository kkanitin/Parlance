"""L2 terminology (PAR-192, PAR-225): glossary adherence and consistency across the document.

**Expected terms.** When the request carries labels (``expected_terms``, an eval item's
term ids), they are the expected terms and the glossary is not matched against the
source: a term the labels leave out (a wrong sense, "office" inside "officers", a fuzzy
match on another word) is not counted. An empty list means "labelled, no term", so L2 is
None. Without labels (`POST /score` with free text) the expected terms are the glossary
terms terminology QA finds in the source (`TerminologyChecker`, PAR-23). Label ids that
are not in the glossary for the direction and domain are left out, with a warning.
Labels are located in each unit's source (its sentences as one text) as `TermLabeller`
set them: exact match against the whole glossary, so a labelled term inside a longer
glossary term (ประกันภัย in ผู้เอาประกันภัย) is not expected at that span. A label found
in no unit (a fuzzy or inflected form, a hand-corrected label) is left out of the document
too, with a warning, so the document and its segments count the same terms.

- **Adherence** = correct target terms / expected terms, for the document and per scoring
  unit (the expected terms found in the unit's source sentences). Each term is checked in
  the translation with `check_terms_detailed`, where a target span counts only for the
  longest glossary term it matches (被保険者 is not a hit for 保険者), with one exception
  (`renders_shorter`): a longer glossary term whose source term contains the expected
  term's source term, and which the source does not have (not expected), is not blanked.
  So ใบอนุญาตเป็นตัวแทนประกันชีวิต counts for "life insurance agent" when the source says
  "licenses to be a life insurance agent" and not "life insurance agent license", and a
  source typo that breaks "Office of Insurance Commission" leaves "office" a hit. Hence
  adherence can be higher than terminology QA's `PairReport`, which blanks every longer
  glossary term.
- **Consistency** = share of expected terms occurring two or more times in the source that
  the whole translation renders one way: exactly one of the term's candidate renderings
  (approved target or forbidden variant, `glossary.consistency`, shared with the eval's
  PAR-176 metric) appears in it. Counted over the whole text, not per unit, so a
  translation that merges two sentences is still checked. A term with no rendering at all
  is adherence's business. Document only.
- The document's L2 score combines them with the fixed `scoring_terminology_weights`; a
  part that does not apply leaves the other alone. L2 is None, with a reason, when there
  is no expected term.

The glossary is the request's inline glossary when it has one, else the glossary
repository for the request's direction and domain.
"""

from collections.abc import Mapping, Sequence, Set
from dataclasses import dataclass

from parlance.glossary.consistency import candidates, occurrences, renderings_used
from parlance.glossary.matcher import GlossaryMatcher
from parlance.glossary.repository import GlossaryRepository, InMemoryGlossaryRepository
from parlance.glossary.term_checker import check_terms_detailed
from parlance.models import GlossaryTerm, LangPair, TermReport
from parlance.profiles import LanguageProfile
from parlance.scoring.aggregate import weighted_mean
from parlance.scoring.models import InlineTerm, LayerScore
from parlance.terminology_qa.check import TerminologyChecker, TerminologyQaRequest

INLINE_DOMAIN = "inline"  # the domain of a request's own glossary in the in-memory repository
NO_TERM = "no glossary term in the source"
NO_SEGMENT_TERM = "no glossary term in this segment"
NO_REPEATED_TERM = "no glossary term occurs twice in the source"
NO_LABELLED_TERM = "no expected term labelled"
NO_LOCATED_LABEL = "no labelled term found in the source"
UNKNOWN_LABELS_WARNING = (
    "{count} expected term id(s) not in the glossary for this direction and domain, "
    "not counted: {ids}"
)
UNLOCATED_LABELS_WARNING = (
    "{count} expected term id(s) not found in the source by exact match (outside longer "
    "glossary terms), not counted: {ids}"
)


@dataclass(frozen=True)
class TerminologyScores:
    """The terminology layer of a scorecard."""

    document: LayerScore
    adherence: LayerScore
    consistency: LayerScore
    units: list[LayerScore]
    expected_terms: int
    hit_terms: int
    warnings: list[str]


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


def renders_shorter(
    term: GlossaryTerm, longer: GlossaryTerm, expected: Set[str], source: LanguageProfile
) -> bool:
    """Whether a target span of ``longer`` may count for ``term`` (see the module docstring):
    ``longer`` is not expected and its source term contains ``term``'s."""
    return (
        longer.term_id != term.term_id
        and longer.term_id not in expected
        and source.normalize(term.source_term) in source.normalize(longer.source_term)
    )


def adherence_report(
    expected: Sequence[GlossaryTerm],
    translation: str,
    *,
    glossary: Sequence[GlossaryTerm],
    expected_ids: Set[str],
    source: LanguageProfile,
    target: LanguageProfile,
) -> TermReport:
    """Hit or missed for each of ``expected`` in ``translation``, by `check_terms_detailed`
    with the longer glossary terms that `renders_shorter` allows left unblanked.

    ``expected_ids`` are the terms the whole source has (labelled or found)."""
    report = TermReport()
    for term in expected:
        containers = [t for t in glossary if not renders_shorter(term, t, expected_ids, source)]
        hit = check_terms_detailed([term], translation, target, glossary=containers).report.hit
        (report.hit if hit else report.missed).append(term.term_id)
    return report


def locate(
    sentences: Sequence[str], matcher: GlossaryMatcher, expected_ids: Set[str], separator: str
) -> list[GlossaryTerm]:
    """The expected terms ``matcher`` finds in a unit's source, once each.

    The unit's sentences are matched as one text: a term can span the split between two
    of them (Thai sentences split at a space, as in มีคุณสมบัติ ดังต่อไปนี้).
    """
    found: dict[str, GlossaryTerm] = {}
    for term in matcher.find_terms(separator.join(sentences)):
        if term.term_id in expected_ids:
            found.setdefault(term.term_id, term)
    return list(found.values())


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
    labels: Sequence[str] | None = None,
) -> TerminologyScores:
    """Score adherence per unit and for the document, and consistency for the document.

    ``units`` are each scoring unit's source sentences and its translation text.
    ``labels``: the expected term ids, or None to match the glossary against the source.
    """
    terms = glossary.terms_for(pair, domain)
    warnings: list[str] = []
    if labels is None:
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
        by_id = {t.term_id: t for t in terms}
        expected = [by_id[finding.term_id] for finding in report.terms]
        matcher = GlossaryMatcher(terms, source)
        no_term = NO_TERM
    else:
        by_id = {t.term_id: t for t in terms}
        unknown = [tid for tid in dict.fromkeys(labels) if tid not in by_id]
        if unknown:
            warnings.append(
                UNKNOWN_LABELS_WARNING.format(count=len(unknown), ids=", ".join(unknown))
            )
        expected = [by_id[tid] for tid in dict.fromkeys(labels) if tid in by_id]
        # Labels are set by exact match against the whole glossary (`TermLabeller`), so
        # locate them in units the same way: a labelled term inside a longer glossary term
        # (ประกันภัย in ผู้เอาประกันภัย) is not expected at that span.
        matcher = GlossaryMatcher(terms, source, fuzzy_threshold=None)
        no_term = NO_LABELLED_TERM
    expected_ids = {t.term_id for t in expected}

    units_expected = [
        locate(sentences, matcher, expected_ids, source.sentence_separator)
        for sentences, _translation in units
    ]
    if labels is not None:
        # A label no unit has (a fuzzy or inflected form, a hand-corrected label, a label
        # only inside a longer glossary term) would move the document's adherence but no
        # segment's: count only the located ones, and say so.
        located = {t.term_id for unit_expected_terms in units_expected for t in unit_expected_terms}
        unlocated = [t.term_id for t in expected if t.term_id not in located]
        if unlocated:
            warnings.append(
                UNLOCATED_LABELS_WARNING.format(count=len(unlocated), ids=", ".join(unlocated))
            )
            expected = [t for t in expected if t.term_id in located]
            expected_ids = located
            if not expected:
                no_term = NO_LOCATED_LABEL

    def adherence_of(unit_expected: Sequence[GlossaryTerm], text: str) -> TermReport:
        return adherence_report(
            unit_expected,
            text,
            glossary=terms,
            expected_ids=expected_ids,
            source=source,
            target=target,
        )

    unit_scores = []
    for unit_expected_terms, (_sentences, translation) in zip(units_expected, units, strict=True):
        if not unit_expected_terms:
            unit_scores.append(LayerScore.missing(NO_SEGMENT_TERM))
            continue
        accuracy = adherence_of(unit_expected_terms, translation).accuracy
        unit_scores.append(LayerScore.of(100.0 * (accuracy or 0.0)))
    document = adherence_of(expected, target_text)
    adherence = document.accuracy
    if adherence is None:
        missing = LayerScore.missing(no_term)
        return TerminologyScores(missing, missing, missing, unit_scores, 0, 0, warnings)
    repeated = [
        (term, options)
        for term, options in candidates(expected).items()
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
        expected_terms=len(document.hit) + len(document.missed),
        hit_terms=len(document.hit),
        warnings=warnings,
    )


def combine(scores: Mapping[str, float | None], weights: Mapping[str, float]) -> float:
    """`aggregate.weighted_mean` of the scores; at least one must be present."""
    value = weighted_mean(scores, weights)
    if value is None:
        raise ValueError("no score to combine")
    return value
