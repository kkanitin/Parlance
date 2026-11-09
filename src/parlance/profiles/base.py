"""The LanguageProfile interface.

Every language is a plug-in implementing this protocol. The core pipeline only
ever talks to a profile obtained from `parlance.profiles.registry`, so adding a
language means adding one module, never an ``if lang == ...`` branch.
"""

import re
from collections.abc import Mapping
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
    sentence_separator: str  # joins translated sentences within a paragraph
    # Characters this language usually needs for the same content as English (English =
    # 1.0). Used to tell when an output is far longer than its source should need.
    relative_length: float
    # Word font slots (``w:rFonts`` attributes: ascii, hAnsi, eastAsia, cs) a translated
    # DOCX run gets so this language's script renders, e.g. Thai {"cs": "Tahoma"}. Empty
    # keeps the document's own fonts.
    docx_fonts: Mapping[str, str]
    # The script an OCR engine must recognise for this language ("thai", "latin"); the
    # engine maps it to a model (sources/ocr.py).
    ocr_script: str

    def split_sentences(self, text: str) -> list[str]:
        """Split one block of text into sentences (no empty strings)."""
        ...

    def tokenize(self, text: str) -> list[str]:
        """Split text into word tokens, dropping whitespace."""
        ...

    def normalize(self, text: str) -> str:
        """Canonical form used for matching (never shown to users)."""
        ...

    def term_pattern(self, normalized_term: str) -> re.Pattern[str]:
        """Regex that finds a normalized glossary term in normalized text.

        Encodes word boundaries and inflection, e.g. English "claim" also matches
        "claims", while Thai (no spaces between words) matches as a substring.
        """
        ...

    def register_options(self) -> list[RegisterOption]:
        """Registers this language supports as a translation target."""
        ...

    def format_date(self, value: date, locale: str) -> str:
        """Format a date the way a reader in `locale` expects."""
        ...

    def fix_ocr_text(self, text: str) -> str:
        """Repair OCR confusions this script is known for (identity when there are none)."""
        ...
