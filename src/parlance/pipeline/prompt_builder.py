"""Build translation prompts from versioned templates in ``parlance/prompts/``.

Templates are markdown files named ``<name>.<version>.md`` and split into
sections by ``<!-- section: x -->`` markers. Text before the first marker is a
human-readable header and is ignored. The template id recorded with every result
is ``<name>.<version>@<sha256[:8]>``, so an edited-but-not-bumped template is
still distinguishable in eval runs.
"""

import hashlib
import re
from collections.abc import Sequence
from importlib.resources.abc import Traversable
from string import Template

from pydantic import BaseModel

from parlance.models import GlossaryTerm, Segment, TranslationMemoryMatch
from parlance.profiles import LanguageProfile, RegisterOption

_SECTION = re.compile(r"^<!-- section: (\w+) -->\s*$", re.MULTILINE)
_NUMBERED_LINE = re.compile(r"^\s*\[(\d+)\]\s?(.*)$")
REQUIRED_SECTIONS = ("system", "user")
OPTIONAL_SECTIONS = ("domain", "glossary", "register", "context", "memory")


class PromptTemplateError(ValueError):
    """Template file is missing or malformed."""


class BuiltPrompt(BaseModel):
    """A ready-to-send prompt plus the id of the template that produced it."""

    system: str
    user: str
    template_id: str


class PromptTemplate:
    """Parsed template file."""

    def __init__(self, path: Traversable) -> None:
        if not path.is_file():
            raise PromptTemplateError(f"Prompt template not found: {path}")
        raw = path.read_text(encoding="utf-8")
        parts = _SECTION.split(raw)
        # parts = [header, name1, body1, name2, body2, ...]
        self.sections = {
            name: body.strip() for name, body in zip(parts[1::2], parts[2::2], strict=True)
        }
        missing = [s for s in REQUIRED_SECTIONS if s not in self.sections]
        if missing:
            raise PromptTemplateError(f"{path.name}: missing sections {missing}")
        stem = path.name.removesuffix(".md")
        self.template_id = f"{stem}@{hashlib.sha256(raw.encode()).hexdigest()[:8]}"

    def render(self, section: str, **values: str) -> str:
        """Substitute placeholders; a missing placeholder value is an error."""
        try:
            return Template(self.sections[section]).substitute(values)
        except KeyError as exc:
            raise PromptTemplateError(f"Section {section!r}: no value for {exc}") from exc


class PromptBuilder:
    """Assembles system/user messages. Optional parts are included only when given."""

    def __init__(
        self, prompts_dir: Traversable, name: str = "translate", version: str = "v1"
    ) -> None:
        self.template = PromptTemplate(prompts_dir / f"{name}.{version}.md")

    def build(
        self,
        segments: list[Segment],
        source: LanguageProfile,
        target: LanguageProfile,
        source_locale: str,
        target_locale: str,
        *,
        domain: str | None = None,
        glossary: list[GlossaryTerm] | None = None,
        register: RegisterOption | None = None,
        register_domain: str | None = None,
        context_before: str | None = None,
        memory: list[TranslationMemoryMatch] | None = None,
    ) -> BuiltPrompt:
        """Render the prompt for one batch of segments.

        ``register_domain`` picks the register's wording (``RegisterOption.instruction_for``)
        and is separate from ``domain``, which only switches the domain section on: a
        request without the domain feature still gets its domain's register wording.
        """
        t = self.template
        optional: list[str] = []
        if domain:
            optional.append(t.render("domain", domain=domain))
        if glossary:
            optional.append(t.render("glossary", entries=glossary_entries(glossary)))
        if register:
            optional.append(
                t.render("register", instruction=register.instruction_for(register_domain))
            )
        if context_before and context_before.strip():
            optional.append(t.render("context", context=context_before.strip()))
        if memory:
            optional.append(t.render("memory", examples=_memory_examples(memory)))

        names = {
            "source_name": source.name,
            "target_name": target.name,
            "source_locale": source_locale,
            "target_locale": target_locale,
        }
        user = t.render(
            "user",
            optional_sections="\n\n".join(optional),
            segments=format_segments(segments),
            **names,
        )
        return BuiltPrompt(
            system=t.render("system", **names),
            user=user.strip(),
            template_id=t.template_id,
        )


def glossary_entries(terms: Sequence[GlossaryTerm]) -> str:
    """One "- source → target (forbidden: ...)" line per term, as the prompts list them."""
    lines = []
    for term in terms:
        line = f"- {term.source_term} → {term.target_term}"
        if term.forbidden_variants:
            line += f" (forbidden: {', '.join(term.forbidden_variants)})"
        lines.append(line)
    return "\n".join(lines)


def _memory_examples(matches: list[TranslationMemoryMatch]) -> str:
    return "\n".join(f"- {m.source_text}\n  → {m.target_text}" for m in matches)


def format_segments(segments: list[Segment]) -> str:
    """Number segments 1..n, one per line (newlines inside a segment are flattened)."""
    return "\n".join(f"[{i}] {' '.join(s.text.split())}" for i, s in enumerate(segments, 1))


def parse_numbered_output(output: str, expected: int) -> list[str] | None:
    """Split "[n] text" lines back into ``expected`` translations.

    Returns None if the model did not keep the numbering, so the caller can fall
    back to the raw output instead of silently misaligning segments.
    """
    found: dict[int, list[str]] = {}
    current: int | None = None
    for line in output.strip().splitlines():
        match = _NUMBERED_LINE.match(line)
        if match:
            current = int(match.group(1))
            found[current] = [match.group(2).strip()]
        elif current is not None and line.strip():
            found[current].append(line.strip())  # model wrapped a segment over two lines
    if sorted(found) != list(range(1, expected + 1)):
        return None
    return [" ".join(found[i]) for i in range(1, expected + 1)]
