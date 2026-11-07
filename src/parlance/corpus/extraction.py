"""PDF to clean text lines, plus checks for text a PDF extractor garbled.

Thai PDFs often extract badly: legacy fonts map glyphs into the Private Use
Area (U+F700-U+F71F), and some producers drop the nikhahit of sara am so that
"กำกับ" comes out as "ก ากับ". A garbled reference would penalise correct
translations, so `extraction_problems` flags such text and the builder drops it.
The checks are about scripts, not languages: English text simply never trips them.
"""

import re
import unicodedata
from pathlib import Path

_DECOMPOSED_SARA_AM = "ํา"
_SARA_AM = "ำ"

# Thai vowels and marks that can only follow a consonant (never start a word).
_THAI_DEPENDENT = "ัาำิ-ฺๅ็-๎"
_DEPENDENT_AFTER_SPACE = re.compile(f"(?:^|\\s)[{_THAI_DEPENDENT}]")
_PRIVATE_USE = re.compile("[-]")
_THAI_CHAR = re.compile("[฀-๿]")


def clean_text(text: str) -> str:
    """NFC, precomposed sara am, ligatures (``ﬁ``) expanded, whitespace collapsed."""
    text = unicodedata.normalize("NFC", text).replace(_DECOMPOSED_SARA_AM, _SARA_AM)
    text = text.replace("ﬁ", "fi").replace("ﬂ", "fl")
    return " ".join(text.split())


def extraction_problems(text: str) -> list[str]:
    """Names of extraction defects found in ``text`` (empty list = looks clean)."""
    problems = []
    if _PRIVATE_USE.search(text):
        problems.append("private_use_glyphs")
    if "�" in text:
        problems.append("replacement_character")
    if _DEPENDENT_AFTER_SPACE.search(text):
        problems.append("detached_thai_vowel_or_mark")
    return problems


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


def pdf_lines(
    path: Path,
    pages: tuple[int, int] | None = None,
    min_font_size: float | None = None,
    text_colors: list[int] | None = None,
) -> list[str]:
    """Text lines of a PDF in reading order (PyMuPDF), pages concatenated.

    ``pages`` is a 1-based inclusive range. Spans smaller than ``min_font_size``
    or in a colour outside ``text_colors`` (sRGB ints as PyMuPDF reports them)
    are dropped; a line left empty disappears.
    """
    import pymupdf  # noqa: PLC0415

    lines: list[str] = []
    with pymupdf.open(path) as pdf:  # type: ignore[no-untyped-call]
        first, last = pages or (1, pdf.page_count)
        for page_number in range(first - 1, last):
            page = pdf[page_number]
            for block in page.get_text("dict")["blocks"]:
                for line in block.get("lines", []):
                    text = "".join(
                        span["text"]
                        for span in line["spans"]
                        if (min_font_size is None or span["size"] >= min_font_size)
                        and (text_colors is None or span["color"] in text_colors)
                    )
                    if text.strip():
                        text = unicodedata.normalize("NFC", text)
                        lines.append(text.replace(_DECOMPOSED_SARA_AM, _SARA_AM))
    return lines
