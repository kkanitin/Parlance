"""Locale formatting by rule (PAR-236): write numbers and list endings as the genre does.

Some signs of translation are formatting, which a rule fixes more surely than a prompt. The
genre entry of the target language's pack (`profiles.translationese.GenreEntry`) says which
digits the genre writes and what ends a list item; an entry with neither, a genre with no
entry and a language with no pack give no formatter (`formatter_for` returns None), and the
text stays as the model wrote it. Nothing here names a language.

The pipeline formats each answer as it arrives (draft, refined segment, naturalize rewrite),
so every check, the L1 gates included, reads the text the user gets.

What must stay as written is protected here, because the gates cannot see all of it: they
fold every script's digits to ASCII, so ``POL-๒๐๒๔`` passes for ``POL-2024``.

- markup, links, code and placeholders (`scoring.format_gate.protected_spans`);
- a token with a Latin letter in it (``POL-2024-000123``, ``ISO9001``, ``12-AB/2567``). A
  number that a space separates from a Latin word (``ISO 9001``) is an ordinary number.
"""

import re
import unicodedata
from dataclasses import dataclass

from parlance.models import LocaleFormattingReport
from parlance.profiles import LanguageProfile
from parlance.profiles.translationese import GenreEntry, pack_for
from parlance.scoring.format_gate import protected_spans

_CODE = re.compile(r"[A-Za-z\d]+(?:[-/._:@+][A-Za-z\d]+)*")
_LATIN_LETTER = re.compile(r"[A-Za-z]")
_DIGIT = re.compile(r"\d")  # any script's decimal digits
# Semicolons that end a line (or the text) with something before them on it.
_LIST_END = re.compile(r"(?<=[^\s;；])[ \t]*[;；][;； \t]*(?=\r?\n|\Z)")


@dataclass(frozen=True)
class FormattedText:
    """A text after the rule, and how much the rule changed."""

    text: str
    digits_changed: int = 0  # digit characters
    list_ends_changed: int = 0


def format_text(text: str, entry: GenreEntry) -> FormattedText:
    """``text`` with ``entry``'s digits and list-item ending; unchanged where it has none.

    An ending is only ever replaced: an item the model ended with no ";" gets nothing added,
    and a ";" inside a line stays.
    """
    protected = _protected(text)
    changed = {"digits": 0, "ends": 0}

    def digit(match: re.Match[str]) -> str:
        written = match.group()
        if entry.digits is None or match.start() in protected:
            return written
        native = entry.digits[unicodedata.decimal(written)]
        changed["digits"] += native != written
        return native

    def ending(match: re.Match[str]) -> str:
        written = match.group()
        if entry.list_item_end is None or not protected.isdisjoint(range(*match.span())):
            return written
        changed["ends"] += entry.list_item_end != written
        return entry.list_item_end

    # Digits first: one character for one, so the protected offsets still hold.
    formatted = _LIST_END.sub(ending, _DIGIT.sub(digit, text))
    return FormattedText(formatted, changed["digits"], changed["ends"])


def _protected(text: str) -> set[int]:
    """Offsets of the characters the rule may not touch."""
    spans = protected_spans(text)
    spans += [m.span() for m in _CODE.finditer(text) if _LATIN_LETTER.search(m.group())]
    return {offset for start, end in spans for offset in range(start, end)}


class LocaleFormatter:
    """One translation's genre entry, and what the rule changed in it so far."""

    def __init__(self, entry: GenreEntry, report: LocaleFormattingReport) -> None:
        self._entry = entry
        self.report = report

    def apply(self, text: str) -> str:
        """``text`` formatted; its changes are added to `report`."""
        result = format_text(text, self._entry)
        self.report.digits_changed += result.digits_changed
        self.report.list_ends_changed += result.list_ends_changed
        return result.text


def formatter_for(target: LanguageProfile, genre: str | None) -> LocaleFormatter | None:
    """The formatter for ``genre`` in ``target``; None when there is nothing to format by."""
    pack = pack_for(target)
    if genre is None or pack is None:
        return None
    entry = pack.genres.get(genre)
    if entry is None or (entry.digits is None and entry.list_item_end is None):
        return None
    report = LocaleFormattingReport(genre=genre, pack=pack.pack_id, pack_status=pack.review.status)
    return LocaleFormatter(entry, report)
