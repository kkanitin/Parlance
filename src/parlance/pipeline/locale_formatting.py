"""Locale formatting by rule (PAR-236): write numbers and list endings as the genre does.

Some signs of translation are formatting, which a rule fixes more surely than a prompt. The
genre entry of the target language's pack (`profiles.translationese.GenreEntry`) says which
digits the genre writes and what ends a list item; an entry with neither, a genre with no
entry and a language with no pack give no formatter (`formatter_for` returns None), and the
text stays as the model wrote it. Nothing here names a language.

The pipeline formats each answer as it arrives (draft, refined segment, naturalize rewrite),
so every check, the L1 gates included, reads the text the user gets.

What must stay as written is protected here, because the gates cannot see all of it: they
fold every script's digits to ASCII, so ``POL-๒๐๒๔`` passes for ``POL-2024``. When in doubt a
number is left alone: one Arabic number too many is a blemish, a changed code is an error.

- markup, links, code and placeholders (`scoring.format_gate.protected_spans`, and the wider
  patterns below: the gate's own are for comparing two texts, so they match less);
- digits that touch a Latin letter, directly or through punctuation (``POL-2024-000123``,
  ``ISO9001``, ``USD1,234.50``, ``12-AB/2567``): the whole run up to a space, a letter of
  another script, a bracket, a table bar or a tag. A number that a space separates from a
  Latin word (``ISO 9001``) is an ordinary number.

Code can start in one segment and end in another, so the protected parts are worked out on
the whole answer and then applied to each segment (`format_parts`).
"""

import re
import unicodedata
from collections.abc import Collection, Sequence
from dataclasses import dataclass

from parlance.models import LocaleFormattingReport
from parlance.profiles import LanguageProfile
from parlance.profiles.translationese import GenreEntry, pack_for
from parlance.scoring.format_gate import protected_spans

_DIGIT = re.compile(r"\d")  # any script's decimal digits

# --- What keeps its digits ---

_LATIN = "A-Za-zÀ-ÖØ-öø-ɏḀ-ỿＡ-Ｚａ-ｚ"
_LATIN_LETTER = re.compile(rf"[{_LATIN}]")
# Latin letters, digits and what can join them in a code or an amount: ASCII punctuation but
# "[", "]" and "|" (a footnote, a link's text, a table cell), and other scripts' and Unicode's
# dashes and slashes.
_CODE = re.compile(rf"[{_LATIN}\d!-/:-@\\^-`{{}}~\u00ad\u2010-\u2015\u2044\u2060\u2212－／．＿＃]+")
# Splits a run of code characters: the letters of a tag or entity belong to no code.
_TAG_OR_ENTITY = re.compile(
    r"</?[A-Za-z][\w:-]*\b[^<>]*>|&(?:#\d+|#x[0-9a-f]+|[a-z][a-z0-9]*);", re.IGNORECASE
)
# A URL's characters, up to a parenthesis it did not open (two levels deep).
_URL_REST = r"(?:[^\s<>()\"|]|\((?:[^\s<>()]|\([^\s<>()]*\))*\))+"
_KEEPS_DIGITS = (
    re.compile(rf"(?<![A-Za-z\d.+-])[A-Za-z][A-Za-z\d.+-]*://{_URL_REST}"),  # any scheme
    re.compile(rf"(?<![A-Za-z\d.-])(?:[A-Za-z\d-]+\.)+[A-Za-z]{{2,}}[/?#]{_URL_REST}"),  # a.org/5
    re.compile(rf"(?<=\]\(){_URL_REST}"),  # a Markdown link's destination, relative or not
    re.compile(r"\{\{[^{}]*\}\}"),  # {{ amount | round(2) }}
    # A placeholder's name, type and format, up to its end or an ICU branch's text.
    re.compile(r"\{\s*[A-Za-z\d_.]*\s*[,:!][^{}]*(?=[{}])"),
)

# --- Code, over segment breaks ---

# A fence whose line breaks were lost, or with no end (then to the end of the text).
_OPEN_FENCE = re.compile(r"(`{3,}|~{3,}).*?(?:\1[`~]*|\Z)", re.DOTALL)
# A code span may wrap over lines, not over a blank one.
_CODE_SPAN = re.compile(r"(?<!`)(`+)(?!`)(?:(?!\n[ \t]*\n).)+?(?<!`)\1(?!`)", re.DOTALL)

# --- List endings ---

# Semicolons with something before them on the line; "|" would be an empty table cell.
_SEMICOLONS = re.compile(r"(?<=[^\s;；|])[ \t]*[;；](?:[ \t]*[;；])*(?P<gap>[ \t]*)")
_CLOSING = r"(?:(?:</[A-Za-z][\w:-]*>|\*\*?|__?|~~)[ \t]*)*"
_LINE_END = re.compile(rf"\s*\Z|[ \t]*{_CLOSING}(?:\r?\n|\Z)")
_CELL_END = re.compile(r"</(?:li|p|div|td|th|dt|dd)\s*>|\|", re.IGNORECASE)
_WORD = re.compile(r"[ \t]*([^\s\d()<>|*_.,:;；]+)")
# (1), (85/3), (ก), (iv) and 1. or ก) before a space.
_IN_PARENTHESES = r"\((?:\d{1,3}(?:/\d{1,3})?|[ivxlcdm]{1,6}|[A-Za-z]{1,2}|[^\W\dA-Za-z_])\)"
_WITH_POINT = r"(?:\d{1,3}|[^\W\d_])[.)](?=\s)"
_MARKER = re.compile(rf"\s*(?:{_IN_PARENTHESES}|{_WITH_POINT})")
# A marker with text after it. Not one after a number: "มาตรา 5 (1)" is a reference.
_ITEM = re.compile(rf"(?:(?:^|[^\d\s])\s*{_IN_PARENTHESES}|(?:^|[^\d\s]\s+){_WITH_POINT})(?=\s*\S)")


@dataclass(frozen=True)
class FormattedText:
    """A text after the rule, and how much the rule changed."""

    text: str
    digits_changed: int = 0  # digit characters
    list_ends_changed: int = 0


def format_text(
    text: str, entry: GenreEntry, function_words: frozenset[str] = frozenset()
) -> FormattedText:
    """``text`` with ``entry``'s digits and list-item ending; unchanged where it has none.

    An ending is only ever replaced: an item the model ended with no ";" gets nothing added,
    and a ";" between clauses stays. A ";" ends an item at the end of a line, table cell or
    list tag, and before the next item's marker, also with one of the language's
    ``function_words`` between ("; and (3)").
    """
    return format_parts([text], [0], entry, function_words)[0]


def format_parts(
    parts: Sequence[str],
    blocks: Sequence[int],
    entry: GenreEntry,
    function_words: frozenset[str] = frozenset(),
) -> list[FormattedText]:
    """`format_text` on each of one text's ``parts``, protecting what spans several.

    ``blocks`` is each part's paragraph: a code span does not run over two of them.
    """
    offsets, whole = [], ""
    for index, part in enumerate(parts):
        if index:
            whole += " " if blocks[index] == blocks[index - 1] else "\n\n"
        offsets.append(len(whole))
        whole += part
    markup = _offsets(_markup(whole))
    keeps_digits = markup | _offsets(_codes(whole))
    return [
        _format(part, offset, entry, function_words, markup=markup, keeps_digits=keeps_digits)
        for part, offset in zip(parts, offsets, strict=True)
    ]


def _format(
    text: str,
    offset: int,
    entry: GenreEntry,
    function_words: frozenset[str],
    *,
    markup: set[int],
    keeps_digits: set[int],
) -> FormattedText:
    """One part, which starts at ``offset`` of the text the protected offsets are in."""
    changed = {"digits": 0, "ends": 0}

    def digit(match: re.Match[str]) -> str:
        written = match.group()
        if entry.digits is None or offset + match.start() in keeps_digits:
            return written
        native = entry.digits[unicodedata.decimal(written)]
        changed["digits"] += native != written
        return native

    def ending(match: re.Match[str]) -> str:
        written = match.group()
        span = range(offset + match.start(), offset + match.end())
        if entry.list_item_end is None or not markup.isdisjoint(span):
            return written
        gap = _gap_after(match, function_words)
        if gap is None:
            return written
        if gap and not match["gap"] and entry.list_item_end:
            gap = ""  # the genre's own mark already parts the two items
        new = entry.list_item_end + gap
        changed["ends"] += new != written
        return new

    # Digits first: one character for one, so the protected offsets still hold.
    formatted = _SEMICOLONS.sub(ending, _DIGIT.sub(digit, text))
    return FormattedText(formatted, changed["digits"], changed["ends"])


def _gap_after(match: re.Match[str], function_words: frozenset[str]) -> str | None:
    """The space to keep after semicolons that end a list item; None when they do not."""
    text, end, gap = match.string, match.end(), match["gap"]
    if _LINE_END.match(text, end):
        return ""
    if _CELL_END.match(text, end):
        return gap
    word = _WORD.match(text, end)
    if word is not None and word[1].casefold() in function_words:
        end = word.end()
        if _LINE_END.match(text, end):
            return gap or " "
    if _MARKER.match(text, end) is None:
        return None
    before = text[: match.start()]
    item = before[max(before.rfind(c) for c in "\n;；") + 1 :].strip()
    return (gap or " ") if _ITEM.search(item) else None


def _markup(text: str) -> list[tuple[int, int]]:
    """Spans the rule may not touch at all."""
    code = [m.span() for pattern in (_OPEN_FENCE, _CODE_SPAN) for m in pattern.finditer(text)]
    return protected_spans(text) + code


def _codes(text: str) -> list[tuple[int, int]]:
    """Spans whose digits stay, but where a ";" can still end an item."""
    spans = [m.span() for pattern in _KEEPS_DIGITS for m in pattern.finditer(text)]
    # Blanked one for one, so the offsets hold.
    plain = _TAG_OR_ENTITY.sub(lambda match: " " * len(match.group()), text)
    spans += [m.span() for m in _CODE.finditer(plain) if _LATIN_LETTER.search(m.group())]
    return spans


def _offsets(spans: list[tuple[int, int]]) -> set[int]:
    return {offset for start, end in spans for offset in range(start, end)}


class LocaleFormatter:
    """One translation's genre entry, and what the rule changed in it so far."""

    def __init__(
        self,
        entry: GenreEntry,
        report: LocaleFormattingReport,
        function_words: frozenset[str] = frozenset(),
    ) -> None:
        self._entry = entry
        self._function_words = function_words
        self.report = report

    def apply(self, text: str) -> str:
        """``text`` formatted; its changes are added to `report`."""
        return self.apply_parts([text], [0])[0]

    def apply_parts(
        self, parts: Sequence[str], blocks: Sequence[int], only: Collection[int] | None = None
    ) -> list[str]:
        """One text's ``parts`` formatted (`format_parts`); changes are added to `report`.

        ``only``: the indexes to format. The rest come back as they are and only tell what
        the others are part of.
        """
        results = format_parts(parts, blocks, self._entry, self._function_words)
        texts = list(parts)
        for index, result in enumerate(results):
            if only is None or index in only:
                texts[index] = result.text
                self.report.digits_changed += result.digits_changed
                self.report.list_ends_changed += result.list_ends_changed
        return texts


def formatter_for(target: LanguageProfile, genre: str | None) -> LocaleFormatter | None:
    """The formatter for ``genre`` in ``target``; None when there is nothing to format by."""
    pack = pack_for(target)
    if genre is None or pack is None:
        return None
    entry = pack.genres.get(genre)
    if entry is None or (entry.digits is None and entry.list_item_end is None):
        return None
    report = LocaleFormattingReport(genre=genre, pack=pack.pack_id, pack_status=pack.review.status)
    return LocaleFormatter(entry, report, target.function_words())
