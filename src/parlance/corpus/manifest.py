"""Source manifest: which documents a public test set is built from.

The manifest (``sources.json`` next to the test set) is the machine-readable
record of every document: where each language version came from, its licence
basis, its checksum and whether it feeds the test set or translation memory.
Splitting by document (never by segment) keeps test documents out of memory.
"""

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Split = Literal["test", "memory"]
# Numbering scheme of a document, used for alignment (see `alignment.FORMATS`).
FormatName = Literal["notification", "act", "amendment"]


class SourceFile(BaseModel):
    """One language version of a document."""

    model_config = ConfigDict(extra="forbid")

    lang: str
    url: str
    raw_path: str  # relative to data/raw/, which is git-ignored
    sha256: str | None = None  # filled in by `parlance dataset download`
    official: bool  # False for an unofficial translation (the other version governs)
    note: str = ""
    # Extraction filters (see `extraction.pdf_lines`): 1-based inclusive page range,
    # and spans to keep. Drops footnotes (smaller type), footnote markers, and
    # hyperlinked cross-references (coloured) that compilations put between sections.
    pages: tuple[int, int] | None = None
    min_font_size: float | None = None
    text_colors: list[int] | None = None


class SourceDocument(BaseModel):
    """A bilingual document: one file per language, aligned clause by clause."""

    model_config = ConfigDict(extra="forbid")

    doc_id: str
    title: str
    publisher: str
    published: str  # date as stated in the document
    licence: str
    split: Split
    retrieved: str  # ISO date the files were downloaded
    format: FormatName = "notification"  # numbering scheme used for alignment
    files: list[SourceFile] = Field(min_length=2, max_length=2)
    # Aligned units left out on purpose, with the reason (e.g. the two versions are
    # consolidated to different amendments, so the section differs in content).
    exclude_units: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _two_languages(self) -> "SourceDocument":
        if len({f.lang for f in self.files}) != 2:
            raise ValueError(f"{self.doc_id}: files must be in two different languages")
        return self

    def file(self, lang: str) -> SourceFile:
        for source_file in self.files:
            if source_file.lang == lang:
                return source_file
        raise KeyError(f"{self.doc_id} has no {lang} file")


class CorpusManifest(BaseModel):
    """All documents of one dataset version."""

    model_config = ConfigDict(extra="forbid")

    dataset: str
    version: str
    domain: str
    languages: tuple[str, str]  # (first, second); items are built in both directions
    documents: list[SourceDocument]

    @model_validator(mode="after")
    def _consistent(self) -> "CorpusManifest":
        ids = [d.doc_id for d in self.documents]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate doc_id in manifest")
        for document in self.documents:
            if {f.lang for f in document.files} != set(self.languages):
                raise ValueError(f"{document.doc_id}: files must be in {self.languages}")
        return self

    def documents_in(self, split: Split) -> list[SourceDocument]:
        return [d for d in self.documents if d.split == split]


def load_manifest(path: Path) -> CorpusManifest:
    return CorpusManifest.model_validate_json(path.read_text(encoding="utf-8"))


def save_manifest(manifest: CorpusManifest, path: Path) -> None:
    data = manifest.model_dump(mode="json")
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")
