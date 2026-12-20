"""Round-trip test sets for naturalness (PAR-218): native text there and back again.

There is rarely a professionally translated set whose target side was written natively
(the English of `oic-insurance-acts` is a translation of the Thai Act). Native text in
each language is easier to find. A round trip turns it into a naturalness check that
works for any language pair:

1. **Forward.** `forward_items` turns each native stanza into an eval item that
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

The native file (`lyrics.json`) holds the text and each song's licence evidence. The
forward and back sets are generated from it and from the forward run, and never edited by
hand (`tests/unit/test_round_trip.py`).
"""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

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


class NativeSet(BaseModel):
    """The native file: a dataset name and version, its languages and its songs."""

    dataset: str
    version: str
    domain: str
    languages: tuple[str, str]
    review: Literal["unreviewed"] = "unreviewed"
    songs: list[NativeSong]


class RoundTripError(ValueError):
    """A native file or forward run that cannot make a round-trip set."""


def load_native(path: Path) -> NativeSet:
    native = NativeSet.model_validate_json(path.read_text(encoding="utf-8"))
    ids = [song.id for song in native.songs]
    if len(set(ids)) != len(ids):
        raise RoundTripError(f"{path}: song ids repeat")
    for song in native.songs:
        if song.lang not in native.languages:
            raise RoundTripError(f"{song.id}: language {song.lang!r} is not in the set")
    return native


def _other(native: NativeSet, lang: str) -> str:
    first, second = native.languages
    return second if lang == first else first


def forward_items(native: NativeSet) -> list[EvalItem]:
    """One item per stanza, into the other language, with the previous stanza as context.

    The reference is empty: the forward leg is translated, not scored.
    """
    items = []
    for song in native.songs:
        for number, stanza in enumerate(song.stanzas, 1):
            items.append(
                EvalItem(
                    id=f"{song.id}-s{number}-{FORWARD_SUFFIX}",
                    source_lang=song.lang,
                    target_lang=_other(native, song.lang),
                    domain=native.domain,
                    doc_id=song.id,
                    context_before=song.stanzas[number - 2] if number > 1 else "",
                    source=stanza,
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

    The reference is the native stanza; the context is the previous stanza's output. A
    forward item the run did not translate is refused: the back set must be complete, or
    runs on it would not pair with the native set.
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
                context_before=previous.get(item.doc_id, ""),
                source=output,
                reference=item.source,
                origin="public",
                review_status="pending",
            )
        )
        previous[item.doc_id] = output
    return items
