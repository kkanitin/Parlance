"""Refine step: the translator fixes only the spans the critic flagged (PAR-165).

Only segments with at least one annotation (at or above ``min_severity``) are sent, in one
call with `parlance/prompts/refine.v<n>.md`, numbered 1..k. Every other segment keeps its
draft string unchanged, byte for byte. The answer is read with `parse_numbered_output`:
broken numbering or a failed call keeps every draft and adds a warning, never a guess; a
segment that comes back empty keeps its draft. A rate limit (HTTP 429) is raised, not
swallowed, so an eval retries it instead of measuring the draft as if it were refined.

Drafts are shown as `refine.critic.flatten` gives them, the text the critic's spans were
checked against, so every span the refine prompt quotes is in the draft it shows.
"""

from collections.abc import Sequence
from importlib.resources.abc import Traversable

from pydantic import BaseModel, Field

from parlance.models import GlossaryTerm, MqmError, MqmSeverity, Usage
from parlance.pipeline.prompt_builder import (
    PromptTemplate,
    glossary_entries,
    parse_numbered_output,
)
from parlance.profiles import LanguageProfile, RegisterOption
from parlance.refine.critic import flatten
from parlance.translators.base import ChatModel, is_rate_limit

REFINE_FAILED_WARNING = "refine failed ({error}); kept the draft"
REFINE_NUMBERING_WARNING = "refine answer lost the segment numbering; kept the draft"
REFINE_EMPTY_WARNING = "refine returned {count} empty segment(s); kept their draft"

SEVERITY_RANK: dict[MqmSeverity, int] = {"minor": 0, "major": 1, "critical": 2}


class Refinement(BaseModel):
    """The translation after the refine step, one entry per segment."""

    translations: list[str]  # the refined text, or the draft unchanged
    refined: list[bool]  # True where the refined text replaced the draft
    model: str | None  # None when nothing was sent
    usage: Usage  # of the refine call, for the caller to add up
    template_id: str
    # The model's answer before parsing, for the markdown check; None when nothing was sent.
    raw: str | None = None
    warnings: list[str] = Field(default_factory=list)


def flagged(errors: Sequence[MqmError], min_severity: MqmSeverity) -> list[MqmError]:
    """The annotations at or above ``min_severity``."""
    floor = SEVERITY_RANK[min_severity]
    return [error for error in errors if SEVERITY_RANK[error.severity] >= floor]


def format_flagged(items: Sequence[tuple[str, str, Sequence[MqmError]]]) -> str:
    """Number (source, draft, errors) 1..n; texts are flattened as the critic saw them."""
    blocks = []
    for n, (source, draft, errors) in enumerate(items, 1):
        lines = [f"[{n}] SOURCE: {flatten(source)}", f"    DRAFT: {flatten(draft)}", "    ERRORS:"]
        for error in errors:
            note = f"{error.category}, {error.severity}"
            explanation = f": {flatten(error.explanation)}" if error.explanation.strip() else ""
            lines.append(f'    - "{error.span}" ({note}){explanation}')
        blocks.append("\n".join(lines))
    return "\n".join(blocks)


class Refiner:
    """Fixes flagged spans with the translator's own chat model and a versioned prompt."""

    def __init__(self, prompts_dir: Traversable, version: str = "v1") -> None:
        self._template = PromptTemplate(prompts_dir / f"refine.{version}.md")

    @property
    def template_id(self) -> str:
        return self._template.template_id

    def refine(
        self,
        chat: ChatModel,
        pairs: Sequence[tuple[str, str]],
        errors: Sequence[Sequence[MqmError]],
        source: LanguageProfile,
        target: LanguageProfile,
        *,
        source_locale: str,
        target_locale: str,
        glossary: Sequence[GlossaryTerm] = (),
        register: RegisterOption | None = None,
        register_domain: str | None = None,
        min_severity: MqmSeverity = "minor",
    ) -> Refinement:
        """Refine the ``(source, draft)`` pairs whose ``errors`` are at or above
        ``min_severity``; ``errors[i]`` belongs to ``pairs[i]``."""
        if len(errors) != len(pairs):
            raise ValueError(f"{len(pairs)} pairs but {len(errors)} error lists")
        drafts = [draft for _, draft in pairs]
        kept = Refinement(
            translations=list(drafts),
            refined=[False] * len(drafts),
            model=None,
            usage=Usage(),
            template_id=self.template_id,
        )
        to_send = [
            (index, flagged(segment_errors, min_severity))
            for index, segment_errors in enumerate(errors)
        ]
        to_send = [(index, found) for index, found in to_send if found]
        if not to_send:
            return kept

        system, user = self._prompt(
            [(pairs[i][0], pairs[i][1], found) for i, found in to_send],
            source=source,
            target=target,
            source_locale=source_locale,
            target_locale=target_locale,
            glossary=glossary,
            register=register,
            register_domain=register_domain,
        )
        try:
            completion = chat.complete(system, user)
        except Exception as exc:  # provider SDKs raise many types; the draft stands
            if is_rate_limit(exc):  # the caller retries (eval backoff); never a silent draft
                raise
            kept.warnings.append(REFINE_FAILED_WARNING.format(error=type(exc).__name__))
            return kept
        kept.model, kept.usage, kept.raw = completion.model, completion.usage, completion.text
        answers = parse_numbered_output(completion.text, len(to_send))
        if answers is None:
            kept.warnings.append(REFINE_NUMBERING_WARNING)
            return kept
        empty = 0
        for (index, _), answer in zip(to_send, answers, strict=True):
            if not answer.strip():
                empty += 1
                continue
            kept.translations[index] = answer
            kept.refined[index] = True
        if empty:
            kept.warnings.append(REFINE_EMPTY_WARNING.format(count=empty))
        return kept

    def _prompt(
        self,
        items: Sequence[tuple[str, str, Sequence[MqmError]]],
        *,
        source: LanguageProfile,
        target: LanguageProfile,
        source_locale: str,
        target_locale: str,
        glossary: Sequence[GlossaryTerm],
        register: RegisterOption | None,
        register_domain: str | None,
    ) -> tuple[str, str]:
        t = self._template
        optional: list[str] = []
        if glossary:
            optional.append(t.render("glossary", entries=glossary_entries(glossary)))
        if register:
            optional.append(
                t.render("register", instruction=register.instruction_for(register_domain))
            )
        names = {
            "source_name": source.name,
            "target_name": target.name,
            "source_locale": source_locale,
            "target_locale": target_locale,
        }
        user = t.render(
            "user",
            optional_sections="\n\n".join(optional),
            segments=format_flagged(items),
            **names,
        )
        return t.render("system", **names), user.strip()
