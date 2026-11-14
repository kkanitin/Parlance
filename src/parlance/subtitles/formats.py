"""Subtitle cues, line wrapping, and SRT / WebVTT / transcript writers (PAR-91).

Times are integer milliseconds end to end: `parse_seconds` reads the audio source's
``"12.340"`` metadata with `Decimal`, so no float rounding moves a cue. A cue is never
split or merged (the translated file has the source's cue count and times); a long
text is wrapped into lines instead, at the target profile's `line_breaks`, measured in
visible characters (Thai vowel and tone marks take no width).
"""

import re
import unicodedata
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from parlance.profiles import LanguageProfile

MAX_LINES = 2  # more than this is still written, with `TOO_MANY_LINES_WARNING`
TOO_MANY_LINES_WARNING = "more than two subtitle lines: shorten or split this cue by hand"
_ZERO_WIDTH_CATEGORIES = frozenset({"Mn", "Me", "Cf"})
_NO_BREAK_BEFORE = frozenset({"Pe", "Pf", "Po", "Pd"})  # closing, final quote, other, dash
_NO_BREAK_AFTER = frozenset({"Ps", "Pi"})  # opening bracket or quote


class SubtitleFormatError(ValueError):
    """A time or subtitle file that cannot be read."""


@dataclass(frozen=True)
class SubtitleCue:
    """One timed subtitle: the source text, its translation and why to check it."""

    start_ms: int
    end_ms: int
    source_text: str
    text: str
    warnings: tuple[str, ...] = ()


def parse_seconds(value: str) -> int:
    """``"12.340"`` (seconds) -> 12340 (milliseconds)."""
    try:
        seconds = Decimal(value)
    except InvalidOperation as error:
        raise SubtitleFormatError(f"Not a time in seconds: {value!r}") from error
    if not seconds.is_finite() or seconds < 0:
        raise SubtitleFormatError(f"Not a time in seconds: {value!r}")
    return int((seconds * 1000).to_integral_value())


def visible_width(text: str) -> int:
    """Characters that take space on screen (combining marks and format chars don't)."""
    return sum(1 for char in text if unicodedata.category(char) not in _ZERO_WIDTH_CATEGORIES)


def wrap_lines(text: str, profile: LanguageProfile) -> list[str]:
    """Lines of at most ``profile.subtitle_line_length`` visible characters where possible.

    Two lines are balanced (the break nearest the middle). A word longer than a line
    stays whole. Breaks come from the profile; none falls before closing punctuation
    or after an opening bracket.
    """
    text = " ".join(text.split())
    limit = profile.subtitle_line_length
    if visible_width(text) <= limit:
        return [text] if text else []
    breaks = [b for b in profile.line_breaks(text) if _can_break(text, b)]
    if visible_width(text) <= 2 * limit:
        balanced = _balanced_break(text, breaks, limit)
        if balanced is not None:
            return [text[:balanced].strip(), text[balanced:].strip()]
    return _greedy(text, breaks, limit)


def _can_break(text: str, offset: int) -> bool:
    if not 0 < offset < len(text):
        return False
    after = text[offset:].lstrip()
    before = text[:offset].rstrip()
    if not after or not before:
        return False
    return (
        unicodedata.category(after[0]) not in _NO_BREAK_BEFORE
        and unicodedata.category(before[-1]) not in _NO_BREAK_AFTER
    )


def _balanced_break(text: str, breaks: list[int], limit: int) -> int | None:
    fitting = [
        b
        for b in breaks
        if visible_width(text[:b].strip()) <= limit and visible_width(text[b:].strip()) <= limit
    ]
    if not fitting:
        return None
    total = visible_width(text)
    return min(fitting, key=lambda b: abs(2 * visible_width(text[:b]) - total))


def _greedy(text: str, breaks: list[int], limit: int) -> list[str]:
    lines: list[str] = []
    start = 0
    while visible_width(text[start:].strip()) > limit:
        later = [b for b in breaks if b > start and text[start:b].strip()]
        if not later:
            break
        fitting = [b for b in later if visible_width(text[start:b].strip()) <= limit]
        cut = max(fitting) if fitting else min(later)  # an over-long word stays whole
        lines.append(text[start:cut].strip())
        start = cut
    rest = text[start:].strip()
    if rest:
        lines.append(rest)
    return lines


def cue_lines(cue: SubtitleCue, profile: LanguageProfile) -> list[str]:
    """The cue's wrapped lines; never empty (an empty translation shows the source)."""
    return wrap_lines(cue.text, profile) or wrap_lines(cue.source_text, profile) or ["…"]


def cue_warnings(cue: SubtitleCue, profile: LanguageProfile) -> list[str]:
    """The cue's own warnings, plus one when its text needs more than `MAX_LINES`."""
    extra = [TOO_MANY_LINES_WARNING] if len(cue_lines(cue, profile)) > MAX_LINES else []
    return [*cue.warnings, *extra]


def _clock(milliseconds: int, separator: str) -> str:
    hours, rest = divmod(milliseconds, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    seconds, millis = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}{separator}{millis:03d}"


def to_srt(cues: list[SubtitleCue], profile: LanguageProfile) -> str:
    """SubRip: numbered from 1, ``HH:MM:SS,mmm --> HH:MM:SS,mmm``, blank line between."""
    parts = []
    for number, cue in enumerate(cues, start=1):
        timing = f"{_clock(cue.start_ms, ',')} --> {_clock(cue.end_ms, ',')}"
        parts.append(f"{number}\n{timing}\n" + "\n".join(cue_lines(cue, profile)) + "\n")
    return "\n".join(parts)


def to_vtt(cues: list[SubtitleCue], profile: LanguageProfile) -> str:
    """WebVTT: ``WEBVTT`` header, ``HH:MM:SS.mmm`` times, ``&``, ``<`` and ``>`` escaped."""
    parts = ["WEBVTT\n"]
    for cue in cues:
        timing = f"{_clock(cue.start_ms, '.')} --> {_clock(cue.end_ms, '.')}"
        lines = [_escape_vtt(line) for line in cue_lines(cue, profile)]
        parts.append(f"{timing}\n" + "\n".join(lines) + "\n")
    return "\n".join(parts)


def _escape_vtt(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def to_transcript(cues: list[SubtitleCue], source: LanguageProfile, target: LanguageProfile) -> str:
    """A review transcript: per cue its times, source, translation and warnings."""
    parts = []
    for number, cue in enumerate(cues, start=1):
        timing = f"{_clock(cue.start_ms, '.')} --> {_clock(cue.end_ms, '.')}"
        lines = [f"{number}  {timing}", f"{source.code}: {cue.source_text}"]
        lines.append(f"{target.code}: {cue.text}")
        lines += [f"!  {warning}" for warning in cue_warnings(cue, target)]
        parts.append("\n".join(lines) + "\n")
    return "\n".join(parts)


_SRT_TIME = r"(\d{2,}):(\d{2}):(\d{2})[,.](\d{3})"
_TIMING = re.compile(rf"^{_SRT_TIME} --> {_SRT_TIME}")


def parse_subtitles(text: str) -> list[tuple[int, int, str]]:
    """Read SRT or WebVTT back into (start ms, end ms, text with lines joined by "\\n")."""
    cues: list[tuple[int, int, str]] = []
    for block in re.split(r"\n\s*\n", text.replace("\r\n", "\n").strip()):
        lines = block.split("\n")
        timing_index = next((i for i, line in enumerate(lines) if _TIMING.match(line)), None)
        if timing_index is None:
            if lines[0].startswith("WEBVTT"):
                continue
            raise SubtitleFormatError(f"Cue without a timing line: {block[:40]!r}")
        match = _TIMING.match(lines[timing_index])
        assert match is not None  # noqa: S101 - narrows the type for mypy; an invariant, not input validation
        numbers = [int(g) for g in match.groups()]
        start = ((numbers[0] * 60 + numbers[1]) * 60 + numbers[2]) * 1000 + numbers[3]
        end = ((numbers[4] * 60 + numbers[5]) * 60 + numbers[6]) * 1000 + numbers[7]
        body = "\n".join(lines[timing_index + 1 :])
        if not body.strip():
            raise SubtitleFormatError(f"Empty cue at {lines[timing_index]}")
        cues.append((start, end, body))
    return cues
