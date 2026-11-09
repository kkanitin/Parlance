"""Rebuild a PDF's structure as an editable DOCX (PAR-82).

Rebuilding a PDF's exact layout is out of scope: this writes a new DOCX from the
`Document` blocks (Docling's structure for a PDF) in the language of the source, with
python-docx's default template. That DOCX then goes through the same path as an
uploaded one (`DocxSource` → `translate_document` → `write_docx`), so PDFs and DOCX
files share one translation and output path.

Block kinds map to Word styles: title → Title, heading → Heading 1, list_item →
List Bullet, caption → Caption, clause and paragraph → Normal (a clause keeps its
typed number). Consecutive table cells with the same ``table`` number become one
Table Grid table, sized from their ``row``/``col`` (plus ``row_span``/``col_span``
for merged cells). Page breaks, columns, fonts and sizes of the PDF are not kept.
The source profile's ``docx_fonts`` are set so the source language renders.
"""

import docx
from docx.document import Document as WordDocument

from parlance.documents.docx_writer import apply_fonts
from parlance.profiles import LanguageProfile
from parlance.sources.base import Block, BlockKind, Document

STYLES: dict[BlockKind, str | None] = {
    "title": "Title",
    "heading": "Heading 1",
    "list_item": "List Bullet",
    "caption": "Caption",
    "clause": None,  # Normal
    "paragraph": None,
    "table_cell": None,  # inside a table
}
TABLE_STYLE = "Table Grid"


def build_docx(document: Document, source: LanguageProfile) -> WordDocument:
    """A new DOCX holding ``document``'s blocks in reading order, styled by kind."""
    word = docx.Document()
    blocks = document.blocks
    index = 0
    while index < len(blocks):
        block = blocks[index]
        if block.kind == "table_cell":
            end = index
            table_id = block.metadata.get("table", "")
            while (
                end < len(blocks)
                and blocks[end].kind == "table_cell"
                and blocks[end].metadata.get("table", "") == table_id
            ):
                end += 1
            _add_table(word, blocks[index:end], source)
            index = end
            continue
        paragraph = word.add_paragraph(style=STYLES.get(block.kind))
        apply_fonts(paragraph.add_run(block.text)._r, source.docx_fonts)
        index += 1
    return word


def _cell_position(block: Block, fallback_row: int) -> tuple[int, int, int, int]:
    metadata = block.metadata
    return (
        int(metadata.get("row", fallback_row)),
        int(metadata.get("col", 0)),
        int(metadata.get("row_span", 1)),
        int(metadata.get("col_span", 1)),
    )


def _add_table(word: WordDocument, cells: list[Block], source: LanguageProfile) -> None:
    positions = [_cell_position(cell, row) for row, cell in enumerate(cells)]
    rows = max(row + row_span for row, _, row_span, _ in positions)
    cols = max(col + col_span for _, col, _, col_span in positions)
    table = word.add_table(rows=rows, cols=cols)
    table.style = TABLE_STYLE
    for block, (row, col, row_span, col_span) in zip(cells, positions, strict=True):
        cell = table.cell(row, col)
        if row_span > 1 or col_span > 1:
            cell = cell.merge(table.cell(row + row_span - 1, col + col_span - 1))
        apply_fonts(cell.paragraphs[0].add_run(block.text)._r, source.docx_fonts)
