"""Split a loaded `Document` into sentence segments, with the source language's profile.

The first stage of the pipeline, and shared with terminology QA, translation scoring and
the QA page, so all of them see the same segments for the same text.
"""

from parlance.models import Segment
from parlance.profiles import LanguageProfile
from parlance.sources.base import Document


def segment(document: Document, profile: LanguageProfile) -> list[Segment]:
    """Split every block into sentences, remembering the block each came from."""
    segments: list[Segment] = []
    for block_index, block in enumerate(document.blocks):
        for sentence in profile.split_sentences(block.text):
            segments.append(
                Segment(
                    index=len(segments),
                    text=sentence,
                    block_index=block_index,
                    block_kind=block.kind,
                    block_path=block.path,
                )
            )
    return segments
