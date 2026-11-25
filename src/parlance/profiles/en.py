"""English language profile (rule-based; no external models)."""

import re
from collections.abc import Mapping
from datetime import date
from types import MappingProxyType

from parlance.profiles.base import RegisterOption
from parlance.profiles.common import base_normalize, space_breaks

# Abbreviations that end with a period but do not end a sentence.
_ABBREVIATIONS = ("e.g.", "i.e.", "etc.", "no.", "vs.", "mr.", "mrs.", "ms.", "dr.", "art.", "sec.")
# Group 1 keeps closing quotes/brackets with the sentence they end.
_SENTENCE_END = re.compile(r"(?<=[.!?])([\"')\]]*)\s+(?=[\"'(\[]?[A-Z0-9])")
_CONSONANT_Y = re.compile(r"(?<=[^aeiou])y$")
# Closed-class words a glossary term does not start or end with (glossary extraction,
# PAR-68). Normalized (casefolded). "no" and "other" are left out on purpose: they open
# terms ("no-claim bonus").
_FUNCTION_WORD_LIST = """
    a an the of to in on at by for with from as into onto upon within without under over
    and or but nor if than then so that which who whom whose what when where while
    this these those it its they their them he his she her we our you your i me my
    is are was were be been being am has have had do does did
    shall should may might must will would can could not
    any all each every such also only very per
    there here thereof hereof herein therein"""
_FUNCTION_WORDS = frozenset(_FUNCTION_WORD_LIST.split())
_TOKEN = re.compile(r"\w+(?:[-']\w+)*|[^\w\s]")

_REGISTERS = [
    RegisterOption(
        id="formal",
        description="Formal written English for official documents and letters.",
        prompt_instruction="Use formal, precise English.",
        domain_instructions={
            "insurance": "Use formal, precise English as in insurance policy wording.",
        },
    ),
    RegisterOption(
        id="plain",
        description="Plain English for customer emails.",
        prompt_instruction="Use plain, friendly English that a customer can easily understand.",
    ),
]

_MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)


class EnglishProfile:
    """English (en)."""

    code = "en"
    name = "English"
    native_name = "English"
    default_locale = "en-GB"
    default_register = "formal"
    sentence_separator = " "
    relative_length = 1.0  # the reference point
    docx_fonts: Mapping[str, str] = MappingProxyType({})  # the document's fonts cover Latin
    ocr_script = "latin"
    speech_to_text_model = "large-v3-turbo"  # OpenAI Whisper (MIT), PAR-89
    subtitle_line_length = 42  # common subtitle guideline

    def split_sentences(self, text: str) -> list[str]:
        sentences: list[str] = []
        buffer = ""
        last = 0
        for match in _SENTENCE_END.finditer(text):
            candidate = buffer + text[last : match.end(1)]
            gap = text[match.end(1) : match.end()]
            last = match.end()
            if candidate.rstrip().lower().endswith(_ABBREVIATIONS):
                buffer = candidate + gap
                continue
            sentences.append(candidate)
            buffer = ""
        sentences.append(buffer + text[last:])
        return [s.strip() for s in sentences if s.strip()]

    def tokenize(self, text: str) -> list[str]:
        return _TOKEN.findall(text)

    def normalize(self, text: str) -> str:
        return base_normalize(text)

    def term_pattern(self, normalized_term: str) -> re.Pattern[str]:
        # Whole words only; allow a regular plural on the last word
        # (claim/claims, policy/policies) and space-or-hyphen between words.
        words = [re.escape(w) for w in re.split(r"[\s-]+", normalized_term) if w]
        last = words[-1]
        if _CONSONANT_Y.search(last):
            last = last[:-1] + "(?:y|ies)"
        else:
            last += "(?:s|es)?"
        body = r"[\s-]+".join([*words[:-1], last])
        return re.compile(rf"(?<!\w){body}(?!\w)")

    def register_options(self) -> list[RegisterOption]:
        return list(_REGISTERS)

    def format_date(self, value: date, locale: str) -> str:
        month = _MONTHS[value.month - 1]
        if locale == "en-US":
            return f"{month} {value.day}, {value.year}"
        return f"{value.day} {month} {value.year}"

    def fix_ocr_text(self, text: str) -> str:
        return text

    def line_breaks(self, text: str) -> list[int]:
        return space_breaks(text)

    def function_words(self) -> frozenset[str]:
        return _FUNCTION_WORDS
