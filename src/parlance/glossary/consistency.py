"""How one term is rendered across a document (PAR-176, shared with scoring in PAR-192).

Pure functions: given the (source, translation) texts of a document's items or segments
and each source term's candidate renderings, find every term that occurs in the source of
**two or more** of them and the rendering each translation uses: the first candidate
found, longest first, as the term check matches. A translation with none has an
unrecognised rendering. A term is **rendered one way** when every occurrence has the same
recognised rendering. Matching uses the profiles' `term_pattern`, so it is as good as the
term check. `eval/consistency.py` (per eval run) and `scoring/terminology.py` (per scored
translation) both call `term_renderings`.
"""

from collections.abc import Mapping, Sequence

from pydantic import BaseModel

from parlance.glossary.term_checker import matchable
from parlance.models import DefinedTerm, GlossaryTerm
from parlance.profiles import LanguageProfile

UNRECOGNISED = ""


class TermRenderings(BaseModel):
    """One term in one document: how each occurrence was rendered."""

    source_term: str
    renderings: list[str]  # one per occurrence, in order; "" = unrecognised

    @property
    def one_way(self) -> bool:
        return len(set(self.renderings)) == 1 and UNRECOGNISED not in self.renderings


def found(term: str, text: str, profile: LanguageProfile) -> bool:
    """Whether ``term`` occurs in ``text`` as the term check would match it."""
    return bool(profile.term_pattern(matchable(term, profile)).search(matchable(text, profile)))


def candidates(
    glossary: Sequence[GlossaryTerm], defined: Sequence[DefinedTerm] = ()
) -> dict[str, list[str]]:
    """Source term -> candidate renderings (glossary first, then proposals), deduplicated."""
    out: dict[str, list[str]] = {}
    for term in glossary:
        values = [term.target_term, *term.forbidden_variants]
        out.setdefault(term.source_term, []).extend(v for v in values if v.strip())
    for defined_term in defined:
        out.setdefault(defined_term.source_term, []).append(defined_term.target_term)
    return {k: list(dict.fromkeys(v)) for k, v in out.items()}


def occurrences(term: str, text: str, profile: LanguageProfile) -> int:
    """How many times ``term`` occurs in ``text`` (as the term check would match it)."""
    pattern = profile.term_pattern(matchable(term, profile))
    return sum(1 for _ in pattern.finditer(matchable(text, profile)))


def renderings_used(translation: str, options: Sequence[str], target: LanguageProfile) -> list[str]:
    """The distinct candidate renderings ``translation`` uses, longest first.

    A span counts for the longest candidate it matches: once found, it is blanked before
    shorter candidates are searched, as the term check does for nested terms.
    """
    text = matchable(translation, target)
    used: list[str] = []
    for option in sorted(options, key=len, reverse=True):
        pattern = target.term_pattern(matchable(option, target))
        if pattern.search(text):
            used.append(option)
            text = pattern.sub(lambda match: " " * len(match.group(0)), text)
    return used


def term_renderings(
    pairs: Sequence[tuple[str, str | None]],
    options: Mapping[str, Sequence[str]],
    source: LanguageProfile,
    target: LanguageProfile,
) -> list[TermRenderings]:
    """Each term found in two or more sources of ``pairs`` and how each one was rendered.

    ``pairs`` are (source, translation) texts in document order; a translation may be
    None (not translated), which is an unrecognised rendering.
    """
    detail: list[TermRenderings] = []
    for source_term, renderings in options.items():
        occurrences = [pair for pair in pairs if found(source_term, pair[0], source)]
        if len(occurrences) < 2:
            continue
        ordered = sorted(renderings, key=len, reverse=True)
        detail.append(
            TermRenderings(
                source_term=source_term,
                renderings=[
                    next(
                        (o for o in ordered if translation and found(o, translation, target)),
                        UNRECOGNISED,
                    )
                    for _source, translation in occurrences
                ],
            )
        )
    return detail
