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
# Numbering scheme of a document, used for alignment (see `alignment.FORMATS`). "jlt" is
# a pre-aligned bilingual text file (one file, the two languages on alternating lines)
# from the Japanese Law Translation database (see `interleaved.INTERLEAVED_FORMATS`).
# "fleurs" is one file per language with the sentences paired by id, as Google FLEURS
# publishes them (see `sentence_pairs.SENTENCE_PAIR_FORMATS`).
FormatName = Literal["notification", "act", "amendment", "jlt", "fleurs"]
# Review state of a whole dataset version, stated in its manifest and in
# `eval.dataset_reviews.DATASET_REVIEWS` (results pages and summaries read the latter).
DatasetReviewLevel = Literal["pending", "unreviewed", "llm-reviewed", "native-reviewed"]


class AlternateLanguage(BaseModel):
    """The second language of an interleaved file (the lines after each first-language line)."""

    model_config = ConfigDict(extra="forbid")

    lang: str
    official: bool
    note: str = ""


class DatasetReview(BaseModel):
    """Who checked the references and expected terms of this dataset version."""

    model_config = ConfigDict(extra="forbid")

    level: DatasetReviewLevel
    note: str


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
    # An interleaved file holds both languages: ``lang`` on the first line of every pair,
    # this one on the second. ``official`` above is about ``lang``.
    alternates_with: AlternateLanguage | None = None
    # Interleaved files: 1-based inclusive range of article numbers to keep (the
    # counterpart of ``pages`` for a PDF), e.g. to take one part of a long Act.
    articles: tuple[int, int] | None = None

    @property
    def languages(self) -> set[str]:
        return {self.lang} | ({self.alternates_with.lang} if self.alternates_with else set())


class SourceDocument(BaseModel):
    """A bilingual document: one file per language, aligned clause by clause (or paired
    by sentence id, format "fleurs"), or one interleaved file holding both languages
    already paired (format "jlt")."""

    model_config = ConfigDict(extra="forbid")

    doc_id: str
    title: str
    publisher: str
    published: str  # date as stated in the document
    licence: str
    split: Split
    retrieved: str  # ISO date the files were downloaded
    format: FormatName = "notification"  # numbering scheme used for alignment
    files: list[SourceFile] = Field(min_length=1, max_length=2)
    # Aligned units left out on purpose, with the reason (e.g. the two versions are
    # consolidated to different amendments, so the section differs in content).
    exclude_units: dict[str, str] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _two_languages(self) -> "SourceDocument":
        interleaved = self.format == "jlt"
        if interleaved != any(f.alternates_with for f in self.files):
            raise ValueError(f"{self.doc_id}: format 'jlt' needs one interleaved file, and only it")
        if interleaved and len(self.files) != 1:
            raise ValueError(f"{self.doc_id}: an interleaved document has exactly one file")
        if not interleaved and len(self.files) != 2:
            raise ValueError(f"{self.doc_id}: needs one file per language")
        if len(self.languages) != 2:
            raise ValueError(f"{self.doc_id}: files must be in two different languages")
        return self

    @property
    def languages(self) -> set[str]:
        return set().union(*(f.languages for f in self.files))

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
    review: DatasetReview | None = None  # None: see the dataset README

    @model_validator(mode="after")
    def _consistent(self) -> "CorpusManifest":
        ids = [d.doc_id for d in self.documents]
        if len(ids) != len(set(ids)):
            raise ValueError("duplicate doc_id in manifest")
        for document in self.documents:
            if document.languages != set(self.languages):
                raise ValueError(f"{document.doc_id}: files must be in {self.languages}")
        return self

    def documents_in(self, split: Split) -> list[SourceDocument]:
        return [d for d in self.documents if d.split == split]


def load_manifest(path: Path) -> CorpusManifest:
    return CorpusManifest.model_validate_json(path.read_text(encoding="utf-8"))


def save_manifest(manifest: CorpusManifest, path: Path) -> None:
    data = manifest.model_dump(mode="json")
    # Fields added for interleaved sources (PAR-73) are written only when set, so saving
    # an older manifest (e.g. after `dataset download` pins a checksum) does not change it.
    if data["review"] is None:
        del data["review"]
    for document in data["documents"]:
        for source_file in document["files"]:
            for key in ("alternates_with", "articles"):
                if source_file[key] is None:
                    del source_file[key]
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    path.write_text(text, encoding="utf-8", newline="\n")
