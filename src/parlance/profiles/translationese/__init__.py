"""Translationese packs (PAR-219, epic PAR-217): a language's signs of translated text, as data.

The general kinds of translationese (`Category`) hold for every language; the naturalize
prompt lists them in its own words (`prompts/naturalize.v*.md`). A **pack** is optional, one
JSON file per language in this folder (``<code>.json``, the profile's code), and maps
concrete patterns of that language to those kinds: what to avoid, what to prefer, before/after
pairs, an optional regex to count hits (`pattern_hits`), and short native-written excerpts per
domain as style examples. What counts as native also depends on the genre, so a pack may
hold **genre entries** (PAR-234, `GenreEntry`): set phrases, numeral and list punctuation
conventions, and excerpts, keyed by genre (``legislation``). A language with no file has no
pack (`load_pack` returns None) and the rewrite uses the general kinds only; a genre with no
entry gets the language's patterns and no excerpt. No code branches on a language: the file is
found by the profile's code, as `profiles/registry.py` resolves languages (ADR 0004).

With `language_pack` one excerpt of a genre entry is shown to the rewrite. Its set phrases and
all its excerpts go in the translate prompt with `genre_conventions` and in the rewrite prompt
with `genre_rewrite` (PAR-235, `pipeline/genre_conventions`). The digits and list punctuation
never go in a prompt: they are applied to the output by rule (`pipeline/locale_formatting`,
PAR-236, behind the `locale_formatting` feature).

A pack starts ``unreviewed``. It is ``self-reviewed`` when a native speaker who works on the
project has checked every entry, and ``reviewed`` when an independent one has; both need the
reviewer and the date. Results that used a pack carry its status (`TranslationesePack.info`).

Regexes run on the profile's `normalize`d text, so they are written in normalized form
(`tests/unit/test_translationese_packs.py` checks each one finds its own "before" example).
"""

import hashlib
import re
import unicodedata
from collections.abc import Sequence
from datetime import date
from enum import StrEnum
from functools import cache
from importlib.resources import files
from importlib.resources.abc import Traversable
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from parlance.profiles.base import LanguageProfile

PACKS: Traversable = files("parlance.profiles.translationese")
PACK_SUFFIX = ".json"
# An excerpt that shares this many characters in a row with a text, spaces aside, repeats it.
OVERLAP_CHARACTERS = 40
GENRE_KEY = re.compile(r"[a-z0-9_]+")


class TranslationesePackError(ValueError):
    """A pack file that is not valid JSON, breaks the schema or names another language."""


class Category(StrEnum):
    """The general kinds of translationese, for every language (PAR-219)."""

    CLAUSE_STRUCTURE = "clause_structure"  # clause structure and word order of the source
    PART_OF_SPEECH = "part_of_speech"  # nominalisations and passives kept from the source
    KEPT_REFERENCES = "kept_references"  # pronouns or references the target would drop
    CALQUES = "calques"  # connectors and idioms translated word for word
    LITERAL_LABELS = "literal_labels"  # headers and labels translated literally
    REGISTER = "register"  # register that does not fit the genre
    FORMATTING = "formatting"  # untranslated fragments, non-native punctuation or spacing


class _Strict(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class Example(_Strict):
    """A translated-sounding text and a native rewrite of it, same meaning."""

    before: str = Field(min_length=1)
    after: str = Field(min_length=1)


class Pattern(_Strict):
    """One concrete pattern of a language, under one general category."""

    id: str = Field(pattern=r"^[a-z0-9_]+$")
    category: Category
    avoid: str = Field(min_length=1)
    prefer: str = Field(min_length=1)
    examples: list[Example] = Field(min_length=1)
    # Counted in `pattern_hits` when set, on normalized text. None for a pattern no regex
    # can see (a pronoun that should have been dropped).
    regex: str | None = None

    @field_validator("regex")
    @classmethod
    def _compiles(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                re.compile(value)
            except re.error as exc:
                raise ValueError(f"regex does not compile: {exc}") from exc
        return value


class NativeExample(_Strict):
    """A short excerpt written natively in the language (never a translation), with its source."""

    domain: str = Field(min_length=1)  # matched against the request's domain
    genre: str = Field(min_length=1)  # what the text is, e.g. "insurance policy wording"
    text: str = Field(min_length=1)
    source: str = Field(min_length=1)  # the document's title and the part quoted
    url: str = Field(pattern=r"^https://")
    retrieved: date
    licence: str = Field(min_length=1)  # why it may be committed and shown


class SetPhrase(_Strict):
    """A fixed phrase of a genre, and the source construction it stands for."""

    replaces: str = Field(min_length=1)  # e.g. "shall apply mutatis mutandis"
    phrase: str = Field(min_length=1)  # in the pack's language; "…" marks an open slot
    found_in: str = Field(min_length=1)  # a native text of the genre that uses it


class GenreEntry(_Strict):
    """How one genre is written natively in the pack's language (PAR-234)."""

    set_phrases: list[SetPhrase] = Field(default_factory=list)
    # The ten digits the genre writes numbers with, 0 to 9; None = no convention.
    digits: str | None = None
    # What ends a list item: "" = nothing (an English ";" is dropped); None = no convention.
    list_item_end: str | None = None
    native_examples: list[NativeExample] = Field(default_factory=list)

    @field_validator("digits")
    @classmethod
    def _ten_digits_in_order(cls, value: str | None) -> str | None:
        if value is not None and [unicodedata.digit(c, None) for c in value] != list(range(10)):
            raise ValueError("digits must be the ten digits of one numeral system, 0 to 9")
        return value

    def render(self) -> str:
        """The set phrases as prompt lines; empty when the entry has none. The digits and
        the list-item ending are not in it: `locale_formatting` applies them by rule."""
        return "\n".join(f'- For "{p.replaces}", write "{p.phrase}"' for p in self.set_phrases)


class Review(_Strict):
    """Who checked the pack. Any status but ``unreviewed`` needs a reviewer and a date."""

    # self-reviewed: by a native speaker who works on the project, not an independent one.
    status: Literal["unreviewed", "self-reviewed", "reviewed"]
    reviewer: str | None = None
    reviewed_on: date | None = None

    @model_validator(mode="after")
    def _reviewed_has_reviewer(self) -> Self:
        if self.status != "unreviewed" and not (self.reviewer and self.reviewed_on):
            raise ValueError(f"a {self.status} pack needs a reviewer and a date")
        return self


class TranslationesePack(_Strict):
    """One language's pack, as its JSON file holds it."""

    language: str  # the profile's code
    version: int = Field(ge=1)  # bumped when the patterns or genre entries change
    review: Review
    patterns: list[Pattern] = Field(min_length=1)
    native_examples: list[NativeExample] = Field(default_factory=list)
    # By genre key (`TranslationRequest.genre`); a pack written before PAR-234 has none.
    genres: dict[str, GenreEntry] = Field(default_factory=dict)

    @field_validator("genres")
    @classmethod
    def _genre_keys(cls, value: dict[str, GenreEntry]) -> dict[str, GenreEntry]:
        for key in value:
            if not GENRE_KEY.fullmatch(key):
                raise ValueError(f"genre key {key!r} is not lowercase [a-z0-9_]")
        return value

    @field_validator("patterns")
    @classmethod
    def _unique_ids(cls, value: list[Pattern]) -> list[Pattern]:
        ids = [p.id for p in value]
        if len(set(ids)) != len(ids):
            raise ValueError(f"pattern ids repeat: {sorted({i for i in ids if ids.count(i) > 1})}")
        return value

    @property
    def sha256(self) -> str:
        """A hash of the pack's content (not of the file's layout).

        A pack with no genre entries hashes as it did before they existed (PAR-234), so the
        pack ids in earlier results still name the same content.
        """
        content = self.model_dump_json(exclude=None if self.genres else {"genres"})
        return hashlib.sha256(content.encode("utf-8")).hexdigest()

    @property
    def pack_id(self) -> str:
        """``th.v1@1a2b3c4d``: language, version and content hash, for reports."""
        return f"{self.language}.v{self.version}@{self.sha256[:8]}"

    def info(self) -> dict[str, str | int | list[str]]:
        """What a run manifest records about the pack."""
        return {
            "id": self.pack_id,
            "version": self.version,
            "status": self.review.status,
            "sha256": self.sha256,
            "patterns": len(self.patterns),
            "genres": sorted(self.genres),
        }

    def render(self) -> str:
        """The patterns as prompt lines: avoid, prefer and the first before/after pair."""
        lines = []
        for p in self.patterns:
            example = p.examples[0]
            lines.append(
                f"- Avoid {p.avoid}; prefer {p.prefer}. "
                f'Example: "{example.before}" → "{example.after}"'
            )
        return "\n".join(lines)

    def native_example_for(
        self,
        domain: str | None,
        genre: str | None = None,
        *,
        profile: LanguageProfile | None = None,
        exclude: Sequence[str] = (),
    ) -> NativeExample | None:
        """The one excerpt to show for a document (`native_examples_for`'s first), or None."""
        examples = self.native_examples_for(domain, genre, profile=profile, exclude=exclude)
        return next(iter(examples), None)

    def native_examples_for(
        self,
        domain: str | None,
        genre: str | None = None,
        *,
        profile: LanguageProfile | None = None,
        exclude: Sequence[str] = (),
    ) -> list[NativeExample]:
        """The excerpts that fit a document, best first.

        With a ``genre``: the genre entry's excerpts, those for ``domain`` first; none when
        the pack has no entry for the genre (an excerpt of another genre would teach the
        wrong conventions). Without one: the pack's excerpts for ``domain``; none with no
        domain.

        Leakage guard, like translation memory's: an excerpt that repeats a text in
        ``exclude`` (`repeats`, in ``profile``'s normalization) is left out.
        """
        if genre:
            entry = self.genres.get(genre)
            examples = entry.native_examples if entry is not None else []
            # Stable: the domain's own excerpts first, each group in the file's order.
            examples = sorted(examples, key=lambda e: e.domain != domain)
        elif domain:
            examples = [e for e in self.native_examples if e.domain == domain]
        else:
            return []
        if profile is None or not exclude:
            return list(examples)
        return [e for e in examples if not any(repeats(e.text, t, profile) for t in exclude)]


def repeats(excerpt: str, text: str, profile: LanguageProfile) -> bool:
    """True when `OVERLAP_CHARACTERS` characters in a row of ``excerpt`` (or all of a shorter
    one) are in ``text``, normalized and with whitespace left out: a PDF's line breaks must
    not hide a copy. A shorter ``text`` never counts, so a two-word test item that happens to
    be in an excerpt does not change which excerpt is shown."""
    words, inside = ("".join(profile.normalize(t).split()) for t in (excerpt, text))
    last = max(1, len(words) - OVERLAP_CHARACTERS + 1)
    return any(words[i : i + OVERLAP_CHARACTERS] in inside for i in range(last))


def parse_pack(text: str, code: str) -> TranslationesePack:
    """``text`` (a pack file) as a pack for language ``code``.

    Raises TranslationesePackError when it is not a valid pack or names another language.
    """
    try:
        pack = TranslationesePack.model_validate_json(text)
    except ValidationError as exc:
        raise TranslationesePackError(f"translationese pack {code}: {exc}") from exc
    if pack.language != code:
        raise TranslationesePackError(
            f"translationese pack {code}{PACK_SUFFIX} says language {pack.language!r}"
        )
    return pack


def load_pack(code: str, folder: Traversable | None = None) -> TranslationesePack | None:
    """Language ``code``'s pack from ``folder`` (default: the packs shipped here); None when
    the language has none, which means the general categories only."""
    if folder is None:
        return _shipped_pack(code)
    path = folder / f"{code}{PACK_SUFFIX}"
    if not path.is_file():
        return None
    return parse_pack(path.read_text(encoding="utf-8"), code)


@cache
def _shipped_pack(code: str) -> TranslationesePack | None:
    return load_pack(code, PACKS)


def shipped_languages() -> list[str]:
    """Codes of the languages with a shipped pack, sorted."""
    return sorted(
        entry.name.removesuffix(PACK_SUFFIX)
        for entry in PACKS.iterdir()
        if entry.is_file() and entry.name.endswith(PACK_SUFFIX)
    )


def packs_info() -> dict[str, dict[str, str | int | list[str]]]:
    """Every shipped pack's `TranslationesePack.info`, by language (for run manifests)."""
    info: dict[str, dict[str, str | int | list[str]]] = {}
    for code in shipped_languages():
        pack = load_pack(code)
        if pack is not None:
            info[code] = pack.info()
    return info


def pack_for(profile: LanguageProfile) -> TranslationesePack | None:
    """The shipped pack of ``profile``'s language, or None."""
    return load_pack(profile.code)


def pattern_counts(pack: TranslationesePack, profile: LanguageProfile, text: str) -> dict[str, int]:
    """Matches per counted pattern (those with a regex) in ``text``, normalized, by id."""
    normalized = profile.normalize(text)
    return {p.id: len(re.findall(p.regex, normalized)) for p in pack.patterns if p.regex}


def pattern_hits(pack: TranslationesePack, profile: LanguageProfile, text: str) -> int:
    """Matches of the pack's counted patterns in ``text`` (`pattern_counts`), summed."""
    return sum(pattern_counts(pack, profile, text).values())
