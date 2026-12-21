"""Naturalize meaning check (PAR-237): does a kept rewrite still say what the source says?

The rewrite never sees the source (PAR-220), and the guard (`guard.py`) sees only what can be
counted: numbers, identifiers, negations, length, format and glossary terms. A paraphrase
that keeps all of those and changes the law ("jointly liable" -> "jointly and severally
liable", PAR-221) passes it. This check shows a model the source, the draft and the rewrite
of every segment the guard accepted, in one call, and asks only for a difference in meaning
the rewrite has and the draft does not, so an error the draft already had never rejects its
rewrite. A segment it flags keeps its draft, with the reason `meaning:<kind>`.

A rate limit is raised to the caller (the pipeline keeps the drafts or, in an eval, retries
the item). Any other failure, or an answer that cannot be read, fails closed: every segment
of the call keeps its draft with `MEANING_CHECK_ERROR`, since an unchecked rewrite is what
this check exists to stop. A line that cannot be read, or a "same" with more after it, fails
only its own segment.

A rejection spreads to the accepted rewrites next to it (`with_neighbours`): a rewrite may
move wording from one segment into the next, and keeping one of the two would then lose
that wording or say it twice.
"""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from importlib.resources.abc import Traversable

from pydantic import BaseModel, Field

from parlance.models import Usage
from parlance.profiles import LanguageProfile
from parlance.prompt_template import PromptTemplate, parse_numbered_output
from parlance.refine.critic import flatten
from parlance.translators.base import ChatModel, is_rate_limit

TEMPLATE_NAME = "meaning_check"
DEFAULT_VERSION = "v1"

MEANING = "meaning"  # reasons are `meaning:added`, `meaning:dropped`, `meaning:changed`
# A rewrite next to one the check rejected, in the same run of neighbouring accepted
# segments: the rewrite may have moved wording between them, so the run keeps its drafts.
MEANING_NEIGHBOUR = f"{MEANING}:neighbour"
KINDS = ("added", "dropped", "changed")
SAME = "same"
# The check failed (no answer, broken numbering, an unreadable line): the draft is kept.
MEANING_CHECK_ERROR = "meaning_check_error"
MEANING_CHECK_FAILED_WARNING = "meaning check failed ({error}); kept the drafts"
MEANING_CHECK_NUMBERING_WARNING = "meaning check answer lost the numbering; kept the drafts"
GAP = "(text not shown)"  # between two items that are not neighbouring segments

_VERDICT = re.compile(r"^\W*(same|added|dropped|changed)\b\W*(.*)$", re.IGNORECASE | re.DOTALL)


@dataclass(frozen=True)
class MeaningItem:
    """One accepted rewrite to check: its segment's position, source, draft and rewrite."""

    index: int  # the segment's position in the request: a gap between items is marked
    source: str
    draft: str
    rewrite: str


@dataclass(frozen=True)
class MeaningVerdict:
    """Whether a rewrite keeps the source's meaning; ``reason`` is None when it does.

    ``note`` is the model's few words on the difference. It can quote the text, so it goes
    to the trace only, never to the report or the eval's records.
    """

    reason: str | None = None
    note: str | None = None

    @property
    def kept(self) -> bool:
        return self.reason is None


class MeaningCheck(BaseModel):
    """The check's answer, one verdict per item sent."""

    verdicts: list[MeaningVerdict]
    model: str | None  # None when nothing was sent
    usage: Usage
    template_id: str
    raw: str | None = None  # the answer before parsing; None when nothing was sent
    warnings: list[str] = Field(default_factory=list)


class MeaningChecker:
    """Checks accepted rewrites against their source with a chat model and a versioned prompt."""

    def __init__(self, prompts_dir: Traversable, version: str = DEFAULT_VERSION) -> None:
        self._template = PromptTemplate(prompts_dir / f"{TEMPLATE_NAME}.{version}.md")

    @property
    def template_id(self) -> str:
        return self._template.template_id

    def check(
        self,
        chat: ChatModel,
        items: Sequence[MeaningItem],
        source: LanguageProfile,
        target: LanguageProfile,
        *,
        source_locale: str,
        target_locale: str,
        genre: str | None = None,
    ) -> MeaningCheck:
        """One call for every item, numbered 1..n; no call when there are none.

        A rate limit is raised. Any other failure, or broken numbering, gives every item
        `MEANING_CHECK_ERROR`; a line that is not a verdict gives its own item that reason.
        """
        result = MeaningCheck(verdicts=[], model=None, usage=Usage(), template_id=self.template_id)
        if not items:
            return result
        failed = [MeaningVerdict(reason=MEANING_CHECK_ERROR)] * len(items)
        system, user = self.prompt(
            items,
            source=source,
            target=target,
            source_locale=source_locale,
            target_locale=target_locale,
            genre=genre,
        )
        try:
            completion = chat.complete(system, user)
        except Exception as exc:  # provider SDKs raise many types; the drafts stand
            if is_rate_limit(exc):
                raise
            # The type name only: an exception message can quote the text.
            result.warnings.append(MEANING_CHECK_FAILED_WARNING.format(error=type(exc).__name__))
            result.verdicts = failed
            return result
        result.model, result.usage, result.raw = completion.model, completion.usage, completion.text
        verdicts = parse_verdicts(completion.text, len(items))
        if verdicts is None:
            result.warnings.append(MEANING_CHECK_NUMBERING_WARNING)
            result.verdicts = failed
            return result
        result.verdicts = verdicts
        return result

    def prompt(
        self,
        items: Sequence[MeaningItem],
        *,
        source: LanguageProfile,
        target: LanguageProfile,
        source_locale: str,
        target_locale: str,
        genre: str | None = None,
    ) -> tuple[str, str]:
        """The (system, user) messages: the system message depends only on the document."""
        t = self._template
        names = {
            "source_name": source.name,
            "source_locale": source_locale,
            "target_name": target.name,
            "target_locale": target_locale,
        }
        system = [t.render("system", **names)]
        if genre and genre.strip():
            system.append(t.render("genre", genre=genre.strip()))
        user = t.render("user", optional_sections="", items=format_items(items), **names)
        return "\n\n".join(system), user.strip()


def format_items(items: Sequence[MeaningItem]) -> str:
    """Number the items 1..n, source, draft and rewrite each on one line, in segment order.

    `GAP` goes between two items that are not neighbouring segments: wording the rewrite
    moved from one segment into the next is not a difference, but it cannot move across
    a segment that is not shown (its draft stands).
    """
    blocks: list[str] = []
    previous: int | None = None
    for n, item in enumerate(items, 1):
        if previous is not None and item.index != previous + 1:
            blocks.append(GAP)
        blocks.append(
            f"[{n}]\nSource: {flatten(item.source)}\nDraft: {flatten(item.draft)}\n"
            f"Rewrite: {flatten(item.rewrite)}"
        )
        previous = item.index
    return "\n\n".join(blocks)


def parse_verdicts(answer: str, expected: int) -> list[MeaningVerdict] | None:
    """One verdict per "[n] same" / "[n] <kind>: note" line; None if the numbering broke.

    The last line for a number counts: models correct themselves ("[1] changed: ... on
    reflection not a difference", then "[1] same"), and the prompt says the last line wins.
    An unnumbered line continues the note before it. A line that does not start with a
    known verdict gets `MEANING_CHECK_ERROR`, and so does "same" followed by anything but
    punctuation ("same, except it drops ..."): a hedged answer is not a clean "same".
    """
    lines = parse_numbered_output(answer, expected)
    if lines is None:
        return None
    return [_verdict(line) for line in lines]


def _verdict(line: str) -> MeaningVerdict:
    match = _VERDICT.match(line.strip())
    if match is None:
        return MeaningVerdict(reason=MEANING_CHECK_ERROR)
    kind, note = match.group(1).lower(), match.group(2).strip() or None
    if kind == SAME:
        return MeaningVerdict(reason=MEANING_CHECK_ERROR) if note else MeaningVerdict()
    return MeaningVerdict(reason=f"{MEANING}:{kind}", note=note)


def with_neighbours(reasons: Mapping[int, str | None]) -> dict[int, str | None]:
    """Each checked segment's reason, a rejection spread over its run of neighbours.

    ``reasons`` maps segment index to the check's reason (None = kept). In a run of
    consecutive indices with any rejection, the kept ones get `MEANING_NEIGHBOUR`.
    """
    result = dict(reasons)
    run: list[int] = []
    for index in [*sorted(reasons), None]:
        if index is not None and run and index == run[-1] + 1:
            run.append(index)
            continue
        if any(reasons[i] for i in run):
            for i in run:
                result[i] = reasons[i] or MEANING_NEIGHBOUR
        run = [index] if index is not None else []
    return result
