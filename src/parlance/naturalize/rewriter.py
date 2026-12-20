"""Naturalize rewrite (PAR-220): the target drafts rewritten to read natively. CONTRACT.

Agent A fills in the bodies; the signatures and models are fixed (the runner and the
eval depend on them).
"""

from collections.abc import Sequence
from importlib.resources.abc import Traversable

from pydantic import BaseModel, Field

from parlance.models import Usage
from parlance.pipeline.prompt_builder import PromptTemplate
from parlance.profiles import LanguageProfile, RegisterOption
from parlance.translators.base import ChatModel

TEMPLATE_NAME = "naturalize"
DEFAULT_VERSION = "v1"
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
        """
        raise NotImplementedError
