"""Compare the facts of a source and its translation (PAR-158).

A fact is a number, amount, percentage, identifier or date
(`parlance.profiles.facts`). Each side's profile finds them, so Thai digits, kanji
numerals, spelled-out Thai amounts and Buddhist Era years become the same
language-neutral keys as their English counterparts.

The comparison is by distinct value, not by count: every source value must be in the
translation and every translation value in the source. A changed digit therefore
shows up twice, as a missing source value and an extra one. A spelled-out number that
may just be a word ("one of the parties") is soft: it can excuse a value on the other
side but is never reported itself. A Thai date whose year was left in the Common Era is
reported as a calendar issue even though its date matches.

Pure code, no model call: usable on any existing translation.
"""

from collections.abc import Sequence
from typing import Literal

from pydantic import BaseModel, Field, computed_field

from parlance.profiles import LanguageProfile
from parlance.profiles.facts import Fact, FactKind

IssueKind = Literal["missing", "extra", "currency", "calendar"]


class FactMention(BaseModel):
    """A fact as written on one side."""

    kind: FactKind
    text: str
    currency: str | None = None
    # Its language-neutral values ("n:100000", "y:1992"), so a segment's issue can be
    # matched with the whole document's (`parlance.quality.confidence`).
    values: list[str] = Field(default_factory=list)

    @classmethod
    def of(cls, fact: Fact) -> "FactMention":
        return cls(
            kind=fact.kind,
            text=fact.text,
            currency=fact.currency,
            values=sorted(f"{name}:{value}" for name, value in fact.keys),
        )


class FactIssue(BaseModel):
    """Something a reviewer must check: the fact concerned and why."""

    kind: IssueKind
    # The source fact for missing and currency issues, the translation's for extra and
    # calendar issues.
    fact: FactMention
    message: str


class FactReport(BaseModel):
    """Facts of one source and its translation, and what does not agree."""

    source_facts: list[FactMention] = Field(default_factory=list)
    target_facts: list[FactMention] = Field(default_factory=list)
    issues: list[FactIssue] = Field(default_factory=list)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def ok(self) -> bool:
        return not self.issues

    def reasons(self) -> list[str]:
        """One line per issue, for a needs-review flag."""
        return [issue.message for issue in self.issues]


def distinct(facts: Sequence[Fact]) -> list[Fact]:
    """Hard facts, first of each value (the same keys) only."""
    seen: set[frozenset[tuple[str, str]]] = set()
    kept: list[Fact] = []
    for fact in facts:
        if fact.hard and fact.keys not in seen:
            seen.add(fact.keys)
            kept.append(fact)
    return kept


def _matches(fact: Fact, others: Sequence[Fact]) -> list[Fact]:
    """Facts on the other side that share a value with ``fact``.

    A date matches only another date: a bare year does not excuse a dropped day.
    """
    keys = fact.keys
    if fact.kind == "date":
        keys = frozenset(key for key in keys if key[0] != "y")
    return [other for other in others if keys & other.keys]


def compare_facts(source_facts: Sequence[Fact], target_facts: Sequence[Fact]) -> FactReport:
    """Compare facts already found on each side."""
    issues: list[FactIssue] = []
    source_hard = distinct(source_facts)
    target_hard = distinct(target_facts)
    for fact in source_hard:
        matched = _matches(fact, target_facts)
        if not matched:
            issues.append(
                FactIssue(
                    kind="missing",
                    fact=FactMention.of(fact),
                    message=f"{fact.text} is in the source but not in the translation",
                )
            )
            continue
        written = {m.currency for m in matched if m.currency is not None}
        if fact.currency is not None and written and fact.currency not in written:
            issues.append(
                FactIssue(
                    kind="currency",
                    fact=FactMention.of(fact),
                    message=(
                        f"{fact.text} is in {fact.currency} but in "
                        f"{', '.join(sorted(written))} in the translation"
                    ),
                )
            )
    for fact in target_hard:
        if not _matches(fact, source_facts):
            issues.append(
                FactIssue(
                    kind="extra",
                    fact=FactMention.of(fact),
                    message=f"{fact.text} is in the translation but not in the source",
                )
            )
        if fact.calendar_note is not None:
            issues.append(
                FactIssue(
                    kind="calendar",
                    fact=FactMention.of(fact),
                    message=f"{fact.text}: {fact.calendar_note}",
                )
            )
    return FactReport(
        source_facts=[FactMention.of(fact) for fact in source_hard],
        target_facts=[FactMention.of(fact) for fact in target_hard],
        issues=issues,
    )


def check_facts(
    source: str,
    target: str,
    source_profile: LanguageProfile,
    target_profile: LanguageProfile,
) -> FactReport:
    """Numbers, amounts, percentages, IDs and dates of ``source`` against ``target``."""
    return compare_facts(source_profile.find_facts(source), target_profile.find_facts(target))
