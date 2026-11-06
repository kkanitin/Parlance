"""Language-neutral text helpers that profiles build on."""

import re
import unicodedata

# Zero-width characters often pasted in from PDFs/Word; invisible but break matching.
_ZERO_WIDTH = dict.fromkeys(map(ord, "\u200b\u200c\u200d\u2060\ufeff"))
_SPACES = re.compile(r"\s+")


def base_normalize(text: str) -> str:
    """NFC, strip zero-width characters, collapse whitespace, casefold."""
    text = unicodedata.normalize("NFC", text).translate(_ZERO_WIDTH)
    return _SPACES.sub(" ", text).strip().casefold()
