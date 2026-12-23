"""Language-neutral text helpers that profiles build on."""

import re
import unicodedata
from collections.abc import Sequence

# Zero-width characters often pasted in from PDFs/Word; invisible but break matching.
_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff"))
_SPACES = re.compile(r"\s+")


def display_text(text: str) -> str:
    """NFC, strip zero-width characters, collapse whitespace: `base_normalize` minus casefold.

    For showing text with offsets that line up with its normalized form (term highlights).
    """
    text = unicodedata.normalize("NFC", text).translate(_ZERO_WIDTH)
    return _SPACES.sub(" ", text).strip()


def base_normalize(text: str) -> str:
    """NFC, strip zero-width characters, collapse whitespace, casefold."""
    return display_text(text).casefold()


def fold_digits(text: str) -> str:
    """Every script's decimal digits as ASCII, one for one, so offsets still line up."""
    return "".join(str(unicodedata.decimal(c)) if c.isdecimal() else c for c in text)


def space_breaks(text: str) -> list[int]:
    """Line-break offsets at each run of whitespace (start and end of the run)."""
    offsets: list[int] = []
    for match in _SPACES.finditer(text):
        offsets.extend((match.start(), match.end()))
    return [o for o in dict.fromkeys(offsets) if 0 < o < len(text)]


# A defined term longer than this is a sentence caught between two quote marks, not a term.
MAX_DEFINED_TERM_CHARS = 80


def find_definitions(text: str, patterns: Sequence[re.Pattern[str]]) -> list[str]:
    """Terms ``text`` defines, in order of first appearance, each once (PAR-172).

    Each pattern captures the term in a group named ``term``. Matches are de-duplicated
    on `base_normalize` but returned as written (`display_text`), so the target side can
    quote them. Empty or overlong captures are skipped.
    """
    found: list[tuple[int, str]] = []
    for pattern in patterns:
        found.extend((m.start("term"), m.group("term")) for m in pattern.finditer(text))
    terms: dict[str, str] = {}
    for _, term in sorted(found):
        shown = display_text(term).strip(" ,;:")
        if shown and len(shown) <= MAX_DEFINED_TERM_CHARS:
            terms.setdefault(base_normalize(shown), shown)
    return list(terms.values())
