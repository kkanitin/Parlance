"""Naturalize rewrite (PAR-220): the target drafts rewritten to read natively."""

import re
from collections.abc import Sequence
from importlib.resources.abc import Traversable

from pydantic import BaseModel, Field

from parlance.models import Usage
from parlance.profiles import LanguageProfile, RegisterOption
from parlance.prompt_template import GenreText, PromptTemplate, parse_numbered_output
from parlance.refine.critic import flatten
from parlance.translators.base import ChatModel, is_rate_limit

TEMPLATE_NAME = "naturalize"
DEFAULT_VERSION = "v2"  # v1 has no examples section (PAR-219)
GENRE_VERSION = "v3"  # the prompt for a genre's own conventions (PAR-235, `genre_rewrite`)
# The document's earlier target segments shown as context: the last few, nearest kept.
MAX_PRECEDING_SEGMENTS = 3
NATURALIZE_FAILED_WARNING = "naturalize failed ({error}); kept the draft"
NATURALIZE_NUMBERING_WARNING = "naturalize answer lost the segment numbering; kept the draft"
NATURALIZE_EMPTY_WARNING = (
    "naturalize returned {count} empty or merged segment(s); kept every draft"
)

# An answer that is a note about the text, not a text: "(unchanged)", "No change needed."
_UNCHANGED = re.compile(
    r"(unchanged|no changes?( (needed|required|made))?|same( as (before|above|the draft))?"
    r"|keep( as is)?|kept|as is|ok|n/?a|none)",
    re.IGNORECASE,
)
# ... or one saying it was folded into another segment: every draft is kept, since the
# segment it went into now carries text that belongs to this one.
_MERGED = re.compile(
    r"(merged|combined|joined|moved)( (with|into|to|in)\b[^.]{0,40})?"
    r"|see (above|\[?\d+\]?)"
    r"|(included|covered) (in|with|by) (\[?\d+\]?|(the )?(previous|next|above)\b[^.]{0,30})",
    re.IGNORECASE,
)
_MARKER_EDGES = "()[]{}<>*_\"'`.:;!-–— \u200b\u200c\u200d\ufeff"


class Rewrite(BaseModel):
    """The model's rewrite, one entry per draft sent."""

    texts: list[str]  # the rewrite, or the draft unchanged
    rewritten: list[bool]  # True where the model returned text that differs from the draft
    model: str | None  # None when nothing was sent
    usage: Usage
    template_id: str
    raw: str | None = None  # the answer before parsing; None when nothing was sent
    warnings: list[str] = Field(default_factory=list)


class Rewriter:
    """Rewrites target drafts with the translator's own chat model and a versioned prompt."""

    def __init__(self, prompts_dir: Traversable, version: str = DEFAULT_VERSION) -> None:
        self._template = PromptTemplate(prompts_dir / f"{TEMPLATE_NAME}.{version}.md")
        self._genre_path = prompts_dir / f"{TEMPLATE_NAME}.{GENRE_VERSION}.md"
        self._genre_template: PromptTemplate | None = None

    @property
    def template_id(self) -> str:
        return self._template.template_id

    @property
    def genre_template_id(self) -> str:
        """The id of the prompt used with a genre's conventions (``conventions``)."""
        return self._template_for(genre=True).template_id

    def _template_for(self, *, genre: bool) -> PromptTemplate:
        """`naturalize.v3` with a genre's conventions, loaded on first use: a prompts folder
        without it still rewrites with the default version."""
        if not genre:
            return self._template
        if self._genre_template is None:
            self._genre_template = PromptTemplate(self._genre_path)
        return self._genre_template

    def rewrite(
        self,
        chat: ChatModel,
        drafts: Sequence[str],
        target: LanguageProfile,
        *,
        target_locale: str,
        genre: str | None = None,
        register: RegisterOption | None = None,
        register_domain: str | None = None,
        preceding: Sequence[str] = (),
        pack: str | None = None,
        native_example: str | None = None,
        conventions: GenreText | None = None,
    ) -> Rewrite:
        """Rewrite every draft in one call, numbered 1..n.

        ``genre``: what the text is (the document summary, the named genre or the domain);
        None = not said.
        ``preceding``: the document's earlier target segments, shown as context only.
        ``pack``: a language's translationese patterns, rendered (PAR-219,
        `profiles.translationese`); None = the general categories only.
        ``native_example``: a short text written natively in the genre, for tone; None = none.
        ``conventions``: the genre's own conventions (PAR-235): `naturalize.v3`, where its set
        phrases replace the general list of signs and its excerpts replace ``native_example``.
        A rate limit is raised; any other failure, broken numbering (including a line
        outside the numbering) or an empty or "merged" answer keeps every draft with a
        warning. An answer that only says the text is unchanged keeps that draft. Nothing
        sent (no drafts) makes no call.

        Blank drafts are not sent and stay as they are (there is nothing to rewrite), so
        drafts that are all blank make no call either. A draft is shown flattened
        (`refine.critic.flatten`), one line per text; an answer that differs from it only in
        whitespace is not a rewrite and keeps the draft byte for byte, line breaks and all.
        """
        kept = Rewrite(
            texts=list(drafts),
            rewritten=[False] * len(drafts),
            model=None,
            usage=Usage(),
            template_id=self._template_for(genre=conventions is not None).template_id,
        )
        to_send = [index for index, draft in enumerate(drafts) if draft.strip()]
        if not to_send:
            return kept

        system, user = self._prompt(
            [drafts[index] for index in to_send],
            target=target,
            target_locale=target_locale,
            genre=genre,
            register=register,
            register_domain=register_domain,
            preceding=preceding,
            pack=pack,
            native_example=native_example,
            conventions=conventions,
        )
        try:
            completion = chat.complete(system, user)
        except Exception as exc:  # provider SDKs raise many types; the draft stands
            if is_rate_limit(exc):  # the caller retries (eval backoff); never a silent draft
                raise
            # The type name only: an exception message can quote the text.
            kept.warnings.append(NATURALIZE_FAILED_WARNING.format(error=type(exc).__name__))
            return kept
        kept.model, kept.usage, kept.raw = completion.model, completion.usage, completion.text
        # Strict: one line per draft, so a remark after the list is not part of the last.
        answers = parse_numbered_output(completion.text, len(to_send), strict=True)
        if answers is None:
            kept.warnings.append(NATURALIZE_NUMBERING_WARNING)
            return kept
        changes: dict[int, str] = {}
        missing = 0
        for index, answer in zip(to_send, answers, strict=True):
            draft = drafts[index]
            if flatten(answer) == flatten(draft) or _is_unchanged(answer):
                continue  # unchanged: the draft string stands, byte for byte
            # Empty: no text, or no letter or digit where the draft had one ("♪" may
            # come back as "♪"; that is unchanged above, not empty). Or "merged".
            empty = not answer.strip() or (_is_empty(answer) and not _is_empty(draft))
            if empty or _is_merged(answer):
                missing += 1
            else:
                changes[index] = answer.strip()
        if missing:
            # An empty or "merged" answer usually means its text moved into a neighbour,
            # which would then say it twice: keep every draft of this call.
            kept.warnings.append(NATURALIZE_EMPTY_WARNING.format(count=missing))
            return kept
        for index, text in changes.items():
            kept.texts[index] = text
            kept.rewritten[index] = True
        return kept

    def _prompt(
        self,
        drafts: Sequence[str],
        *,
        target: LanguageProfile,
        target_locale: str,
        genre: str | None,
        register: RegisterOption | None,
        register_domain: str | None,
        preceding: Sequence[str],
        pack: str | None,
        native_example: str | None,
        conventions: GenreText | None,
    ) -> tuple[str, str]:
        """The (system, user) messages. The system message depends only on the document
        (language, genre, register, pack, native text), so it is identical for every call
        of one document and can be cached; the context and the texts go in the user message."""
        t = self._template_for(genre=conventions is not None)
        names = {"target_name": target.name, "target_locale": target_locale}
        if conventions is None:
            system = [t.render("system", **names)]
        else:
            native_example = conventions.joined_examples
            signs = (
                t.render("set_phrases", set_phrases=conventions.set_phrases, **names)
                if conventions.set_phrases
                else t.render("signs", **names)
            )
            system = [t.render("system", signs=signs, **names)]
        if genre and genre.strip():
            system.append(t.render("genre", genre=genre.strip()))
        if register:
            system.append(
                t.render("register", instruction=register.instruction_for(register_domain))
            )
        if pack and pack.strip():
            system.append(t.render("pack", pack=pack.strip(), **names))
        if native_example and native_example.strip():
            system.append(t.render("examples", examples=native_example.strip(), **names))
        optional: list[str] = []
        context = [flatten(text) for text in preceding if text.strip()]
        if context:
            optional.append(
                t.render("context", context="\n".join(context[-MAX_PRECEDING_SEGMENTS:]))
            )
        user = t.render(
            "user",
            optional_sections="\n\n".join(optional),
            segments=format_drafts(drafts),
            **names,
        )
        return "\n\n".join(system), user.strip()


def format_drafts(drafts: Sequence[str]) -> str:
    """Number the drafts 1..n, one line each (line breaks flattened, as the critic sees)."""
    return "\n".join(f"[{n}] {flatten(draft)}" for n, draft in enumerate(drafts, 1))


def _bare(answer: str) -> str:
    """``answer`` without the brackets, quotes, markup and punctuation around a note."""
    return answer.strip(_MARKER_EDGES)


def _is_empty(answer: str) -> bool:
    """No letter or digit at all: blank, "...", "-", a zero-width space."""
    return not any(character.isalnum() for character in answer)


def _is_unchanged(answer: str) -> bool:
    return _UNCHANGED.fullmatch(_bare(answer)) is not None


def _is_merged(answer: str) -> bool:
    return _MERGED.fullmatch(_bare(answer)) is not None
