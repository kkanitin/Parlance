"""Post-check: did the translation use the approved terminology?

A target span counts only for the longest glossary term it matches, as on the source
side (`GlossaryMatcher`, longest first). Before a term's approved target or a banned
variant is searched, every longer glossary target term that contains it is blanked
out of the output. So 被保険者 (insured) in the output is not a hit for 保険者
(insurer), and "hợp đồng bảo hiểm" (insurance contract) is not a hit for "đồng bảo
hiểm" (co-insurance). This is language-neutral; profiles only supply the pattern.
"""

import re
from collections.abc import Sequence

from pydantic import BaseModel, Field

from parlance.models import GlossaryTerm, TermReport
from parlance.profiles import LanguageProfile


class TermCheckDetail(BaseModel):
    """`TermReport` plus which forbidden variant was found for each flagged term."""

    report: TermReport
    # term_id -> the first forbidden variant (as written in the glossary) found in the output
    forbidden_found: dict[str, str] = Field(default_factory=dict)
    # Glossary target terms (as written) blanked out because they contain an expected
    # term's approved target or a banned variant; longest first.
    containing: list[str] = Field(default_factory=list)


def _blank(match: re.Match[str]) -> str:
    return " " * len(match.group(0))


class _Containers:
    """The direction's glossary target terms, to blank out the ones containing a needle."""

    def __init__(
        self, glossary: Sequence[GlossaryTerm], target_lang: str, profile: LanguageProfile
    ) -> None:
        self._profile = profile
        written: dict[str, str] = {}
        for term in glossary:
            if term.target_lang == target_lang:
                written.setdefault(profile.normalize(term.target_term), term.target_term)
        self._terms = sorted(written.items(), key=lambda item: len(item[0]), reverse=True)
        self.used: dict[str, None] = {}  # target terms actually blanked, in order

    def masked(self, text: str, needle: str) -> str:
        """``text`` with every longer glossary target term that contains ``needle`` blanked."""
        for normalized, written in self._terms:
            if len(normalized) <= len(needle) or needle not in normalized:
                continue
            text, count = self._profile.term_pattern(normalized).subn(_blank, text)
            if count:
                self.used.setdefault(written)
        return text


def check_terms_detailed(
    expected: list[GlossaryTerm],
    output: str,
    target_profile: LanguageProfile,
    *,
    glossary: Sequence[GlossaryTerm],
) -> TermCheckDetail:
    """Classify each expected term as hit or missed, and flag forbidden variants.

    ``glossary`` is the direction's whole glossary (not only the expected terms): its
    longer target terms are blanked before a shorter one they contain is searched.
    Approved target terms of hits are blanked too before searching for forbidden
    variants, so a banned variant that happens to be a substring of the approved term
    is not counted against a correct translation. A term can be both hit and flagged:
    the approved term in one place, a banned variant in another.
    """
    normalized = target_profile.normalize(output)
    report = TermReport()
    forbidden_found: dict[str, str] = {}
    by_lang: dict[str, _Containers] = {}

    def containers(term: GlossaryTerm) -> _Containers:
        if term.target_lang not in by_lang:
            by_lang[term.target_lang] = _Containers(glossary, term.target_lang, target_profile)
        return by_lang[term.target_lang]

    masked = normalized
    for term in expected:
        approved_term = target_profile.normalize(term.target_term)
        approved = target_profile.term_pattern(approved_term)
        spans = [
            match.span()
            for match in approved.finditer(containers(term).masked(normalized, approved_term))
        ]
        if spans:
            report.hit.append(term.term_id)
            for start, end in spans:  # only the spans that counted as this term
                masked = masked[:start] + " " * (end - start) + masked[end:]
        else:
            report.missed.append(term.term_id)

    for term in expected:
        for variant in term.forbidden_variants:
            variant_term = target_profile.normalize(variant)
            pattern = target_profile.term_pattern(variant_term)
            if pattern.search(containers(term).masked(masked, variant_term)):
                report.forbidden_used.append(term.term_id)
                forbidden_found[term.term_id] = variant
                break

    used = [written for c in by_lang.values() for written in c.used]
    return TermCheckDetail(report=report, forbidden_found=forbidden_found, containing=used)


def check_terms(
    expected: list[GlossaryTerm],
    output: str,
    target_profile: LanguageProfile,
    *,
    glossary: Sequence[GlossaryTerm],
) -> TermReport:
    """The pipeline's post-check: `check_terms_detailed` without the variant details."""
    return check_terms_detailed(expected, output, target_profile, glossary=glossary).report
