"""Clause-level alignment of a regulatory text's two language versions.

Thai laws and regulator notifications are numbered (Act: "Section 8" /
"มาตรา ๘"; notification: "Clause 8" / "ข้อ ๘"; items "(1)" / "(๑)"), and the
official translation keeps that numbering. Aligning on the numbers is exact
where automatic sentence alignment would guess. A clause (or section) becomes
one segment per numbered item when both versions have the same items, and one
whole-clause segment otherwise.

The markers belong to the *document format* (Act, notification), so they live
here as `DocumentFormat` values rather than in the language profiles.
"""

import re
from dataclasses import dataclass, field

from parlance.corpus.extraction import extraction_problems
from parlance.corpus.manifest import FormatName
from parlance.sources.text import join_lines

_THAI_DIGITS = str.maketrans("๐๑๒๓๔๕๖๗๘๙", "0123456789")
_DIGITS = "[0-9๐-๙]"
_NUMBER = re.compile(f"{_DIGITS}+")

MIN_SEGMENT_CHARS = 8
# Character-length ratio (second language / first) outside this range means
# the two sides almost certainly do not say the same thing.
LENGTH_RATIO_BOUNDS = (0.3, 2.5)
# A clause this short that says "(repealed)" is a placeholder, not text to translate.
REPEALED_MAX_CHARS = 80


def arabic_digits(text: str) -> str:
    return text.translate(_THAI_DIGITS)


@dataclass(frozen=True)
class DocumentFormat:
    """Line-start patterns of one language version of a document format."""

    unit_prefix: str  # "c" for clause, "s" for section; used in segment labels
    clause: re.Pattern[str]  # groups: number, sub (optional), rest
    item: re.Pattern[str]  # groups: number, rest
    heading: re.Pattern[str]  # chapter / part headings, dropped
    end: re.Pattern[str]  # signature block or schedule; everything after it is dropped
    page_furniture: re.Pattern[str]  # running headers / page numbers, dropped
    repealed: re.Pattern[str]  # marks a repealed clause kept as a placeholder
    # False for an amending Act, which quotes only the sections it changes
    # (5/1, 30/1, 69, ...): numbers then only have to increase.
    sequential: bool = True
    quote_chars: str = ""  # stripped from both ends of a segment (quoted sections)


def _numbered(word: str, opening: str = "") -> re.Pattern[str]:
    return re.compile(
        rf"^\s*{opening}{word}\s*(?P<number>{_DIGITS}+)(?:/(?P<sub>{_DIGITS}+))?\.?(?=\s|$)(?P<rest>.*)$"
    )


# "(1) (A) and (B)" at a line start is a wrapped cross-reference, not item (1).
_ITEM = re.compile(rf"^\s*\((?P<number>{_DIGITS}+)\)(?!\s*\()(?P<rest>.*)$")
_EN_HEADING = re.compile(r"^\s*(?:Chapter|Part)\s+\d+\b")
_TH_HEADING = re.compile(rf"^\s*(?:หมวด|ส่วนที่)\s*{_DIGITS}+")
_EN_REPEALED = re.compile(r"\((?:R|r)epealed\)")
_TH_REPEALED = re.compile(r"\(ยกเลิก\)")
_TH_PAGE_NUMBER = re.compile(rf"^\s*(?:-\s*)?{_DIGITS}+(?:\s*-)?\s*$|^\s*หน้า\s+{_DIGITS}+")

FORMATS: dict[FormatName, dict[str, DocumentFormat]] = {
    "notification": {
        "en": DocumentFormat(
            unit_prefix="c",
            clause=_numbered("Clause"),
            item=_ITEM,
            heading=_EN_HEADING,
            end=re.compile(r"^\s*(?:Notified|Given)\s+on\b"),
            page_furniture=re.compile(
                r"^\s*(?:\[Translation\]|\(Translation\)|Page\s+\d+(?:\s+of\s+\d+)?)\s*$"
            ),
            repealed=_EN_REPEALED,
        ),
        "th": DocumentFormat(
            unit_prefix="c",
            clause=_numbered("ข้อ"),
            item=_ITEM,
            heading=_TH_HEADING,
            end=re.compile(r"^\s*ประกาศ\s*ณ\s*วันที่"),
            page_furniture=_TH_PAGE_NUMBER,
            repealed=_TH_REPEALED,
        ),
    },
    "act": {
        "en": DocumentFormat(
            unit_prefix="s",
            clause=_numbered("Section"),
            item=_ITEM,
            heading=_EN_HEADING,
            # The Act is followed by its fee schedule (a Ministerial Regulation) and remarks.
            end=re.compile(r"^\s*(?:Ministerial Regulation\s*$|Remarks:|Countersigned\b)"),
            page_furniture=re.compile(r"^\s*(?:\d+|Unofficial Translation\*?)\s*$"),
            repealed=_EN_REPEALED,
        ),
        "th": DocumentFormat(
            unit_prefix="s",
            clause=_numbered("มาตรา"),
            item=_ITEM,
            heading=_TH_HEADING,
            end=re.compile(r"^\s*(?:อัตราค่าธรรมเนียม|หมายเหตุ|ผู้รับสนองพระบรมราชโองการ)"),
            page_furniture=_TH_PAGE_NUMBER,
            repealed=_TH_REPEALED,
        ),
    },
}
# An amending Act ("Life Insurance Act (No. 4)"): only the sections it quotes are
# text of the amended Act; its own "Section N" headers and wording ("will be
# repealed and superseded by the following provision") are dropped like headings.
# Its quoted sections align with the same sections of the consolidated Act (Thai).
_QUOTES = '"“”'
FORMATS["amendment"] = {
    "en": DocumentFormat(
        unit_prefix="s",
        clause=_numbered("Section", opening=f"[{_QUOTES}]"),
        item=_ITEM,
        heading=re.compile(r"^\s*Section\s*\d+(?:/\d+)?\s*$"),
        end=re.compile(r"^\s*(?:Countersigned\b|Remarks:)"),
        page_furniture=re.compile(r"^\s*\d+\s*$"),
        repealed=_EN_REPEALED,
        sequential=False,
        quote_chars=_QUOTES,
    ),
    "th": FORMATS["act"]["th"],
}
NOTIFICATION_FORMATS = FORMATS["notification"]


@dataclass
class Clause:
    number: tuple[int, int]  # (clause, inserted sub-clause or 0): "8/1" -> (8, 1), label "c08.1"
    prefix: str = "c"
    intro: list[str] = field(default_factory=list)
    items: list[tuple[int, list[str]]] = field(default_factory=list)

    @property
    def label(self) -> str:
        main, sub = self.number
        return f"{self.prefix}{main:02d}" + (f".{sub}" if sub else "")

    def lines(self) -> list[str]:
        return self.intro + [line for _, item_lines in self.items for line in item_lines]


@dataclass
class ParsedDocument:
    preamble: list[str]
    clauses: list[Clause]
    fmt: DocumentFormat

    def is_repealed(self, clause: Clause) -> bool:
        text = join_lines(clause.lines())
        return len(text) <= REPEALED_MAX_CHARS and bool(self.fmt.repealed.search(text))


def parse_document(lines: list[str], fmt: DocumentFormat) -> ParsedDocument:
    """Split a document's lines into preamble and numbered clauses (or sections).

    A clause or item marker is only accepted when it continues the numbering
    (next clause, inserted "8/1" clause, next item). A cross-reference such as
    "Clause 3 (3)" that happens to wrap onto the start of a line is text.
    """
    preamble: list[str] = []
    clauses: list[Clause] = []
    in_heading = False
    for line in lines:
        if fmt.page_furniture.match(line):
            continue
        if fmt.end.match(line) and clauses:
            break
        match = fmt.clause.match(line)
        if match:
            number = (
                int(arabic_digits(match["number"])),
                int(arabic_digits(match["sub"])) if match["sub"] else 0,
            )
            previous = clauses[-1].number if clauses else None
            if _continues(previous, number) or (
                not fmt.sequential and (previous is None or number > previous)
            ):
                clauses.append(Clause(number=number, prefix=fmt.unit_prefix, intro=[line]))
                in_heading = False
                continue
        if fmt.heading.match(line):
            in_heading = True  # heading title lines run until the next clause
            continue
        if in_heading:
            continue
        if not clauses:
            preamble.append(line)
            continue
        current = clauses[-1]
        item = fmt.item.match(line)
        if item:
            item_number = int(arabic_digits(item["number"]))
            expected = current.items[-1][0] + 1 if current.items else 1
            if item_number == expected:
                current.items.append((item_number, [line]))
                continue
        if current.items:
            current.items[-1][1].append(line)
        else:
            current.intro.append(line)
    return ParsedDocument(preamble=preamble, clauses=clauses, fmt=fmt)


# A marker may skip this many numbers (a section the extractor lost, or one that
# exists only as an inserted "80/2"), so one gap does not end the parse. A
# cross-reference to an earlier or a distant section is still rejected.
MAX_NUMBER_GAP = 2


def _continues(previous: tuple[int, int] | None, number: tuple[int, int]) -> bool:
    if previous is None:
        return number == (1, 0)
    main, sub = number
    if main == previous[0]:
        return sub == previous[1] + 1
    return previous[0] < main <= previous[0] + MAX_NUMBER_GAP and (
        sub == 0 or main == previous[0] + 1
    )


@dataclass(frozen=True)
class AlignedSegment:
    unit: str  # e.g. "preamble", "c08", "c08-intro", "c08-i02"
    texts: dict[str, str]  # language code -> text


@dataclass
class Alignment:
    segments: list[AlignedSegment]
    warnings: list[str]


def align_versions(versions: dict[str, ParsedDocument]) -> Alignment:
    """Pair two parsed versions clause by clause (and item by item where possible)."""
    if len(versions) != 2:
        raise ValueError("alignment needs exactly two language versions")
    (first_lang, first), (second_lang, second) = versions.items()
    segments: list[AlignedSegment] = []
    warnings: list[str] = []

    def add(unit: str, a: list[str], b: list[str]) -> None:
        texts = {
            first_lang: join_lines(a).strip(first.fmt.quote_chars).strip(),
            second_lang: join_lines(b).strip(second.fmt.quote_chars).strip(),
        }
        segments.append(AlignedSegment(unit, texts))

    if first.preamble and second.preamble:
        add("preamble", first.preamble, second.preamble)

    second_by_number = {c.number: c for c in second.clauses}
    first_numbers = {c.number for c in first.clauses}
    warnings.extend(
        f"clause {missing} only in {second_lang}"
        for missing in sorted(set(second_by_number) - first_numbers)
    )
    for clause in first.clauses:
        other = second_by_number.get(clause.number)
        if other is None:
            warnings.append(f"clause {clause.number} only in {first_lang}")
            continue
        if first.is_repealed(clause) or second.is_repealed(other):
            warnings.append(f"{clause.label}: repealed placeholder skipped")
            continue
        same_items = [n for n, _ in clause.items] == [n for n, _ in other.items]
        if clause.items and same_items and bool(clause.intro) == bool(other.intro):
            add(f"{clause.label}-intro", clause.intro, other.intro)
            for (number, lines), (_, other_lines) in zip(clause.items, other.items, strict=True):
                add(f"{clause.label}-i{number:02d}", lines, other_lines)
        else:
            if clause.items or other.items:
                warnings.append(f"{clause.label}: item numbering differs; kept whole clause")
            add(clause.label, clause.lines(), other.lines())
    return Alignment(segments=segments, warnings=warnings)


def segment_problems(segment: AlignedSegment) -> list[str]:
    """Reasons to drop an aligned pair (empty list = keep)."""
    problems: list[str] = []
    (first_lang, first), (second_lang, second) = segment.texts.items()
    for lang, text in segment.texts.items():
        if len(text) < MIN_SEGMENT_CHARS:
            problems.append(f"too_short:{lang}")
        problems.extend(f"{name}:{lang}" for name in extraction_problems(text))
    if first and second:
        ratio = len(second) / len(first)
        low, high = LENGTH_RATIO_BOUNDS
        if not low <= ratio <= high:
            problems.append(f"length_ratio:{second_lang}/{first_lang}={ratio:.2f}")
    return problems


def number_overlap(segment: AlignedSegment) -> float:
    """Share of numbers in the shorter-numbered side that also occur on the other side.

    A soft alignment check: dates and Buddhist/Common Era years legitimately
    differ, so this is reported, not used to drop pairs.
    """
    sets = [set(_NUMBER.findall(arabic_digits(t))) for t in segment.texts.values()]
    smaller, larger = sorted(sets, key=len)
    if not smaller:
        return 1.0
    return len(smaller & larger) / len(smaller)
