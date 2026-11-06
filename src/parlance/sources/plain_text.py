"""Plain text input: blank lines separate paragraphs."""

import re

from parlance.sources.base import Block, Document

_PARAGRAPH_BREAK = re.compile(r"\n\s*\n")


class PlainTextSource:
    """Wraps a string; each blank-line-separated paragraph becomes a block."""

    def __init__(self, text: str, name: str = "<text>") -> None:
        self._text = text
        self._name = name

    def load(self) -> Document:
        paragraphs = [p.strip() for p in _PARAGRAPH_BREAK.split(self._text) if p.strip()]
        return Document(blocks=[Block(text=p) for p in paragraphs], source_name=self._name)
