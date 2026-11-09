"""Post-check: did the translation use the approved terminology?"""

from pydantic import BaseModel, Field

from parlance.models import GlossaryTerm, TermReport
from parlance.profiles import LanguageProfile


class TermCheckDetail(BaseModel):
    """`TermReport` plus which forbidden variant was found for each flagged term."""

    report: TermReport
    # term_id -> the first forbidden variant (as written in the glossary) found in the output
    forbidden_found: dict[str, str] = Field(default_factory=dict)


def check_terms_detailed(
    expected: list[GlossaryTerm], output: str, target_profile: LanguageProfile
) -> TermCheckDetail:
    """Classify each expected term as hit or missed, and flag forbidden variants.

    Approved target terms are masked out before searching for forbidden variants,
    so a banned variant that happens to be a substring of the approved term is
    not counted against a correct translation. A term can be both hit and
    flagged: the approved term in one place, a banned variant in another.
    """
    normalized = target_profile.normalize(output)
    report = TermReport()
    forbidden_found: dict[str, str] = {}

    masked = normalized
    for term in expected:
        approved = target_profile.term_pattern(target_profile.normalize(term.target_term))
        if approved.search(normalized):
            report.hit.append(term.term_id)
            masked = approved.sub(lambda m: " " * len(m.group(0)), masked)
        else:
            report.missed.append(term.term_id)

    for term in expected:
        for variant in term.forbidden_variants:
            pattern = target_profile.term_pattern(target_profile.normalize(variant))
            if pattern.search(masked):
                report.forbidden_used.append(term.term_id)
                forbidden_found[term.term_id] = variant
                break

    return TermCheckDetail(report=report, forbidden_found=forbidden_found)


def check_terms(
    expected: list[GlossaryTerm], output: str, target_profile: LanguageProfile
) -> TermReport:
    """The pipeline's post-check: `check_terms_detailed` without the variant details."""
    return check_terms_detailed(expected, output, target_profile).report
