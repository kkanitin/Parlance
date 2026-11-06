"""Post-check: did the translation use the approved terminology?"""

from parlance.models import GlossaryTerm, TermReport
from parlance.profiles import LanguageProfile


def check_terms(
    expected: list[GlossaryTerm], output: str, target_profile: LanguageProfile
) -> TermReport:
    """Classify each expected term as hit or missed, and flag forbidden variants.

    Approved target terms are masked out before searching for forbidden variants,
    so a banned variant that happens to be a substring of the approved term is
    not counted against a correct translation.
    """
    normalized = target_profile.normalize(output)
    report = TermReport()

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
                break

    return report
