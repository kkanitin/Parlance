"""Markdown input (PAR-121): only the prose goes to the model, the structure stays as it is.

`MarkdownSource` splits a Markdown text into **prose slots** (heading text, paragraphs,
list item text, blockquote text, table cells) and a skeleton of everything else, kept
byte for byte: fenced code (mermaid included), HTML blocks and comments, link reference
definitions, thematic breaks, list markers, heading hashes, table pipes and the
separator row.

Inside a slot, inline structure is replaced by opaque tokens ``{{1}}``, ``{{2}}``, …
before the text reaches the model: code spans, link and image brackets with their URLs
(``[`` and ``](url)``; the link text and image alt text are translated), autolinks, bare
URLs and inline HTML. Emphasis (``**``, ``*``, ``_``) stays in the text, so the output
check sees the same markdown in source and output (`pipeline/output_check.py`). Tokens
use no square brackets (the prompt numbers segments as ``[n]``) and survive profile
normalisation and NFKC.

`MarkdownDocument.render` puts translations back. A translation must contain each of
its slot's tokens exactly once and no other token; otherwise `restore` raises
`MarkdownTokenError` and the caller keeps the source text for that slot (never broken
Markdown). A slot whose "translation" equals its own text is written back as it was in
the source, line breaks included, so rendering the untranslated slots gives the input
back unchanged.

The parser covers the GitHub-flavoured Markdown that project documentation uses; it is
line based, not a full CommonMark implementation. Language behaviour stays in the
profiles (ADR 0004): nothing here depends on the language.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field

from parlance.sources.base import Block, BlockKind, Document, DocumentSourceError

TOKEN_TEMPLATE = "{{{{{number}}}}}"  # noqa: S105 - a markup placeholder, not a password; -> {{1}}
TOKEN = re.compile(r"\{\{(\d+)\}\}")
# Raw text that already looks like a token cannot be told apart from one.
_TOKEN_LIKE = re.compile(r"\{\{\s*\d+\s*\}\}")


class MarkdownSourceError(DocumentSourceError):
    """The Markdown cannot be split safely (its prose already contains ``{{n}}``)."""


class MarkdownTokenError(ValueError):
    """A translation lost, repeated or invented an inline token."""


def token(number: int) -> str:
    return TOKEN_TEMPLATE.format(number=number)


@dataclass(frozen=True)
class ProseSlot:
    """One piece of prose the model translates.

    ``text`` is what the model sees: one line, inline structure replaced by tokens.
    ``tokens[n - 1]`` is the markup behind ``{{n}}``. ``raw`` is the slot's original
    source text, written back unchanged when the slot is not translated.
    """

    text: str
    tokens: tuple[str, ...]
    raw: str
    kind: BlockKind
    path: tuple[str, ...] = ()

    def restore(self, translation: str) -> str:
        """``translation`` with the tokens put back, on one line."""
        return restore(translation, self.tokens)

    @property
    def markdown(self) -> str:
        """The slot's source as one line of Markdown (the model text, tokens restored)."""
        return self.restore(self.text)


@dataclass
class MarkdownDocument:
    """A parsed Markdown text: literal skeleton parts and the prose slots between them."""

    parts: list[str | int] = field(default_factory=list)  # literal text, or a slot index
    slots: list[ProseSlot] = field(default_factory=list)

    def document(self, name: str = "<markdown>") -> Document:
        """One `Block` per slot, in order (the model-facing text, with tokens)."""
        blocks = [
            Block(
                kind=slot.kind,
                text=slot.text,
                path=list(slot.path),
                metadata={"markdown_slot": str(index)},
            )
            for index, slot in enumerate(self.slots)
        ]
        return Document(blocks=blocks, source_name=name)

    def render(self, translations: Sequence[str | None]) -> str:
        """The Markdown with each slot's translation (``None``: keep the source).

        A translation equal to the slot's own text keeps the source as written.
        Raises `MarkdownTokenError` for a translation whose tokens do not match.
        """
        if len(translations) != len(self.slots):
            raise ValueError(f"expected {len(self.slots)} translations, got {len(translations)}")
        out: list[str] = []
        for part in self.parts:
            if isinstance(part, str):
                out.append(part)
                continue
            slot, translation = self.slots[part], translations[part]
            if translation is None or translation == slot.text:
                out.append(slot.raw)
            else:
                out.append(slot.restore(translation))
        return "".join(out)

    def add_literal(self, text: str) -> None:
        if text:
            self.parts.append(text)

    def add_slot(self, raw: str, kind: BlockKind, path: Sequence[str]) -> None:
        """A slot for ``raw`` prose, or a literal when it has no text after protecting."""
        text, tokens = protect(" ".join(raw.split()))
        if not text.strip():
            self.add_literal(raw)
            return
        self.parts.append(len(self.slots))
        self.slots.append(ProseSlot(text, tokens, raw, kind, tuple(path)))


# --- inline protection ------------------------------------------------------------

_CODE_SPAN = r"(?P<code>(?P<ticks>`+).+?(?P=ticks))"
_LINK = (
    r"(?P<link>(?P<bang>!?)\[(?P<label>(?:[^\[\]]|\[[^\[\]]*\])*)\]"
    r"(?P<target>\((?:[^()\s]|\([^()]*\))*(?:\s+\"[^\"]*\")?\)|\[[^\[\]]*\]))"
)
_AUTOLINK = r"(?P<autolink><(?:https?|mailto):[^>\s]+>)"
_HTML = r"(?P<html></?[A-Za-z][A-Za-z0-9-]*(?:\s[^<>]*)?/?>|<!--.*?-->)"
_URL = r"(?P<url>https?://[^\s<>()]+[^\s<>().,;:!?'\"])"
_INLINE = re.compile("|".join((_CODE_SPAN, _LINK, _AUTOLINK, _HTML, _URL)))


def protect(text: str) -> tuple[str, tuple[str, ...]]:
    """``text`` with inline structure replaced by ``{{n}}`` tokens, and the tokens' markup."""
    if _TOKEN_LIKE.search(text):
        raise MarkdownSourceError(f"prose already contains a {{{{n}}}} token: {text[:60]!r}")
    tokens: list[str] = []
    return _protect(text, tokens), tuple(tokens)


def _protect(text: str, tokens: list[str]) -> str:
    def add(markup: str) -> str:
        tokens.append(markup)
        return token(len(tokens))

    out: list[str] = []
    position = 0
    for match in _INLINE.finditer(text):
        out.append(text[position : match.start()])
        position = match.end()
        if match.group("link"):
            opening = add(f"{match.group('bang')}[")
            label = _protect(match.group("label"), tokens)
            closing = add(f"]{match.group('target')}")
            out.append(f"{opening}{label}{closing}")
        else:
            out.append(add(match.group(0)))
    out.append(text[position:])
    return "".join(out)


def restore(translation: str, tokens: Sequence[str]) -> str:
    """Put the markup back; every token must appear exactly once."""
    found = [int(number) for number in TOKEN.findall(translation)]
    expected = list(range(1, len(tokens) + 1))
    if sorted(found) != expected:
        missing = sorted(set(expected) - set(found))
        extra = sorted({n for n in found if found.count(n) > 1 or n not in expected})
        raise MarkdownTokenError(f"inline tokens do not match: missing {missing}, extra {extra}")
    restored = TOKEN.sub(lambda m: tokens[int(m.group(1)) - 1], translation)
    return " ".join(restored.split())


# --- block parsing ----------------------------------------------------------------

_FENCE = re.compile(r"^( {0,3})(`{3,}|~{3,})")
_HEADING = re.compile(r"^( {0,3}#{1,6}[ \t]+)(.*?)([ \t]+#+[ \t]*)?$")
_LIST_ITEM = re.compile(r"^([ \t]*(?:[-*+]|\d{1,9}[.)])[ \t]+)(\S.*)$")
_QUOTE = re.compile(r"^( {0,3}>[ \t]?)(.*)$")
_THEMATIC_BREAK = re.compile(r"^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$")
_LINK_DEFINITION = re.compile(r"^ {0,3}\[[^\]]+\]:\s")
_HTML_BLOCK = re.compile(r"^ {0,3}</?[A-Za-z][A-Za-z0-9-]*(?:[\s/>]|$)")
_TABLE_ROW = re.compile(r"^ {0,3}\|")
_TABLE_SEPARATOR = re.compile(r"^ {0,3}\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)*\|?[ \t]*$")
_CELL_SPLIT = re.compile(r"(?<!\\)\|")


class MarkdownSource:
    """A Markdown text as a `Source`; `parse` gives the skeleton to render translations."""

    def __init__(self, text: str, name: str = "<markdown>") -> None:
        self._text = text
        self._name = name

    def parse(self) -> MarkdownDocument:
        return parse_markdown(self._text)

    def load(self) -> Document:
        return self.parse().document(self._name)


def parse_markdown(text: str) -> MarkdownDocument:
    """Split ``text`` into literal parts and prose slots (see the module docstring)."""
    parser = _Parser(text.splitlines(keepends=True))
    parser.run()
    return parser.result


@dataclass
class _Parser:
    lines: list[str]
    result: MarkdownDocument = field(default_factory=MarkdownDocument)
    headings: list[tuple[int, str]] = field(default_factory=list)  # (level, text)
    index: int = 0

    @property
    def path(self) -> list[str]:
        return [text for _, text in self.headings]

    def run(self) -> None:
        while self.index < len(self.lines):
            line = self.lines[self.index]
            body = line.rstrip("\r\n")
            if not body.strip():
                self._literal_line()
            elif _FENCE.match(body):
                self._fence()
            elif body.lstrip().startswith("<!--"):
                self._comment()
            elif _HTML_BLOCK.match(body):
                self._until_blank()
            elif _THEMATIC_BREAK.match(body) or _LINK_DEFINITION.match(body):
                self._literal_line()
            elif match := _HEADING.match(body):
                self._heading(match)
            elif _TABLE_ROW.match(body) and self._next_is_separator():
                self._table()
            elif match := _LIST_ITEM.match(body):
                self._prefixed(match.group(1), line[len(match.group(1)) :], "list_item")
            elif match := _QUOTE.match(body):
                self._quote()
            else:
                self._paragraph()

    # -- helpers

    def _literal_line(self) -> None:
        self.result.add_literal(self.lines[self.index])
        self.index += 1

    def _fence(self) -> None:
        opening = _FENCE.match(self.lines[self.index].rstrip("\r\n"))
        assert opening is not None  # noqa: S101 - narrows the type for mypy; an invariant, not input validation
        marker = opening.group(2)
        start = self.index
        self.index += 1
        closing = re.compile(rf"^ {{0,3}}{re.escape(marker[0])}{{{len(marker)},}}[ \t]*$")
        while self.index < len(self.lines):
            closed = closing.match(self.lines[self.index].rstrip("\r\n"))
            self.index += 1
            if closed:
                break
        self.result.add_literal("".join(self.lines[start : self.index]))

    def _comment(self) -> None:
        start = self.index
        while self.index < len(self.lines):
            self.index += 1
            if "-->" in self.lines[self.index - 1]:
                break
        self.result.add_literal("".join(self.lines[start : self.index]))

    def _until_blank(self) -> None:
        start = self.index
        while self.index < len(self.lines) and self.lines[self.index].strip():
            self.index += 1
        self.result.add_literal("".join(self.lines[start : self.index]))

    def _starts_block(self, body: str) -> bool:
        """A line that ends a paragraph and starts something else."""
        return bool(
            not body.strip()
            or _FENCE.match(body)
            or _HEADING.match(body)
            or _THEMATIC_BREAK.match(body)
            or _LIST_ITEM.match(body)
            or _QUOTE.match(body)
            or _HTML_BLOCK.match(body)
            or body.lstrip().startswith("<!--")
            or _TABLE_ROW.match(body)
        )

    def _next_is_separator(self) -> bool:
        following = self.index + 1
        return following < len(self.lines) and bool(
            _TABLE_SEPARATOR.match(self.lines[following].rstrip("\r\n"))
        )

    def _continuation(self) -> int:
        """Index after the lines that continue the current paragraph-like block."""
        end = self.index + 1
        while end < len(self.lines) and not self._starts_block(self.lines[end].rstrip("\r\n")):
            end += 1
        return end

    def _slot_with_newline(self, raw: str, kind: BlockKind) -> None:
        """A slot for ``raw`` (its last line break stays literal, so output keeps it)."""
        stripped = raw.rstrip("\r\n")
        self.result.add_slot(stripped, kind, self.path)
        self.result.add_literal(raw[len(stripped) :])

    # -- blocks

    def _heading(self, match: re.Match[str]) -> None:
        line = self.lines[self.index]
        prefix, text, suffix = match.group(1), match.group(2), match.group(3) or ""
        level = prefix.count("#")
        self.headings = [(lv, t) for lv, t in self.headings if lv < level]
        kind: BlockKind = "title" if level == 1 else "heading"
        self.result.add_literal(prefix)
        if text:
            self.result.add_slot(text, kind, self.path)
        self.headings.append((level, " ".join(text.split())))
        self.result.add_literal(suffix + line[len(line.rstrip("\r\n")) :])
        self.index += 1

    def _prefixed(self, prefix: str, first: str, kind: BlockKind) -> None:
        """A list item: the marker stays literal, its text (and continuation) is a slot."""
        end = self._continuation()
        raw = first + "".join(self.lines[self.index + 1 : end])
        self.result.add_literal(prefix)
        self._slot_with_newline(raw, kind)
        self.index = end

    def _quote(self) -> None:
        """A blockquote, one slot per paragraph inside it; the ``>`` markers stay."""
        while self.index < len(self.lines):
            match = _QUOTE.match(self.lines[self.index].rstrip("\r\n"))
            if not match:
                return
            line = self.lines[self.index]
            content = line[len(match.group(1)) :]
            self.result.add_literal(match.group(1))
            if content.strip():
                self._slot_with_newline(content, "paragraph")
            else:
                self.result.add_literal(content)
            self.index += 1

    def _paragraph(self) -> None:
        end = self._continuation()
        self._slot_with_newline("".join(self.lines[self.index : end]), "paragraph")
        self.index = end

    def _table(self) -> None:
        row = 0
        while self.index < len(self.lines) and _TABLE_ROW.match(self.lines[self.index]):
            line = self.lines[self.index]
            body = line.rstrip("\r\n")
            if row == 1:  # the separator row
                self.result.add_literal(line)
            else:
                self._table_row(body)
                self.result.add_literal(line[len(body) :])
            row += 1
            self.index += 1

    def _table_row(self, body: str) -> None:
        # A pipe inside a code span does not separate cells: split outside code spans only.
        protected, tokens = protect_code_spans(body)
        cells = _CELL_SPLIT.split(protected)
        for number, cell in enumerate(cells):
            if number:
                self.result.add_literal("|")
            raw = restore_code_spans(cell, tokens)
            stripped = raw.strip()
            if not stripped:
                self.result.add_literal(raw)
                continue
            leading = raw[: len(raw) - len(raw.lstrip())]
            trailing = raw[len(raw.rstrip()) :]
            self.result.add_literal(leading)
            self.result.add_slot(stripped, "table_cell", self.path)
            self.result.add_literal(trailing)


_CODE_ONLY = re.compile(_CODE_SPAN)
_CODE_MARK = "\x00{}\x00"
_CODE_MARK_PATTERN = re.compile("\x00(\\d+)\x00")


def protect_code_spans(text: str) -> tuple[str, list[str]]:
    spans: list[str] = []

    def mark(match: re.Match[str]) -> str:
        spans.append(match.group(0))
        return _CODE_MARK.format(len(spans) - 1)

    return _CODE_ONLY.sub(mark, text), spans


def restore_code_spans(text: str, spans: list[str]) -> str:
    return _CODE_MARK_PATTERN.sub(lambda m: spans[int(m.group(1))], text)
