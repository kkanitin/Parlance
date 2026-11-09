"""Source adapters turn an input (text, PDF, DOCX, ...) into structured blocks.

The pipeline only sees `Document` / `Block`, never the input format, so a new
media type is one new adapter.

Extension point — audio/video (not implemented in this phase):
    An ``AudioVideoSource`` would run speech-to-text with timestamps and emit one
    ``Block(kind="caption", text=..., path=[speaker])`` per utterance, carrying
    start/end times in ``Block.metadata``. Translation and term checking then
    work unchanged; a subtitle writer would consume the timestamps on the way out.
"""

import re
from typing import Literal, Protocol

from pydantic import BaseModel, Field

# "4.", "4.2", "4.2.1" (or Thai digits) at the start of a text marks a policy clause.
CLAUSE_NUMBER = re.compile(r"^\s*\d+(?:\.\d+)*\.?\s+\S")

BlockKind = Literal["title", "heading", "clause", "paragraph", "list_item", "table_cell", "caption"]


class DocumentSourceError(RuntimeError):
    """The input cannot be read: unsupported type, corrupt file or missing backend."""


class Block(BaseModel):
    """One structural unit of a source document."""

    kind: BlockKind = "paragraph"
    text: str
    path: list[str] = Field(default_factory=list)  # enclosing headings, e.g. ["4. Exclusions"]
    # page, table/row/col, timestamps, a DOCX locator (sources/docx_source.py)
    metadata: dict[str, str] = Field(default_factory=dict)


class Document(BaseModel):
    """Format-independent result of loading a source."""

    blocks: list[Block]
    source_name: str = "<text>"
    # PDF pages with no text that were not read by OCR (no engine): their content is
    # missing from `blocks`, and the document report lists them.
    unread_pages: list[int] = Field(default_factory=list)


class Source(Protocol):
    """Anything that can be loaded into a `Document`."""

    def load(self) -> Document:
        """Read the input and return its blocks in reading order."""
        ...
