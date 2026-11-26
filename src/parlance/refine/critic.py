"""MQM critic: a second model annotates a draft translation's errors as JSON (PAR-164).

All pairs of one translation go in one call, numbered as the judge numbers them
(`parlance.quality.llm_judge.format_pairs`), with `parlance/prompts/critique.v<n>.md`.
The answer is trusted only as far as it can be checked:

- invalid JSON, the wrong shape, or numbering that is not exactly 1..n once each gives
  no annotations at all (`parsed=False`) and `CRITIQUE_FAILED_WARNING`, never a guess;
- an annotation whose span is not found verbatim in its own segment's draft, or whose
  category, severity or fields are invalid, is dropped and counted in
  `DROPPED_ANNOTATIONS_WARNING`.

Glossary terms and the fact check's issues may be given as context for the critic to
check against; they are never annotations of their own.
"""

import json
import re
from collections.abc import Sequence
from importlib.resources.abc import Traversable
from typing import Any, Literal, NamedTuple

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from parlance.fact_check.check import FactIssue
from parlance.models import GlossaryTerm, Usage
from parlance.pipeline.prompt_builder import PromptTemplate
from parlance.profiles import LanguageProfile
from parlance.quality.llm_judge import format_pairs
from parlance.translators.base import ChatModel

MqmCategory = Literal["accuracy", "terminology", "fluency", "style"]
MqmSeverity = Literal["minor", "major", "critical"]

CRITIQUE_FAILED_WARNING = "critique unusable (invalid JSON or numbering); no annotations kept"
DROPPED_ANNOTATIONS_WARNING = (
    "critique: {count} annotation(s) dropped (span not in the translation or invalid fields)"
)

# One surrounding Markdown code fence, which models add around JSON despite the prompt.
_FENCE = re.compile(r"\A```[A-Za-z]*\s*\n(.*)\n\s*```\Z", re.DOTALL)


class MqmError(BaseModel):
    """One error the critic found in a segment's draft translation."""

    model_config = ConfigDict(extra="ignore")

    span: str  # verbatim from the segment's draft (whitespace flattened as sent)
    category: MqmCategory
    severity: MqmSeverity
    explanation: str = ""


class Critique(BaseModel):
    """The critic's annotations for one translation, one list per segment."""

    # errors[i] are segment i+1's errors; an empty list is a clean segment, or no
    # annotations at all when `parsed` is False.
    errors: list[list[MqmError]]
    parsed: bool  # False: the answer was unusable and nothing was kept
    model: str
    usage: Usage  # of the critic call, for the caller to add up
    template_id: str
    warnings: list[str] = Field(default_factory=list)


class ParsedCritique(NamedTuple):
    errors: list[list[MqmError]]
    parsed: bool
    warnings: list[str]


def flatten(text: str) -> str:
    """The text as `format_pairs` sends it: runs of whitespace become one space."""
    return " ".join(text.split())


def parse_critique(output: str, drafts: Sequence[str]) -> ParsedCritique:
    """Read the critic's JSON; spans are checked against each segment's own draft."""
    expected = len(drafts)
    failed = ParsedCritique([[] for _ in drafts], False, [CRITIQUE_FAILED_WARNING])
    segments = _segments(output)
    if segments is None:
        return failed
    by_number: dict[int, list[Any]] = {}
    for entry in segments:
        if not isinstance(entry, dict):
            return failed
        number, errors = entry.get("n"), entry.get("errors")
        if (
            not isinstance(number, int)
            or isinstance(number, bool)
            or not 1 <= number <= expected
            or number in by_number
            or not isinstance(errors, list)
        ):
            return failed
        by_number[number] = errors
    if len(by_number) != expected:
        return failed

    kept: list[list[MqmError]] = []
    dropped = 0
    for number, draft in enumerate(drafts, 1):
        segment_errors: list[MqmError] = []
        for item in by_number[number]:
            error = _annotation(item, flatten(draft))
            if error is None:
                dropped += 1
            else:
                segment_errors.append(error)
        kept.append(segment_errors)
    warnings = [DROPPED_ANNOTATIONS_WARNING.format(count=dropped)] if dropped else []
    return ParsedCritique(kept, True, warnings)


def _segments(output: str) -> list[Any] | None:
    text = output.strip()
    fenced = _FENCE.match(text)
    if fenced:
        text = fenced.group(1).strip()
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict) or not isinstance(data.get("segments"), list):
        return None
    segments: list[Any] = data["segments"]
    return segments


def _annotation(item: Any, draft: str) -> MqmError | None:
    try:
        error = MqmError.model_validate(item, strict=True)
    except ValidationError:
        return None
    span = error.span.strip()
    if not span or span not in draft:
        return None
    return error.model_copy(update={"span": span})


def format_context(terms: Sequence[GlossaryTerm], fact_issues: Sequence[FactIssue]) -> str:
    """Context for the critic, ending in a blank line; empty when there is none."""
    parts: list[str] = []
    if terms:
        pairs = dict.fromkeys((t.source_term, t.target_term) for t in terms)
        lines = "\n".join(f"- {source} → {target}" for source, target in pairs)
        parts.append(f"Approved glossary terms (source → translation):\n{lines}")
    if fact_issues:
        messages = dict.fromkeys(issue.message for issue in fact_issues)
        lines = "\n".join(f"- {message}" for message in messages)
        parts.append(
            f"An automatic number and date check flagged these; confirm each yourself:\n{lines}"
        )
    return "".join(f"{part}\n\n" for part in parts)


class MqmCritic:
    """Annotates draft translations with MQM errors, using a chat model and a prompt."""

    def __init__(self, chat: ChatModel, prompts_dir: Traversable, version: str = "v1") -> None:
        self._chat = chat
        self._template = PromptTemplate(prompts_dir / f"critique.{version}.md")
        self.name = f"mqm-critic:{chat.name}"

    @property
    def template_id(self) -> str:
        return self._template.template_id

    def critique(
        self,
        pairs: Sequence[tuple[str, str]],
        source: LanguageProfile,
        target: LanguageProfile,
        source_locale: str,
        target_locale: str,
        *,
        terms: Sequence[GlossaryTerm] = (),
        fact_issues: Sequence[FactIssue] = (),
    ) -> Critique:
        """One call for all ``(source, draft)`` pairs; none when there are no pairs."""
        if not pairs:
            return Critique(
                errors=[],
                parsed=True,
                model=self._chat.name,
                usage=Usage(),
                template_id=self.template_id,
            )
        names = {
            "source_name": source.name,
            "target_name": target.name,
            "source_locale": source_locale,
            "target_locale": target_locale,
        }
        system = self._template.render("system", **names)
        user = self._template.render(
            "user",
            pairs=format_pairs(pairs),
            context=format_context(terms, fact_issues),
            **names,
        ).strip()
        completion = self._chat.complete(system, user)
        parsed = parse_critique(completion.text, [draft for _, draft in pairs])
        return Critique(
            errors=parsed.errors,
            parsed=parsed.parsed,
            model=completion.model,
            usage=completion.usage,
            template_id=self.template_id,
            warnings=parsed.warnings,
        )
