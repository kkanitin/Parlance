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
from dataclasses import dataclass
from importlib.resources.abc import Traversable
from string import Template

from pydantic import BaseModel

from parlance.models import DefinedTerm, GlossaryTerm, Segment, TranslationMemoryMatch
from parlance.profiles import LanguageProfile, RegisterOption

_SECTION = re.compile(r"^<!-- section: (\w+) -->\s*$", re.MULTILINE)
_NUMBERED_LINE = re.compile(r"^\s*\[(\d+)\]\s?(.*)$")
_CODE_FENCE = re.compile(r"^\s*```[\w-]*\s*$")
REQUIRED_SECTIONS = ("system", "user")
OPTIONAL_SECTIONS = ("domain", "glossary", "register", "context", "memory")
# translate.v2 (PAR-173): the stable per-document part goes first, in the system message.
DOCUMENT_TEMPLATE_VERSION = "v2"
# Each side of the window (preceding source, preceding target, following source) is cut
# to this many characters, nearest text kept, as document translation cuts `context_before`.
MAX_WINDOW_CHARS = 600
# The genre section of the translate prompt (PAR-235), a file of its own: adding it to the
# translate templates would change their ids, and so every earlier run's prompt.
GENRE_TEMPLATE_FILE = "genre_conventions.v1.md"
GENRE_SECTIONS = ("genre", "set_phrases", "examples")


class PromptTemplateError(ValueError):
    """Template file is missing or malformed."""


class BuiltPrompt(BaseModel):
    """A ready-to-send prompt plus the id of the template that produced it."""

    system: str
    user: str
    template_id: str


@dataclass(frozen=True)
class DocumentWindow:
    """Neighbouring text for the `window` feature; preceding lists end nearest the item."""

    preceding_source: Sequence[str] = ()
    preceding_target: Sequence[str] = ()
    following_source: Sequence[str] = ()

    def __bool__(self) -> bool:
        return any(t.strip() for t in (*self.preceding_source, *self.following_source))


@dataclass(frozen=True)
class GenreText:
    """A genre's native conventions, as the prompts show them (PAR-235)."""

    genre: str  # as a reader would say it, e.g. "general prose"
    set_phrases: str = ""  # rendered lines; empty = the genre has none
    examples: tuple[str, ...] = ()  # native excerpts, best first

    @property
    def joined_examples(self) -> str:
        """The excerpts as one block, a blank line between two."""
        return "\n\n".join(self.examples)


class PromptTemplate:
    """Parsed template file."""

    def __init__(self, path: Traversable, required: Sequence[str] = REQUIRED_SECTIONS) -> None:
        if not path.is_file():
            raise PromptTemplateError(f"Prompt template not found: {path}")
        raw = path.read_text(encoding="utf-8")
        parts = _SECTION.split(raw)
        # parts = [header, name1, body1, name2, body2, ...]
        self.sections = {
            name: body.strip() for name, body in zip(parts[1::2], parts[2::2], strict=True)
        }
        missing = [s for s in required if s not in self.sections]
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
        self,
        prompts_dir: Traversable,
        name: str = "translate",
        version: str = "v1",
        document_version: str = DOCUMENT_TEMPLATE_VERSION,
    ) -> None:
        """``document_version`` picks the document-ordered template (`v2`, or `v3` from
        tuning round 3, PAR-208); it must have v2's sections and placeholders."""
        self.prompts_dir = prompts_dir  # other templates (summary, defined terms) live here
        self.template = PromptTemplate(prompts_dir / f"{name}.{version}.md")
        self._document_path = prompts_dir / f"{name}.{document_version}.md"
        self._document_template: PromptTemplate | None = None
        self._genre_template: PromptTemplate | None = None

    @property
    def document_template(self) -> PromptTemplate:
        """`translate.v2` (or ``document_version``), loaded on first use (a prompts dir
        without it still builds v1)."""
        if self._document_template is None:
            self._document_template = PromptTemplate(self._document_path)
        return self._document_template

    @property
    def genre_template(self) -> PromptTemplate:
        """The genre section's template, loaded on first use (as `document_template`)."""
        if self._genre_template is None:
            self._genre_template = PromptTemplate(
                self.prompts_dir / GENRE_TEMPLATE_FILE, GENRE_SECTIONS
            )
        return self._genre_template

    def template_id(self, *, document_template: bool, genre: bool) -> str:
        """The id of the prompt built with these parts: ``translate.v3@…``, and
        ``translate.v3@…+genre_conventions.v1@…`` with the genre section."""
        base = self.document_template if document_template else self.template
        return (
            f"{base.template_id}+{self.genre_template.template_id}" if genre else base.template_id
        )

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
        document_template: bool = False,
        summary: str | None = None,
        defined_terms: Sequence[DefinedTerm] | None = None,
        window: DocumentWindow | None = None,
        genre: GenreText | None = None,
    ) -> BuiltPrompt:
        """Render the prompt for one batch of segments.

        ``register_domain`` picks the register's wording (``RegisterOption.instruction_for``)
        and is separate from ``domain``, which only switches the domain section on: a
        request without the domain feature still gets its domain's register wording.

        ``document_template`` renders `translate.v2` (PAR-173), the only template with
        ``summary``, ``defined_terms`` and ``window`` sections; a non-empty ``window``
        replaces ``context_before``.

        ``genre`` adds the genre section (PAR-235) to either template, after the register.
        """
        if document_template:
            return self._build_document(
                segments,
                source,
                target,
                source_locale,
                target_locale,
                domain=domain,
                glossary=glossary,
                register=register.instruction_for(register_domain) if register else None,
                context_before=context_before,
                memory=memory,
                summary=summary,
                defined_terms=defined_terms,
                window=window,
                genre=genre,
            )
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
        if genre:
            optional.append(self._genre_section(genre, target))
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
            template_id=self.template_id(document_template=False, genre=genre is not None),
        )

    def _genre_section(self, genre: GenreText, target: LanguageProfile) -> str:
        t = self.genre_template
        parts = [t.render("genre", genre=genre.genre, target_name=target.name)]
        if genre.set_phrases:
            parts.append(
                t.render("set_phrases", set_phrases=genre.set_phrases, target_name=target.name)
            )
        if genre.examples:
            parts.append(
                t.render("examples", examples=genre.joined_examples, target_name=target.name)
            )
        return "\n\n".join(parts)

    def _build_document(
        self,
        segments: list[Segment],
        source: LanguageProfile,
        target: LanguageProfile,
        source_locale: str,
        target_locale: str,
        *,
        domain: str | None,
        glossary: list[GlossaryTerm] | None,
        register: str | None,
        context_before: str | None,
        memory: list[TranslationMemoryMatch] | None,
        summary: str | None,
        defined_terms: Sequence[DefinedTerm] | None,
        window: DocumentWindow | None,
        genre: GenreText | None,
    ) -> BuiltPrompt:
        t = self.document_template
        stable: list[str] = []
        if domain:
            stable.append(t.render("domain", domain=domain))
        if register:
            stable.append(t.render("register", instruction=register))
        if genre:
            stable.append(self._genre_section(genre, target))
        if summary and summary.strip():
            stable.append(t.render("summary", summary=summary.strip()))
        if defined_terms:
            stable.append(t.render("defined_terms", entries=defined_term_entries(defined_terms)))
        item: list[str] = []
        if glossary:
            item.append(t.render("glossary", entries=glossary_entries(glossary)))
        if memory:
            item.append(t.render("memory", examples=_memory_examples(memory)))
        if window:
            item.append(t.render("window", window=format_window(window)))
        elif context_before and context_before.strip():
            item.append(t.render("context", context=context_before.strip()))
        names = {
            "source_name": source.name,
            "target_name": target.name,
            "source_locale": source_locale,
            "target_locale": target_locale,
        }
        system = t.render("system", document_sections="\n\n".join(stable), **names)
        user = t.render(
            "user",
            item_sections="\n\n".join(item),
            segments=format_segments(segments),
            **names,
        )
        return BuiltPrompt(
            system=system.strip(),
            user=user.strip(),
            template_id=self.template_id(document_template=True, genre=genre is not None),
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


def defined_term_entries(terms: Sequence[DefinedTerm]) -> str:
    """One "- source → target" line per defined term."""
    return "\n".join(f"- {term.source_term} → {term.target_term}" for term in terms)


def _joined(texts: Sequence[str]) -> str:
    return "\n".join(" ".join(t.split()) for t in texts if t.strip())


def _tail(texts: Sequence[str], limit: int) -> str:
    """``texts`` joined by newlines, keeping the last ``limit`` characters (nearest text)."""
    joined = _joined(texts)
    return joined if len(joined) <= limit else joined[-limit:].lstrip()


def _head(texts: Sequence[str], limit: int) -> str:
    """``texts`` joined by newlines, keeping the first ``limit`` characters (nearest text)."""
    joined = _joined(texts)
    return joined if len(joined) <= limit else joined[:limit].rstrip()


def format_window(window: DocumentWindow, limit: int = MAX_WINDOW_CHARS) -> str:
    """The `window` section's body: text before, its translation so far, and text after."""
    parts: list[str] = []
    for label, text in (
        ("Before:", _tail(window.preceding_source, limit)),
        ("Your translation of the text before:", _tail(window.preceding_target, limit)),
        ("After:", _head(window.following_source, limit)),
    ):
        if text:
            parts.append(f"{label}\n<<<\n{text}\n>>>")
    return "\n".join(parts)


def _memory_examples(matches: list[TranslationMemoryMatch]) -> str:
    return "\n".join(f"- {m.source_text}\n  → {m.target_text}" for m in matches)


def format_segments(segments: list[Segment]) -> str:
    """Number segments 1..n, one per line (newlines inside a segment are flattened)."""
    return "\n".join(f"[{i}] {' '.join(s.text.split())}" for i, s in enumerate(segments, 1))


def parse_numbered_output(output: str, expected: int, *, strict: bool = False) -> list[str] | None:
    """Split "[n] text" lines back into ``expected`` translations.

    Returns None if the model did not keep the numbering, so the caller can fall
    back to the raw output instead of silently misaligning segments. An unnumbered line
    after a numbered one continues that segment (the model wrapped it over two lines);
    with ``strict`` it returns None instead, for callers that send one line per segment
    and must not take a trailing remark as part of the last one.
    """
    found: dict[int, list[str]] = {}
    current: int | None = None
    for line in output.strip().splitlines():
        match = _NUMBERED_LINE.match(line)
        if match:
            current = int(match.group(1))
            found[current] = [match.group(2).strip()]
        elif current is not None and line.strip():
            if strict:
                if _CODE_FENCE.match(line):
                    continue  # the model wrapped its list in a code block
                return None
            found[current].append(line.strip())  # model wrapped a segment over two lines
    if sorted(found) != list(range(1, expected + 1)):
        return None
    return [" ".join(found[i]) for i in range(1, expected + 1)]
