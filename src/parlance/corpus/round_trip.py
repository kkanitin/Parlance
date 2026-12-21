"""Round-trip test sets for naturalness (PAR-218): native text there and back again.

There is rarely a professionally translated set whose target side was written natively
(the English of `oic-insurance-acts` is a translation of the Thai Act). Native text in
each language is easier to find. A round trip turns it into a naturalness check that
works for any language pair:

1. **Forward.** `forward_items` turns each native stanza or paragraph into an eval item that
   translates it into the other language. Forward items have no reference: they are
   translated, never scored.
2. **Back.** `back_items` takes the forward run's outputs and makes them the sources of
   items that translate back into the original language, with the native text as the
   reference.

`eval-naturalness <back run> --against-reference` then asks the judge whether our
back-translation or the native original reads more native. The return leg is the
direction measured. Its source is itself machine-translated, so a round trip can make our
output look less native than a single translation from native text would. Say so wherever
the result is shown.

The native file holds the text and each piece's licence evidence: songs in stanzas
(`lyrics-native-v0.1/lyrics.json`) or articles in paragraphs
(`th-native-general-v0.1/articles.json`, PAR-231). The forward and back sets are generated
from it and from the forward run, and never edited by hand
(`tests/unit/test_round_trip.py`).
"""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, Field, model_validator

from parlance.eval.dataset import EvalItem
from parlance.eval.runner import ItemResult

FORWARD_SUFFIX = "fwd"
BACK_SUFFIX = "back"


class NativeSong(BaseModel):
    """One song written natively in ``lang``, with why it may be published."""

    id: str  # e.g. en-amazing-grace
    lang: str
    title: str
    lyricist: str
    lyricist_died: int | None = None
    first_published: int | None = None
    public_domain_reason: str
    source_url: str
    source_licence_note: str
    editorial_note: str | None = None  # what was changed from the source, if anything
    stanzas: list[str] = Field(min_length=1)

    @property
    def passages(self) -> list[str]:
        return self.stanzas


class NativeArticle(BaseModel):
    """Paragraphs of one article written natively in ``lang``, with its licence evidence."""

    id: str  # e.g. th-wikipedia-luk-thung
    lang: str
    title: str
    source_url: str  # the pinned revision (oldid), so the text can be checked
    revision_id: int
    retrieved: str  # YYYY-MM-DD
    licence: str  # e.g. CC BY-SA 4.0
    licence_url: str
    attribution: str  # who wrote it, or where the authors are listed
    written_natively: str  # why this is native text, not a translation
    editorial_note: str | None = None  # what was changed from the source, if anything
    paragraphs: list[str] = Field(min_length=1)

    @property
    def passages(self) -> list[str]:
        return self.paragraphs


class NativeSet(BaseModel):
    """The native file: a dataset name and version, its languages, and its songs or its
    articles (one kind per file)."""

    dataset: str
    version: str
    domain: str
    languages: tuple[str, str]
    review: Literal["unreviewed"] = "unreviewed"
    songs: list[NativeSong] = Field(default_factory=list)
    articles: list[NativeArticle] = Field(default_factory=list)

    @model_validator(mode="after")
    def _one_kind(self) -> Self:
        if bool(self.songs) == bool(self.articles):
            raise ValueError("a native set holds songs or articles, not both or neither")
        return self

    @property
    def pieces(self) -> list[NativeSong] | list[NativeArticle]:
        """The songs or the articles, whichever the file holds."""
        return self.songs or self.articles

    @property
    def passage_letter(self) -> str:
        """The id letter of a passage: s(tanza) or p(aragraph)."""
        return "s" if self.songs else "p"

    @property
    def passages_follow_on(self) -> bool:
        """Whether each passage follows the one before it in the original.

        A song keeps every stanza in order. An article keeps a seeded sample of its
        paragraphs, so the passage before a paragraph is usually from another part of the
        article: as context, it would mislead the translator.
        """
        return bool(self.songs)


class RoundTripError(ValueError):
    """A native file or forward run that cannot make a round-trip set."""


def load_native(path: Path) -> NativeSet:
    native = NativeSet.model_validate_json(path.read_text(encoding="utf-8"))
    ids = [piece.id for piece in native.pieces]
    if len(set(ids)) != len(ids):
        raise RoundTripError(f"{path}: song or article ids repeat")
    for piece in native.pieces:
        if piece.lang not in native.languages:
            raise RoundTripError(f"{piece.id}: language {piece.lang!r} is not in the set")
    return native


def _other(native: NativeSet, lang: str) -> str:
    first, second = native.languages
    return second if lang == first else first


def forward_items(native: NativeSet) -> list[EvalItem]:
    """One item per stanza or paragraph, into the other language, with the previous stanza
    as context. A sampled paragraph gets none (`NativeSet.passages_follow_on`).

    The reference is empty: the forward leg is translated, not scored.
    """
    items = []
    letter = native.passage_letter
    for piece in native.pieces:
        passages = piece.passages
        for number, passage in enumerate(passages, 1):
            follows = native.passages_follow_on and number > 1
            items.append(
                EvalItem(
                    id=f"{piece.id}-{letter}{number}-{FORWARD_SUFFIX}",
                    source_lang=piece.lang,
                    target_lang=_other(native, piece.lang),
                    domain=native.domain,
                    doc_id=piece.id,
                    context_before=passages[number - 2] if follows else "",
                    source=passage,
                    reference="",
                    origin="public",
                    review_status="pending",
                )
            )
    return items


def back_items(
    forward: Sequence[EvalItem], results: Sequence[ItemResult], variant: str
) -> list[EvalItem]:
    """The forward run's ``variant`` outputs as sources back into the native language.

    The reference is the native passage. The context is the previous passage's output,
    where the forward item had the previous passage as context, and none where it had none
    (a first stanza, a sampled paragraph). A forward item the run did not translate is
    refused: the back set must be complete, or runs on it would not pair with the native
    set.
    """
    outputs: Mapping[str, str | None] = {
        r.item_id: r.hypothesis for r in results if r.mode == variant
    }
    if not outputs:
        raise RoundTripError(f"the forward run has no variant {variant!r}")
    missing = [item.id for item in forward if not outputs.get(item.id)]
    if missing:
        raise RoundTripError(
            f"{len(missing)} forward item(s) have no output, e.g. {missing[:3]}; rerun them"
        )
    items = []
    previous: dict[str, str] = {}
    for item in forward:
        output = outputs[item.id] or ""
        items.append(
            EvalItem(
                id=item.id.removesuffix(f"-{FORWARD_SUFFIX}") + f"-{BACK_SUFFIX}",
                source_lang=item.target_lang,
                target_lang=item.source_lang,
                domain=item.domain,
                doc_id=item.doc_id,
                context_before=previous.get(item.doc_id, "") if item.context_before else "",
                source=output,
                reference=item.source,
                origin="public",
                review_status="pending",
            )
        )
        previous[item.doc_id] = output
    return items
