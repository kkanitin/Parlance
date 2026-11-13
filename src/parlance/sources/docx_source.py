"""DOCX input whose blocks remember the paragraph they came from (PAR-79).

Read with python-docx (core dependency, no torch). Every block carries a locator in
``Block.metadata["locator"]`` so a writer can put a translation back into the same
paragraph: ``iter_paragraphs`` is the one walk both directions use.

Locator steps, joined by ``/``: the story (``body``, or ``header:<section>``,
``footer:<section>``, ``first_page_header:<section>`` ...), then the index of a
paragraph or table among its container's block items, and for a table ``r<row>`` and
``c<cell>`` (the cell's position in the row's ``w:tc`` list) before the index inside
the cell. ``body/7/r1/c0/0`` is the first paragraph of row 1, cell 0 of the table that
is the body's eighth block item.

What is read:

- Body paragraphs and table cells (nested tables too), in document order. A cell
  merged downwards appears once, at its first row.
- Headers and footers after the body, per section, unless linked to the previous
  section (its content is already read). First-page and even-page variants only
  when the document turns them on.
- Skipped (left untouched in a written copy): footnotes and endnotes, comments, text
  boxes and shapes, content controls (``w:sdt``), tracked insertions, and field
  results such as page numbers (Word recomputes them).

A paragraph's text is its runs and hyperlinks; empty paragraphs make no block but
keep their index, so locators stay stable.
"""

import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import IO, Any
from zipfile import BadZipFile

import docx
from docx.document import Document as WordDocument
from docx.opc.exceptions import PackageNotFoundError
from docx.oxml.ns import qn
from docx.styles.style import ParagraphStyle
from docx.table import Table, _Cell
from docx.text.paragraph import Paragraph

from parlance.sources.base import (
    CLAUSE_NUMBER,
    Block,
    BlockKind,
    Document,
    DocumentSourceError,
)

LOCATOR = "locator"  # Block.metadata key

_HEADING_STYLE = re.compile(r"^heading (\d)$", re.IGNORECASE)
_TITLE_LEVEL = 0


@dataclass(frozen=True)
class CellPosition:
    """Where a paragraph sits in a table (``col`` counts grid columns)."""

    table: int  # tables numbered in reading order across the document, from 0
    row: int
    col: int


@dataclass(frozen=True)
class LocatedParagraph:
    locator: str
    story: str  # "body", "header", "footer", "first_page_header", ...
    paragraph: Paragraph
    cell: CellPosition | None


class DocxSource:
    """Loads a .docx file (a path, or bytes in a file object) into blocks with locators."""

    def __init__(self, source: Path | IO[bytes], name: str | None = None) -> None:
        self._source = source
        self._name = name or (source.name if isinstance(source, Path) else "<docx>")

    def load(self) -> Document:
        word = open_word(self._source)
        return Document(blocks=read_blocks(word), source_name=self._name)


def open_word(source: Path | IO[bytes]) -> WordDocument:
    """Open a .docx file, or raise DocumentSourceError if it is not one."""
    try:
        return docx.Document(str(source) if isinstance(source, Path) else source)
    except (PackageNotFoundError, BadZipFile, KeyError, ValueError) as exc:
        raise DocumentSourceError("not a readable DOCX file") from exc


def read_blocks(word: WordDocument) -> list[Block]:
    """Blocks for every paragraph with text, in reading order, with heading paths."""
    blocks: list[Block] = []
    headings: list[tuple[int, str]] = []  # (level, text) of the enclosing headings
    for located in iter_paragraphs(word):
        text = paragraph_text(located.paragraph)
        if not text:
            continue
        metadata = {LOCATOR: located.locator}
        if located.story != "body":
            kind: BlockKind = "paragraph"
            path: list[str] = []
        elif located.cell is not None:
            kind = "table_cell"
            path = [heading for _, heading in headings]
            metadata |= {
                "table": str(located.cell.table),
                "row": str(located.cell.row),
                "col": str(located.cell.col),
            }
        else:
            kind, level = _kind(located.paragraph, text)
            if level is not None:
                headings = [(lvl, h) for lvl, h in headings if lvl < level] + [(level, text)]
            path = [heading for _, heading in headings]
        blocks.append(Block(kind=kind, text=text, path=path, metadata=metadata))
    return blocks


def iter_paragraphs(word: WordDocument) -> Iterator[LocatedParagraph]:
    """Every paragraph that may be translated, with its locator, in reading order."""
    tables = _Counter()
    yield from _walk(word, "body", "body", None, tables)
    odd_and_even = word.settings.odd_and_even_pages_header_footer
    for index, section in enumerate(word.sections):
        for name in ("header", "footer"):
            variants = [name]
            if section.different_first_page_header_footer:
                variants.append(f"first_page_{name}")
            if odd_and_even:
                variants.append(f"even_page_{name}")
            for variant in variants:
                story = getattr(section, variant)
                if story.is_linked_to_previous:
                    continue
                yield from _walk(story, f"{variant}:{index}", variant, None, tables)


def paragraph_by_locator(word: WordDocument) -> dict[str, Paragraph]:
    """Locator -> paragraph, from the same walk the reader uses."""
    return {located.locator: located.paragraph for located in iter_paragraphs(word)}


def text_runs(paragraph: Paragraph) -> list[Any]:
    """The ``w:r`` elements that hold the paragraph's own text, in order.

    Runs of a hyperlink count; runs inside a field (its code or its computed result,
    e.g. a page number) do not, so a writer never overwrites them.
    """
    runs: list[Any] = []
    field_depth = 0
    for run in paragraph._p.xpath("./w:r | ./w:hyperlink/w:r"):
        for char in run.findall(qn("w:fldChar")):
            kind = char.get(qn("w:fldCharType"))
            if kind == "begin":
                field_depth += 1
            elif kind == "end":
                field_depth = max(field_depth - 1, 0)
        if field_depth == 0 and run.find(qn("w:fldChar")) is None:
            runs.append(run)
    return runs


def paragraph_text(paragraph: Paragraph) -> str:
    """The paragraph's text with whitespace (tabs, line breaks) collapsed to spaces."""
    return " ".join("".join(run.text for run in text_runs(paragraph)).split())


class _Counter:
    def __init__(self) -> None:
        self.value = 0

    def next(self) -> int:
        value = self.value
        self.value += 1
        return value


def _walk(
    container: Any, prefix: str, story: str, cell: CellPosition | None, tables: _Counter
) -> Iterator[LocatedParagraph]:
    for index, item in enumerate(container.iter_inner_content()):
        if isinstance(item, Paragraph):
            yield LocatedParagraph(f"{prefix}/{index}", story, item, cell)
        else:
            yield from _walk_table(item, f"{prefix}/{index}", story, tables)


def _walk_table(
    table: Table, prefix: str, story: str, tables: _Counter
) -> Iterator[LocatedParagraph]:
    number = tables.next()
    for row_index, tr in enumerate(table._tbl.tr_lst):
        grid_col = 0
        for cell_index, tc in enumerate(tr.tc_lst):
            position = CellPosition(table=number, row=row_index, col=grid_col)
            grid_col += tc.grid_span
            if tc.vMerge == "continue":
                continue  # the cell above holds the merged cell's content
            yield from _walk(
                _Cell(tc, table), f"{prefix}/r{row_index}/c{cell_index}", story, position, tables
            )


def _kind(paragraph: Paragraph, text: str) -> tuple[BlockKind, int | None]:
    """Block kind and, for a title or heading, its level (title 0, Heading 1 is 1)."""
    numbered = paragraph._p.pPr is not None and paragraph._p.pPr.numPr is not None
    for style in _style_chain(paragraph):
        name = style.name or ""
        if name.lower() == "title":
            return "title", _TITLE_LEVEL
        if match := _HEADING_STYLE.match(name):
            return "heading", int(match.group(1))
        p_pr = style.element.pPr
        numbered = numbered or (p_pr is not None and p_pr.numPr is not None)
    if CLAUSE_NUMBER.match(text):
        return "clause", None
    return ("list_item" if numbered else "paragraph"), None


def _style_chain(paragraph: Paragraph) -> Iterator[ParagraphStyle]:
    style = paragraph.style
    seen: set[str] = set()
    while isinstance(style, ParagraphStyle) and style.style_id not in seen:
        seen.add(style.style_id)
        yield style
        style = style.base_style
