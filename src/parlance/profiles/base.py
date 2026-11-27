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

from parlance.profiles.facts import Fact


class RegisterOption(BaseModel, frozen=True):
    """A selectable tone/formality for output in this language.

    ``prompt_instruction`` is domain-neutral. A domain that needs its own wording
    (insurance: "as in insurance policy wording") gives the complete replacement
    text in ``domain_instructions`` (PAR-106); every other domain, and no domain,
    gets the neutral text.
    """

    id: str
    description: str
    prompt_instruction: str  # inserted verbatim into the prompt
    domain_instructions: dict[str, str] = {}

    def instruction_for(self, domain: str | None) -> str:
        """The instruction for ``domain``: its own wording, or the neutral default."""
        if domain is None:
            return self.prompt_instruction
        return self.domain_instructions.get(domain, self.prompt_instruction)


@runtime_checkable
class LanguageProfile(Protocol):
    """Language-specific text handling."""

    code: str  # ISO 639-1, e.g. "th"
    name: str  # English name, used in prompts, e.g. "Thai"
    native_name: str  # the language's name in itself, for language switchers, e.g. "ไทย"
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
    # Default speech-to-text model for audio in this language (a faster-whisper model
    # name, Hugging Face id or local CTranslate2 directory; PAR-89 chose them).
    # `Settings.speech_to_text_models` overrides it per language.
    speech_to_text_model: str
    # Most visible characters on one subtitle line (combining marks not counted).
    subtitle_line_length: int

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

    def line_breaks(self, text: str) -> list[int]:
        """Offsets into `text` where a subtitle line may break (word boundaries)."""
        ...

    def function_words(self) -> frozenset[str]:
        """Normalized closed-class words (articles, particles, conjunctions...).

        A term never starts or ends with one; glossary extraction drops n-grams that do.
        """
        ...

    def find_facts(self, text: str) -> list[Fact]:
        """Numbers, amounts, percentages, IDs and dates in ``text`` (PAR-158).

        Each profile describes how it writes them in a `FactRules` and calls
        `parlance.profiles.facts.find_facts`.
        """
        ...

    def find_references(self, text: str) -> list[Fact]:
        """Clause references and words kept as written, for translation scoring (PAR-191).

        Each profile describes them in its `FactRules` (`clause_patterns`, `kept_words`)
        and calls `parlance.profiles.facts.find_references`. Not part of `find_facts`.
        """
        ...

    def negations(self) -> tuple[re.Pattern[str], ...]:
        """Patterns for a negation in this language ("not", ไม่, 〜ない, không; PAR-191).

        The scoring negation gate fails a segment whose source has a negation and whose
        translation has none, so a pattern should not match words that only look
        negative (Japanese なければならない is "must"; Thai ไม่ว่า is "regardless").
        A pattern with named groups counts only the matches where one took part: ``neg``
        is a negation, ``weak`` a word that renders one without being one ("fails to",
        ไม่น้อยกว่า "at least"), counted only on the translation's side. Its other
        alternatives consume look-alikes so they cannot match.
        """
        ...

    def find_definitions(self, text: str) -> list[str]:
        """Terms that ``text`` defines in this language's legal style (PAR-172).

        Definitions clauses ("X" means …) and in-line definitions (referred to as "X"),
        as written, in order, each once. A clause that defines nothing (a repealed term)
        gives nothing. Each profile lists its patterns and calls
        `parlance.profiles.common.find_definitions`.
        """
        ...
