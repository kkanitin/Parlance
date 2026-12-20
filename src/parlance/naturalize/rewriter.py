"""Naturalize rewrite (PAR-220): the target drafts rewritten to read natively. CONTRACT.

Agent A fills in the bodies; the signatures and models are fixed (the runner and the
eval depend on them).
"""

from collections.abc import Sequence
from importlib.resources.abc import Traversable

from pydantic import BaseModel, Field

from parlance.models import Usage
from parlance.pipeline.prompt_builder import PromptTemplate, parse_numbered_output
from parlance.profiles import LanguageProfile, RegisterOption
from parlance.refine.critic import flatten
from parlance.translators.base import ChatModel, is_rate_limit

TEMPLATE_NAME = "naturalize"
DEFAULT_VERSION = "v1"
# The document's earlier target segments shown as context: the last few, nearest kept.
MAX_PRECEDING_SEGMENTS = 3
NATURALIZE_FAILED_WARNING = "naturalize failed ({error}); kept the draft"
NATURALIZE_NUMBERING_WARNING = "naturalize answer lost the segment numbering; kept the draft"
NATURALIZE_EMPTY_WARNING = "naturalize returned {count} empty segment(s); kept their draft"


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

    @property
    def template_id(self) -> str:
        return self._template.template_id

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
    ) -> Rewrite:
        """Rewrite every draft in one call, numbered 1..n.

        ``genre``: what the text is (the document summary or the domain); None = not said.
        ``preceding``: the document's earlier target segments, shown as context only.
        ``pack``: a language's translationese pack (PAR-219); None = general categories only.
        A rate limit is raised; any other failure, broken numbering or an empty answer keeps
        the draft with a warning. Nothing sent (no drafts) makes no call.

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
            template_id=self.template_id,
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
        answers = parse_numbered_output(completion.text, len(to_send))
        if answers is None:
            kept.warnings.append(NATURALIZE_NUMBERING_WARNING)
            return kept
        empty = 0
        for index, answer in zip(to_send, answers, strict=True):
            if not answer.strip():
                empty += 1
                continue
            if flatten(answer) == flatten(drafts[index]):
                continue  # unchanged: the draft string stands, byte for byte
            kept.texts[index] = answer.strip()
            kept.rewritten[index] = True
        if empty:
            kept.warnings.append(NATURALIZE_EMPTY_WARNING.format(count=empty))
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
    ) -> tuple[str, str]:
        """The (system, user) messages. The system message depends only on the document
        (language, genre, register, pack), so it is identical for every call of one
        document and can be cached; the context and the texts go in the user message."""
        t = self._template
        names = {"target_name": target.name, "target_locale": target_locale}
        system = [t.render("system", **names)]
        if genre and genre.strip():
            system.append(t.render("genre", genre=genre.strip()))
        if register:
            system.append(
                t.render("register", instruction=register.instruction_for(register_domain))
            )
        if pack and pack.strip():
            system.append(t.render("pack", pack=pack.strip()))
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
