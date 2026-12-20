"""Translationese packs (PAR-219, epic PAR-217): a language's signs of translated text, as data.

The general kinds of translationese (`Category`) hold for every language; the naturalize
prompt lists them in its own words (`prompts/naturalize.v*.md`). A **pack** is optional, one
JSON file per language in this folder (``<code>.json``, the profile's code), and maps
concrete patterns of that language to those kinds: what to avoid, what to prefer, before/after
pairs, an optional regex to count hits (`pattern_hits`), and short native-written excerpts per
domain as style examples. A language with no file has no pack (`load_pack` returns None) and
the rewrite uses the general kinds only. No code branches on a language: the file is found by
the profile's code, as `profiles/registry.py` resolves languages (ADR 0004).

A pack starts ``unreviewed`` and is ``reviewed`` only with a native speaker's name and date;
results that used an unreviewed pack say so (`TranslationesePack.info`).

Regexes run on the profile's `normalize`d text, so they are written in normalized form
(`tests/unit/test_translationese_packs.py` checks each one finds its own "before" example).
"""

import hashlib
import re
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


class Review(_Strict):
    """Who checked the pack. ``reviewed`` needs a reviewer and a date."""

    status: Literal["unreviewed", "reviewed"]
    reviewer: str | None = None
    reviewed_on: date | None = None

    @model_validator(mode="after")
    def _reviewed_has_reviewer(self) -> Self:
        if self.status == "reviewed" and not (self.reviewer and self.reviewed_on):
            raise ValueError("a reviewed pack needs a reviewer and a date")
        return self


class TranslationesePack(_Strict):
    """One language's pack, as its JSON file holds it."""

    language: str  # the profile's code
    version: int = Field(ge=1)  # bumped when the patterns change
    review: Review
    patterns: list[Pattern] = Field(min_length=1)
    native_examples: list[NativeExample] = Field(default_factory=list)

    @field_validator("patterns")
    @classmethod
    def _unique_ids(cls, value: list[Pattern]) -> list[Pattern]:
        ids = [p.id for p in value]
        if len(set(ids)) != len(ids):
            raise ValueError(f"pattern ids repeat: {sorted({i for i in ids if ids.count(i) > 1})}")
        return value

    @property
    def sha256(self) -> str:
        """A hash of the pack's content (not of the file's layout)."""
        return hashlib.sha256(self.model_dump_json().encode("utf-8")).hexdigest()

    @property
    def pack_id(self) -> str:
        """``th.v1@1a2b3c4d``: language, version and content hash, for reports."""
        return f"{self.language}.v{self.version}@{self.sha256[:8]}"

    def info(self) -> dict[str, str | int]:
        """What a run manifest records about the pack."""
        return {
            "id": self.pack_id,
            "version": self.version,
            "status": self.review.status,
            "sha256": self.sha256,
            "patterns": len(self.patterns),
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

    def native_example_for(self, domain: str | None) -> NativeExample | None:
        """The first excerpt for ``domain``; None with no domain or none for it."""
        if not domain:
            return None
        return next((e for e in self.native_examples if e.domain == domain), None)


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


def packs_info() -> dict[str, dict[str, str | int]]:
    """Every shipped pack's `TranslationesePack.info`, by language (for run manifests)."""
    info: dict[str, dict[str, str | int]] = {}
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
