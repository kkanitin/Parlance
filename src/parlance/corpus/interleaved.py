"""Pre-aligned bilingual text files: the two languages on alternating lines (PAR-73).

The Japanese Law Translation database (Ministry of Justice) publishes each Act as a
"Japanese/English" text file: every Japanese line (an article, paragraph or item) is
followed by its English translation. The publisher has already paired them, so there
is nothing to align; this module reads the pairs, labels each with a stable unit and
drops the ones that are not text to translate (headings, short captions).

Units come from the article numbering of the marker language's lines (``Article 2-2``
→ ``a002.2``), numbered by line within the article (``a002.2-03``); lines before the
first article (title, table of contents) are ``head-NN``. Supplementary provisions
restart at Article 1, so each block of them after the first article gets its own
prefix (``sp1-a001-01``). Like `alignment.FORMATS`, the markers belong to the document format
(the publisher's layout), not to the language profiles.
"""

import re
from dataclasses import dataclass, field
from pathlib import Path

from parlance.corpus.alignment import LENGTH_RATIO_BOUNDS, MIN_SEGMENT_CHARS, AlignedSegment
from parlance.corpus.extraction import extraction_problems
from parlance.corpus.manifest import FormatName, SourceFile
from parlance.profiles import get_profile


class InterleavedFileError(ValueError):
    """An interleaved file whose lines cannot be paired."""


@dataclass(frozen=True)
class InterleavedFormat:
    """Line patterns of the marker language in one publisher's interleaved layout."""

    marker_lang: str  # the language whose lines carry the numbering read below
    article: re.Pattern[str]  # group "number": "2" or "2-2" (a branch article)
    heading: re.Pattern[str]  # part / chapter / section headings and the table of contents
    supplementary: re.Pattern[str]  # starts a block of supplementary provisions


INTERLEAVED_FORMATS: dict[FormatName, InterleavedFormat] = {
    "jlt": InterleavedFormat(
        marker_lang="en",
        article=re.compile(r"^Article\s+(?P<number>\d+(?:-\d+)*)\b"),
        heading=re.compile(r"^(?:Part|Chapter|Section|Subsection|Division)\s+[IVXLC\d]+\b"),
        supplementary=re.compile(r"^Supplementary Provisions\b"),
    ),
}


@dataclass
class InterleavedAlignment:
    segments: list[AlignedSegment]
    headings: list[str] = field(default_factory=list)  # units dropped as headings
    outside_articles: list[str] = field(default_factory=list)  # outside ``articles``


def read_interleaved(path: Path) -> list[tuple[str, str]]:
    """The (first-language, second-language) line pairs of an interleaved file.

    Blank lines are skipped. An odd number of lines means a line is missing or extra
    somewhere, and pairing the rest would shift every later pair: that is an error.
    """
    text = path.read_text(encoding="utf-8-sig")
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if len(lines) % 2:
        raise InterleavedFileError(f"{path}: odd number of non-blank lines ({len(lines)})")
    return list(zip(lines[0::2], lines[1::2], strict=True))


def _article_label(number: str) -> tuple[int, str]:
    main, *branches = number.split("-")
    return int(main), f"a{int(main):03d}" + "".join(f".{b}" for b in branches)


def align_interleaved(
    pairs: list[tuple[str, str]], source_file: SourceFile, fmt: InterleavedFormat
) -> InterleavedAlignment:
    """Label every pair with its unit; drop headings and pairs outside ``articles``."""
    if source_file.alternates_with is None:
        raise ValueError(f"{source_file.raw_path}: not an interleaved file")
    first, second = source_file.lang, source_file.alternates_with.lang
    if fmt.marker_lang not in (first, second):
        raise ValueError(f"format marks units in {fmt.marker_lang!r}, file has {first}/{second}")
    marker = 0 if fmt.marker_lang == first else 1

    result = InterleavedAlignment(segments=[])
    prefix = ""
    supplementary = 0
    article: tuple[int, str] | None = None
    line_in_unit = 0
    used: set[str] = set()
    seen_article = False
    for pair in pairs:
        line = pair[marker]
        # Before the first article, "Supplementary Provisions" is a table-of-contents line.
        if fmt.supplementary.match(line) and seen_article:
            supplementary += 1
            prefix, article, line_in_unit = f"sp{supplementary}-", None, 0
        elif (match := fmt.article.match(line)) is not None:
            article, line_in_unit = _article_label(match["number"]), 0
            seen_article = True
        line_in_unit += 1
        base = article[1] if article else "head"
        unit = f"{prefix}{base}-{line_in_unit:02d}"
        if unit in used:  # the numbering went backwards: never reuse a unit (item id)
            raise InterleavedFileError(f"{source_file.raw_path}: unit {unit} occurs twice")
        used.add(unit)
        if fmt.heading.match(line) or fmt.supplementary.match(line):
            result.headings.append(unit)
            continue
        if source_file.articles is not None:
            low, high = source_file.articles
            if article is None or prefix or not low <= article[0] <= high:
                result.outside_articles.append(unit)
                continue
        result.segments.append(AlignedSegment(unit, {first: pair[0], second: pair[1]}))
    return result


def interleaved_problems(segment: AlignedSegment) -> list[str]:
    """Reasons to drop a publisher-paired segment (empty list = keep).

    As `alignment.segment_problems`, except that the length ratio is compared after
    scaling each side by its profile's `relative_length`: Japanese needs about a third
    of the English characters, which the raw bounds would read as a misalignment. Here
    the check only catches a pairing that went wrong (a line shifted).
    """
    problems: list[str] = []
    for lang, text in segment.texts.items():
        if len(text) < MIN_SEGMENT_CHARS:
            problems.append(f"too_short:{lang}")
        problems.extend(f"{name}:{lang}" for name in extraction_problems(text))
    (first_lang, first), (second_lang, second) = segment.texts.items()
    if first and second:
        scaled = (len(second) / get_profile(second_lang).relative_length) / (
            len(first) / get_profile(first_lang).relative_length
        )
        low, high = LENGTH_RATIO_BOUNDS
        if not low <= scaled <= high:
            problems.append(f"scaled_length_ratio:{second_lang}/{first_lang}={scaled:.2f}")
    return problems
