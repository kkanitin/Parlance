"""Source adapters turn an input (text, PDF, DOCX, ...) into structured blocks.

The pipeline only sees `Document` / `Block`, never the input format, so a new
media type is one new adapter.

Audio/video (`sources/audio.py`, PAR-90): `AudioSource` runs speech-to-text and emits
one ``Block(kind="caption")`` per segment, with start/end times in ``Block.metadata``.
Translation and term checking work unchanged; a subtitle writer reads the times.
"""

from typing import Literal, Protocol

from pydantic import BaseModel, Field

BlockKind = Literal["title", "heading", "clause", "paragraph", "list_item", "table_cell", "caption"]


class Block(BaseModel):
    """One structural unit of a source document."""

    kind: BlockKind = "paragraph"
    text: str
    path: list[str] = Field(default_factory=list)  # enclosing headings, e.g. ["4. Exclusions"]
    metadata: dict[str, str] = Field(default_factory=dict)  # page, table/row/col, timestamps


class Document(BaseModel):
    """Format-independent result of loading a source."""

    blocks: list[Block]
    source_name: str = "<text>"


class Source(Protocol):
    """Anything that can be loaded into a `Document`."""

    def load(self) -> Document:
        """Read the input and return its blocks in reading order."""
        ...
