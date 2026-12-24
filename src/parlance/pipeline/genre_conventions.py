"""A genre's native conventions for the prompts (PAR-235).

The genre entry of the target language's pack (`profiles.translationese.GenreEntry`) holds the
genre's set phrases and native excerpts. The translate prompt (`genre_conventions`) and the
naturalize prompt (`genre_rewrite`) are shown the same `GenreText`, chosen once per request, so
the two places differ only in where the conventions are applied. No code here names a language.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from parlance.models import GenreConventionsReport
from parlance.profiles import LanguageProfile
from parlance.profiles.translationese import pack_for
from parlance.prompt_template import GenreText


@dataclass(frozen=True)
class GenreConventions:
    """What the prompts are shown for a request's genre, and the record of it."""

    text: GenreText
    report: GenreConventionsReport


def readable(genre: str) -> str:
    """A genre key as the prompts say it: ``general_prose`` -> ``general prose``."""
    return genre.replace("_", " ")


def conventions_for(
    target: LanguageProfile,
    genre: str | None,
    domain: str | None,
    *,
    exclude: Sequence[str] = (),
    in_translate_prompt: bool,
    in_rewrite_prompt: bool,
) -> GenreConventions | None:
    """The conventions of ``genre`` in ``target``; None when no prompt shows them or there is
    nothing to show: no genre, no pack, no entry, or an entry with no phrase or excerpt left.

    An excerpt that repeats a text in ``exclude`` is left out (the leakage guard).
    """
    pack = pack_for(target)
    if not (in_translate_prompt or in_rewrite_prompt) or genre is None or pack is None:
        return None
    entry = pack.genres.get(genre)
    if entry is None:
        return None
    phrases = entry.render()
    examples = pack.native_examples_for(domain, genre, profile=target, exclude=exclude)
    if not phrases and not examples:
        return None
    return GenreConventions(
        text=GenreText(
            genre=readable(genre), set_phrases=phrases, examples=tuple(e.text for e in examples)
        ),
        report=GenreConventionsReport(
            genre=genre,
            pack=pack.pack_id,
            pack_status=pack.review.status,
            set_phrases=len(entry.set_phrases),
            native_examples=len(examples),
            in_translate_prompt=in_translate_prompt,
            in_rewrite_prompt=in_rewrite_prompt,
        ),
    )
