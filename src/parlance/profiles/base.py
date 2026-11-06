"""The LanguageProfile interface.

Every language is a plug-in implementing this protocol. The core pipeline only
ever talks to a profile obtained from `parlance.profiles.registry`, so adding a
language means adding one module, never an ``if lang == ...`` branch.
"""

from datetime import date
from typing import Protocol, runtime_checkable

from pydantic import BaseModel


class RegisterOption(BaseModel, frozen=True):
    """A selectable tone/formality for output in this language."""

    id: str
    description: str
    prompt_instruction: str  # inserted verbatim into the prompt


@runtime_checkable
class LanguageProfile(Protocol):
    """Language-specific text handling."""

    code: str  # ISO 639-1, e.g. "th"
    name: str  # English name, used in prompts, e.g. "Thai"
    default_locale: str  # BCP-47, e.g. "th-TH"
    default_register: str  # id of one of register_options()

    def split_sentences(self, text: str) -> list[str]:
        """Split one block of text into sentences (no empty strings)."""
        ...

    def tokenize(self, text: str) -> list[str]:
        """Split text into word tokens, dropping whitespace."""
        ...

    def normalize(self, text: str) -> str:
        """Canonical form used for matching (never shown to users)."""
        ...

    def register_options(self) -> list[RegisterOption]:
        """Registers this language supports as a translation target."""
        ...

    def format_date(self, value: date, locale: str) -> str:
        """Format a date the way a reader in `locale` expects."""
        ...
