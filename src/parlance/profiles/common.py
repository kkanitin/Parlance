"""Language-neutral text helpers that profiles build on."""

import re
import unicodedata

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
