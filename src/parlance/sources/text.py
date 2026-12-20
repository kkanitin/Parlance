"""Clean extracted text and join wrapped lines into running text.

Shared by the OCR layout (`sources.ocr`) and the public test-set builder
(`corpus.alignment`, on lines from `corpus.extraction.pdf_lines`). Thai PDFs and OCR keep
a decomposed sara am and break lines inside words, so both need the same repair.
"""

import re
import unicodedata

_DECOMPOSED_SARA_AM = "ํา"
_SARA_AM = "ำ"
_THAI_CHAR = re.compile("[฀-๿]")


def clean_text(text: str) -> str:
    """NFC, precomposed sara am, ligatures (``ﬁ``) expanded, whitespace collapsed."""
    text = unicodedata.normalize("NFC", text).replace(_DECOMPOSED_SARA_AM, _SARA_AM)
    text = text.replace("ﬁ", "fi").replace("ﬂ", "fl")
    return " ".join(text.split())


def join_lines(lines: list[str]) -> str:
    """Join wrapped PDF lines into running text.

    A line break becomes a space, except inside Thai script (Thai has no spaces
    between words, so a wrapped line continues the word) and after a hyphen.
    A trailing space on the previous line, which Thai PDFs keep for real
    breaks, is preserved.
    """
    out = ""
    for raw in lines:
        line = raw.rstrip("\n")
        if not line.strip():
            continue
        if not out:
            out = line
            continue
        already_spaced = out[-1].isspace() or line[0].isspace()
        continues_word = out.endswith("-") or bool(
            _THAI_CHAR.match(out[-1]) and _THAI_CHAR.match(line[0])
        )
        out += line if already_spaced or continues_word else " " + line
    return clean_text(out)
