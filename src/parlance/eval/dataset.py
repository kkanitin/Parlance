"""Evaluation test sets (JSONL, one item per line)."""

import hashlib
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from parlance.glossary.matcher import GlossaryMatcher
from parlance.models import GlossaryTerm
from parlance.profiles import get_profile, resolve_register

ReviewStatus = Literal["pending", "approved", "fixed"]
# A BCP-47 locale with a region or other subtag: `en-US`, `pt-BR`, `zh-Hant-TW`.
_LOCALE = re.compile(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})+")


class EvalItem(BaseModel):
    """One test segment with its human reference."""

    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)

    id: str
    source_lang: str
    target_lang: str
    source_locale: str | None = None
    target_locale: str | None = None
    domain: str
    doc_id: str
    context_before: str = ""
    source: str
    reference: str
    register_id: str | None = Field(default=None, alias="register")  # target profile register
    expected_terms: list[str] = Field(default_factory=list)  # glossary term_ids
    origin: Literal["public", "synthetic"]
    # Native-speaker review of reference and expected_terms (public sets). Rejected
    # items are removed from the set, so they never appear here. None = not reviewed
    # as part of a review process (synthetic fixtures).
    review_status: ReviewStatus | None = None

    @property
    def pair_label(self) -> str:
        return f"{self.source_lang}->{self.target_lang}"


class DatasetError(ValueError):
    """Malformed test set; message names the line."""


def load_dataset(path: Path) -> list[EvalItem]:
    """Parse and validate a JSONL test set. Fails on the first bad line."""
    items: list[EvalItem] = []
    seen: set[str] = set()
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip():
            continue
        try:
            item = EvalItem.model_validate_json(line)
            resolve_register(get_profile(item.target_lang), item.register_id)
        except (ValidationError, ValueError) as exc:
            raise DatasetError(f"{path}:{line_no}: {exc}") from exc
        if item.id in seen:
            raise DatasetError(f"{path}:{line_no}: duplicate id {item.id}")
        seen.add(item.id)
        items.append(item)
    return items


def parse_locales(values: Sequence[str]) -> dict[str, str]:
    """``eval --target-locale`` values (``en-US``) as {language: locale}; ValueError when bad.

    Each value must be a known language's code plus at least one subtag, at most one per
    language: the language is what an item's target has to match for the locale to apply.
    """
    locales: dict[str, str] = {}
    for value in values:
        language, _, rest = value.strip().partition("-")
        if not rest or not _LOCALE.fullmatch(value.strip()):
            raise ValueError(f"{value!r} is not a locale such as en-US")
        code = get_profile(language).code  # UnknownLanguageError (a ValueError) if unknown
        if code in locales:
            raise ValueError(f"two locales for {code}: {locales[code]} and {value.strip()}")
        locales[code] = value.strip()
    return locales


def with_target_locales(items: Sequence[EvalItem], locales: Mapping[str, str]) -> list[EvalItem]:
    """``items`` whose target is in a language of ``locales`` and sets no locale, given it.

    Only the target: a locale is a convention of the output. (Telling Sonnet the English
    source of en→th is en-US made it write Arabic digits in the Thai, PAR-208.) The test
    set's own locales win, so a set that names its locales is run as written.
    """
    return [
        item.model_copy(
            update={"target_locale": item.target_locale or locales.get(item.target_lang)}
        )
        for item in items
    ]


def dataset_sha256(path: Path) -> str:
    """Content hash recorded in each run manifest."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def label_problems(items: list[EvalItem], terms: list[GlossaryTerm]) -> list[str]:
    """Data-quality checks on expected_terms labels.

    Reports term_ids that are not in the glossary for the item's direction, and
    labelled terms the matcher cannot find in the source (likely a labelling error).
    """
    problems: list[str] = []
    for item in items:
        direction = [
            t
            for t in terms
            if (t.source_lang, t.target_lang, t.domain)
            == (item.source_lang, item.target_lang, item.domain)
        ]
        known = {t.term_id: t for t in direction}
        unknown = [tid for tid in item.expected_terms if tid not in known]
        if unknown:
            problems.append(f"{item.id}: unknown term ids {unknown}")
        matcher = GlossaryMatcher(direction, get_profile(item.source_lang))
        found = {t.term_id for t in matcher.find_terms(item.source)}
        not_in_source = [tid for tid in item.expected_terms if tid in known and tid not in found]
        if not_in_source:
            problems.append(f"{item.id}: expected terms not found in source {not_in_source}")
    return problems
