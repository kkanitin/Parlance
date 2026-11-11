"""Write translations back into the original DOCX (PAR-81).

The output is the original file with each translated block's paragraph text
replaced, found through the block's locator (`sources/docx_source.py`). Everything
else is the original's: paragraph and table styles, numbering and list levels,
section layout, headers and footers' layout, images, and every part that was not
read (footnotes, text boxes, fields).

Run formatting rule: a translation cannot be aligned word by word with the source's
runs, so the whole paragraph takes the formatting of its **dominant run**, the run
that held the most source characters (runs outside a hyperlink first; the first one
on a tie). Shorter runs, e.g. a bold defined term inside a sentence, lose their text
and so their formatting; their non-text content (images, footnote references) stays.
Tabs and line breaks inside a translated paragraph are dropped with the source text.

Fonts: the target profile's ``docx_fonts`` are set on the dominant run (Thai gets a
complex-script font). When a complex-script font is set, the run's own bold, italic
and size are copied to their complex-script versions, which Word uses for Thai.

Failed and skipped blocks keep their source text.
"""

from collections.abc import Mapping
from pathlib import Path
from typing import IO, Any

from docx.document import Document as WordDocument
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph
from docx.text.run import Run

from parlance.documents.translate import TranslatedDocument
from parlance.profiles import LanguageProfile, get_profile
from parlance.sources.docx_source import (
    LOCATOR,
    open_word,
    paragraph_by_locator,
    paragraph_text,
    text_runs,
)

_TEXT_TAGS = {
    qn("w:t"),
    qn("w:tab"),
    qn("w:cr"),
    qn("w:noBreakHyphen"),
    qn("w:softHyphen"),
    qn("w:sym"),
}
_LINE_BREAKS = {None, "textWrapping"}  # a page or column break is layout, not text
# The theme attribute of each font slot (Word spells "cstheme" in lower case).
_THEME_ATTRIBUTES = {
    "ascii": "asciiTheme",
    "hAnsi": "hAnsiTheme",
    "eastAsia": "eastAsiaTheme",
    "cs": "cstheme",
}
# Elements that follow w:szCs inside w:rPr (ECMA-376 order; Word rejects other orders).
_AFTER_SZ_CS = tuple(
    f"w:{tag}"
    for tag in [
        "highlight",
        "u",
        "effect",
        "bdr",
        "shd",
        "fitText",
        "vertAlign",
        "rtl",
        "cs",
        "em",
        "lang",
        "eastAsianLayout",
        "specVanish",
        "oMath",
        "rPrChange",
    ]
)
_XML_SPACE = "{http://www.w3.org/XML/1998/namespace}space"


class DocxWriteError(ValueError):
    """The translated document does not fit the DOCX it is written into."""


def write_docx(
    original: Path | IO[bytes],
    translated: TranslatedDocument,
    target_lang: str,
    out: Path | IO[bytes],
) -> None:
    """Save ``original`` with ``translated``'s blocks written in, to ``out``."""
    word = open_word(original)
    apply_translations(word, translated, get_profile(target_lang))
    word.save(out if not isinstance(out, Path) else str(out))


def apply_translations(
    word: WordDocument, translated: TranslatedDocument, target: LanguageProfile
) -> int:
    """Write every translated block into its paragraph; return how many were written."""
    paragraphs = paragraph_by_locator(word)
    written = 0
    for outcome in translated.blocks:
        if outcome.status != "translated":
            continue
        locator = outcome.block.metadata.get(LOCATOR)
        if locator is None:
            raise DocxWriteError("a block has no DOCX locator: the document was not read from DOCX")
        paragraph = paragraphs.get(locator)
        # Same text check: a different (or edited) file must not get translations in
        # the wrong paragraphs.
        if paragraph is None or paragraph_text(paragraph) != outcome.block.text:
            raise DocxWriteError("the DOCX does not match the document that was translated")
        replace_text(paragraph, outcome.text, target.docx_fonts)
        written += 1
    return written


def replace_text(paragraph: Paragraph, text: str, fonts: Mapping[str, str]) -> None:
    """Put ``text`` in the paragraph's dominant run; empty its other text runs."""
    runs = text_runs(paragraph)
    if not runs:
        return
    lengths = [len(Run(run, paragraph).text) for run in runs]
    direct = [run.getparent() is paragraph._p for run in runs]
    dominant_index = max(range(len(runs)), key=lambda i: (direct[i] and lengths[i] > 0, lengths[i]))
    dominant = runs[dominant_index]

    insert_at: int | None = None
    for run in runs:
        for child in list(run):
            if not _is_text(child):
                continue
            if run is dominant and insert_at is None:
                insert_at = run.index(child)
            run.remove(child)
    new_text = OxmlElement("w:t")
    new_text.text = text
    if text != text.strip():
        new_text.set(_XML_SPACE, "preserve")
    if insert_at is None:
        dominant.append(new_text)
    else:
        dominant.insert(insert_at, new_text)

    for run in runs:
        if run is not dominant and all(child.tag == qn("w:rPr") for child in run):
            run.getparent().remove(run)  # nothing left in it
    apply_fonts(dominant, fonts)


def _is_text(child: Any) -> bool:
    if child.tag in _TEXT_TAGS:
        return True
    return bool(child.tag == qn("w:br") and child.get(qn("w:type")) in _LINE_BREAKS)


def apply_fonts(run: Any, fonts: Mapping[str, str]) -> None:
    """Set a profile's ``docx_fonts`` on a ``w:r`` element (see the module docstring)."""
    if not fonts:
        return
    r_pr = run.get_or_add_rPr()
    r_fonts = r_pr.get_or_add_rFonts()
    for slot, font in fonts.items():
        r_fonts.set(qn(f"w:{slot}"), font)
        # A theme font in the same slot would win over the explicit one.
        if theme := _THEME_ATTRIBUTES.get(slot):
            r_fonts.attrib.pop(qn(f"w:{theme}"), None)
    if "cs" not in fonts:
        return
    if r_pr.b is not None and r_pr.bCs is None:
        r_pr.get_or_add_bCs().set(qn("w:val"), r_pr.b.get(qn("w:val"), "1"))
    if r_pr.i is not None and r_pr.iCs is None:
        r_pr.get_or_add_iCs().set(qn("w:val"), r_pr.i.get(qn("w:val"), "1"))
    size = r_pr.find(qn("w:sz"))
    if size is not None and r_pr.find(qn("w:szCs")) is None:
        size_cs = OxmlElement("w:szCs")
        size_cs.set(qn("w:val"), size.get(qn("w:val")))
        r_pr.insert_element_before(size_cs, *_AFTER_SZ_CS)
