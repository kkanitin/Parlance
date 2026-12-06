"""Facts a translation must carry over unchanged: numbers, amounts, percentages, IDs, dates.

PAR-158. Each language profile describes how its text writes them in a `FactRules`
(currency and percent words, month names, eras and calendars, spelled-out numbers) and
its `find_facts` calls `find_facts` here. A `Fact`'s `keys` are language-neutral values,
so a Thai date in the Buddhist Era and an English one in the Common Era share a key, and
"40.000" in Vietnamese shares one with "40,000" in English. `parlance.fact_check`
compares the facts of a source and its translation.

Pure code: no model call, no dictionary download.
"""

import re
import unicodedata
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from functools import cache
from typing import Literal

FactKind = Literal[
    "number", "amount", "percent", "date", "year", "time", "id",
    # Found by `find_references` only (translation scoring, PAR-191), never by `find_facts`.
    "clause", "name",
]  # fmt: skip
# ("n", "200000") a number, ("d", "2024-01-15") a date, ("d", "2024-01") a month,
# ("dm", "01-15") a day without a year, ("id", "pol-2024-000123") an identifier,
# ("y", "1992") a Common Era year (of a date, or a number that may be one). A year key
# ("t", "12:00") a time of day. A year key
# lets a number match the year of a date ("(1992)" and a Thai date in 2535); a date
# itself only matches another date.
FactKey = tuple[str, str]
# `FactRules.kept_words` for a non-Latin script: a capitalised Latin-script word of two
# or more characters (ABC, Allianz, Wi-Fi), with no Latin letter or digit around it.
LATIN_NAME = r"(?<![A-Za-z0-9])[A-Z][A-Za-z0-9&'.-]*[A-Za-z0-9](?![A-Za-z0-9])"

# Symbols and ISO codes every language writes the same way.
COMMON_CURRENCIES: Mapping[str, str] = {
    "฿": "THB",
    "THB": "THB",
    "$": "USD",
    "US$": "USD",
    "USD": "USD",
    "¥": "JPY",
    "JPY": "JPY",
    "₫": "VND",
    "VND": "VND",
    "€": "EUR",
    "EUR": "EUR",
    "£": "GBP",
    "GBP": "GBP",
}
COMMON_PERCENT_AFTER = ("%",)


@dataclass(frozen=True)
class Fact:
    """One number, amount, percentage, identifier or date found in a text."""

    kind: FactKind
    text: str  # as written (digits folded to ASCII)
    start: int
    end: int
    keys: frozenset[FactKey]
    # False for a spelled-out number that may just be a word ("one of the parties",
    # 一定): it can excuse a fact on the other side but is never reported missing or extra.
    hard: bool = True
    currency: str | None = None  # ISO code of an amount
    # A Thai date whose year is in the Common Era: the date still matches, but the
    # translation did not convert the year (see `DateCalendar`).
    calendar_note: str | None = None


@dataclass(frozen=True)
class DateCalendar:
    """The calendar a date's year is in when no era marker says otherwise.

    Thai dates are in the Buddhist Era (BE = CE + 543). A year below ``first_year`` is
    read as already in the Common Era (general Thai text often keeps it), and the fact
    carries a note: in a translation that is a year left unconverted.
    """

    name: str  # "Buddhist Era"
    to_common_era: int  # added to a year of this calendar: -543
    first_year: int  # 2400


@dataclass(frozen=True)
class OtherCalendarYears:
    """Years in [first, last] may be in another calendar: they also get that reading.

    Thai running text often drops "พ.ศ." (๒๕๓๕), and English translations of Thai law
    keep Buddhist Era years in dates (14 April 2510). No Common Era year is that large.
    """

    first: int
    last: int
    to_common_era: int

    def reading(self, year: int) -> int | None:
        return year + self.to_common_era if self.first <= year <= self.last else None


@dataclass(frozen=True)
class NumeralWords:
    """Numbers written as words (สองแสน, 千九百九十二, twenty-five, hai mươi lăm).

    Parsed as in most languages' number names: a digit is pending until a unit
    multiplies it (สอง แสน = 2 x 100000); a big unit closes a group (百 万 = 100 x 10000).
    """

    digits: Mapping[str, int]
    additive: Mapping[str, int] = field(default_factory=dict)  # twenty, mười: added as is
    units: Mapping[str, int] = field(default_factory=dict)  # สิบ ร้อย 十 百 hundred trăm
    big_units: Mapping[str, int] = field(default_factory=dict)  # ล้าน 万 億 thousand triệu
    fillers: frozenset[str] = frozenset()  # "and", linh: skipped inside a number
    point: frozenset[str] = frozenset()  # จุด, point, phẩy: the digits after are decimals
    positional: bool = False  # 二〇二四 = 2024: a digit after a digit shifts it (ja)
    spaced: bool = True  # words between spaces/hyphens (en, vi); else written together
    # A run is a number for sure (a hard fact) next to a currency or percent word
    # (สองแสนบาท, ร้อยละห้า), right after one of `hard_before` (第), right before one of
    # `hard_after` (条) or opening the text before a space (an item number: 一　保険契約).
    # Otherwise it is soft: it may be an ordinary word (一定, "one of the parties").
    hard_before: tuple[str, ...] = ()
    hard_after: tuple[str, ...] = ()
    hard_at_start: bool = False

    def vocabulary(self) -> frozenset[str]:
        return frozenset(
            {*self.digits, *self.additive, *self.units, *self.big_units} | self.fillers | self.point
        )


CLOCK = r"(?<![\d.:])(?P<h>[01]?\d|2[0-3]):(?P<m>[0-5]\d)(?![\d:])"


@dataclass(frozen=True)
class FactRules:
    """How one language writes facts. Words are matched case-insensitively."""

    # Words are separated by spaces, so a word never matches inside a longer one ("đ",
    # the dong sign, is not the start of "đúng"). Thai and Japanese run words together.
    word_boundaries: bool = True
    # "40.000" may be forty thousand and "1,5" one and a half (Vietnamese). Both
    # readings of an ambiguous number become keys.
    decimal_comma: bool = False
    currency_words: Mapping[str, str] = field(default_factory=dict)  # word -> ISO code
    percent_before: tuple[str, ...] = ()  # ร้อยละ 5
    percent_after: tuple[str, ...] = ()  # 5 percent
    scale_words: Mapping[str, int] = field(default_factory=dict)  # 5 million, ๒๐ ล้าน
    months: Mapping[str, int] = field(default_factory=dict)  # name/abbreviation -> 1..12
    # Regex templates for dates: {D} day, {M} month number, {MONTH} month name,
    # {Y} year, {ERA} era marker, {CE} the year again in the Common Era, as a gloss
    # ("14 April 2510 (1967)"). Whitespace in a template matches any run of spaces.
    date_patterns: tuple[str, ...] = ()
    # Templates for a month with neither day nor year (tháng 3, 三月): a soft fact, since
    # the other language may name the month in words ("late March").
    month_patterns: tuple[str, ...] = ()
    eras: Mapping[str, int] = field(default_factory=dict)  # marker -> added for CE
    era_case_sensitive: bool = False  # "BE" must not match the English verb "be"
    era_one: tuple[str, ...] = ()  # 元 (first year of an era)
    date_calendar: DateCalendar | None = None
    other_calendar_years: OtherCalendarYears | None = None
    two_digit_year_base: int = 2000  # "15/08/24" -> 2024; Thai "ม.ค. 67" -> BE 2567
    numeral_words: NumeralWords | None = None
    numeral_pattern: str = r"\d{1,2}"  # how {D} and {M} are written
    year_pattern: str = r"\d{4}"  # how {Y} is written
    roman_items: bool = False  # "(iv)" is item 4 (English statutes)
    # Regexes for a time of day, with groups "h" and "m" and optionally "half" (am/pm).
    time_patterns: tuple[str, ...] = (CLOCK,)
    # Times are on the 24-hour clock. English and Vietnamese are not: "10:00" with no
    # half-of-day word may be 22:00.
    clock_24h: bool = True
    # Half-of-day word (dots removed) -> hours added: pm 12, am 0; Vietnamese tối 12.
    clock_halves: Mapping[str, int] = field(default_factory=dict)
    # Regexes whose group "label" holds a structural label rather than a fact: every fact
    # inside it is soft. English translations of Japanese statutes add "(1)" to an
    # article's first paragraph, which the Japanese leaves unnumbered.
    soft_labels: tuple[str, ...] = ()
    # Translation scoring only (PAR-191), read by `find_references`, never by
    # `find_facts`, so the fact check and the needs-review flag do not change.
    # Clause references ("Section 5", "มาตรา ๕", "第五条", "Điều 5"): regexes whose group
    # "number" is digits or this language's number words; the key is the number alone, so
    # "Section 5" matches "มาตรา ๕". Matched case-insensitively.
    clause_patterns: tuple[str, ...] = ()
    # What may follow a clause reference to name more clauses ("sections 66 and 67",
    # "Articles 1 through 4"): a regex with a group "number", tried again after each match.
    clause_list: str | None = None
    # Words a translation keeps exactly as written, e.g. Latin-script names in a Thai or
    # Japanese text ("ABC Insurance"). None: this language has no such rule (in English
    # a capitalised word may just start a sentence).
    kept_words: str | None = None


# --- text preparation ------------------------------------------------------------------


def prepare(text: str) -> str:
    """Fold full-width ASCII and every script's decimal digits to ASCII; same length.

    Not NFKC: that decomposes Thai sara am and can change the length.
    """
    out: list[str] = []
    for char in text:
        code = ord(char)
        if 0xFF01 <= code <= 0xFF5E:  # full-width ASCII
            out.append(chr(code - 0xFEE0))
        elif char == "　":  # ideographic space
            out.append(" ")
        elif char.isdecimal() and not ("0" <= char <= "9"):
            out.append(str(unicodedata.decimal(char)))
        else:
            out.append(char)
    return "".join(out)


# --- numbers ---------------------------------------------------------------------------

_POINT_STYLE = re.compile(r"^(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)$")
_COMMA_STYLE = re.compile(r"^(?:\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:,\d+)?)$")


def number_readings(token: str, decimal_comma: bool) -> set[Decimal]:
    """The values ``token`` ("1,234.5", "40.000") can mean; empty if it is not one number."""
    readings: set[Decimal] = set()
    if _POINT_STYLE.match(token):
        readings.add(Decimal(token.replace(",", "")))
    if decimal_comma and _COMMA_STYLE.match(token):
        readings.add(Decimal(token.replace(".", "").replace(",", ".")))
    return readings


def number_key(value: Decimal | int) -> FactKey:
    return ("n", format(Decimal(value).normalize(), "f"))


def year_key(year: int) -> FactKey:
    return ("y", str(year))


def _number_keys(values: Iterable[Decimal], rules: FactRules) -> set[FactKey]:
    """Number keys, plus year keys for an integer that may be a year (in any calendar)."""
    keys: set[FactKey] = set()
    for value in values:
        keys.add(number_key(value))
        if value != int(value) or not 1000 <= value <= 2999:
            continue
        keys.add(year_key(int(value)))
        other = rules.other_calendar_years
        converted = other.reading(int(value)) if other is not None else None
        if converted is not None:
            keys |= {number_key(converted), year_key(converted)}
    return keys


def parse_numeral(tokens: Sequence[str], words: NumeralWords) -> Decimal | None:
    """Value of number words, e.g. ["สอง", "แสน"] -> 200000; None if they are not one."""
    points = [at for at, token in enumerate(tokens) if token in words.point]
    if len(points) > 1:
        return None
    whole = tokens[: points[0]] if points else tokens
    value = _whole_value(whole, words)
    if value is None or not points:
        return value
    fraction = tokens[points[0] + 1 :]
    if not fraction or any(token not in words.digits for token in fraction):
        return None
    return value + Decimal("0." + "".join(str(words.digits[token]) for token in fraction))


def _whole_value(tokens: Sequence[str], words: NumeralWords) -> Decimal | None:
    total = section = current = 0
    previous_digit = seen = False
    for token in tokens:
        if token in words.fillers:
            previous_digit = False
            continue
        if token in words.digits:
            digit = words.digits[token]
            positional = words.positional and previous_digit
            current = current * 10 + digit if positional else current + digit
            previous_digit = seen = True
            continue
        previous_digit, seen = False, True
        if token in words.additive:
            current += words.additive[token]
        elif token in words.units:
            section += (current or 1) * words.units[token]
            current = 0
        elif token in words.big_units:
            total += ((section + current) or 1) * words.big_units[token]
            section = current = 0
        else:
            return None
    return Decimal(total + section + current) if seen else None


def _numeral_value(text: str, rules: FactRules) -> int | None:
    """An integer written in digits or (in dates) number words."""
    if text.isdigit():
        return int(text)
    if text in rules.era_one:
        return 1
    if rules.numeral_words is None:
        return None
    tokens = _scan_unspaced(text, rules.numeral_words)
    if tokens is None:
        return None
    value = parse_numeral(tokens, rules.numeral_words)
    return int(value) if value is not None and value == int(value) else None


def _scan_unspaced(text: str, words: NumeralWords) -> list[str] | None:
    """Split ``text`` into vocabulary words, longest first; None if something is left."""
    vocabulary = sorted(words.vocabulary(), key=len, reverse=True)
    tokens: list[str] = []
    at = 0
    while at < len(text):
        found = next((word for word in vocabulary if text.startswith(word, at)), None)
        if found is None:
            return None
        tokens.append(found)
        at += len(found)
    return tokens


# --- regex helpers ---------------------------------------------------------------------


def _alternation(words: Iterable[str]) -> str:
    return "|".join(re.escape(word) for word in sorted(set(words), key=len, reverse=True))


# Patterns built from a FactRules or NumeralWords, kept per object: rebuilding them for
# every text made the check slow (PAR-159). Rules hold dicts, so they are not hashable;
# the cache keys on identity and keeps the object, so its id is never reused.
_COMPILED: dict[tuple[int, str], tuple[object, re.Pattern[str]]] = {}


def _compiled(owner: object, name: str, build: Callable[[], re.Pattern[str]]) -> re.Pattern[str]:
    key = (id(owner), name)
    hit = _COMPILED.get(key)
    if hit is not None and hit[0] is owner:
        return hit[1]
    pattern = build()
    _COMPILED[key] = (owner, pattern)
    return pattern


_LETTER = r"[^\W\d_]"


def _bounded(words: Iterable[str], word_boundaries: bool) -> str:
    """Alternation of ``words`` that never matches inside a longer word.

    Without word boundaries (Thai, Japanese) only Latin letters count: "THB" is not
    matched inside a Latin word, but บาท is matched right after a Thai word.
    """
    return _bounded_words(frozenset(words), word_boundaries)


@cache
def _bounded_words(words: frozenset[str], word_boundaries: bool) -> str:
    alternation = _alternation(words)
    if not alternation:
        return "(?!)"
    letter = _LETTER if word_boundaries else "[A-Za-z]"
    return rf"(?<!{letter})(?:{alternation})(?!{letter})"


def _lookup[T](mapping: Mapping[str, T], word: str) -> T | None:
    """``mapping[word]``, ignoring case."""
    folded = word.casefold()
    for key, value in mapping.items():
        if key.casefold() == folded:
            return value
    return None


# --- finders ---------------------------------------------------------------------------

# An identifier: ASCII letters and digits with at least one letter and four digits,
# starting with a letter or containing a separator (POL-2024-000123, CLM/2567/00012).
_ID_TOKEN = re.compile(r"(?<![A-Za-z0-9])[A-Za-z0-9]+(?:[-/][A-Za-z0-9]+)+|[A-Za-z][A-Za-z0-9]+")
_NUMBER_TOKEN = re.compile(r"\d+(?:[.,]\d+)*")
_ROMAN = re.compile(r"\((x{0,3}(?:ix|iv|v?i{0,3}))\)")
_ROMAN_VALUES = {"i": 1, "v": 5, "x": 10}
_PRIORITY: Mapping[str, int] = {
    "date": 0,
    "time": 0,
    "year": 1,
    "id": 2,
    "roman": 3,
    "number": 4,
    "words": 5,
}


@dataclass(frozen=True)
class _Candidate:
    fact: Fact
    source: str  # which finder: a key of _PRIORITY


def _ids(text: str) -> list[_Candidate]:
    found: list[_Candidate] = []
    for match in _ID_TOKEN.finditer(text):
        token = match.group().rstrip("-/")
        digits = sum(char.isdigit() for char in token)
        has_letter = any(char.isalpha() for char in token)
        separated = bool(re.search(r"[-/]", token))
        if digits >= 4 and has_letter and (token[0].isalpha() or separated):
            fact = Fact(
                kind="id",
                text=token,
                start=match.start(),
                end=match.start() + len(token),
                keys=frozenset({("id", token.casefold())}),
            )
            found.append(_Candidate(fact, "id"))
    return found


def _roman_items(text: str) -> list[_Candidate]:
    found: list[_Candidate] = []
    for match in _ROMAN.finditer(text):
        numeral = match.group(1)
        if not numeral:
            continue
        values = [_ROMAN_VALUES[char] for char in numeral]
        value = sum(
            -v if i + 1 < len(values) and v < values[i + 1] else v for i, v in enumerate(values)
        )
        fact = Fact(
            kind="number",
            text=match.group(),
            start=match.start(),
            end=match.end(),
            keys=frozenset({number_key(value)}),
        )
        found.append(_Candidate(fact, "roman"))
    return found


def _currency_map(rules: FactRules) -> dict[str, str]:
    return {**COMMON_CURRENCIES, **rules.currency_words}


def _number_pattern(rules: FactRules) -> re.Pattern[str]:
    return _compiled(rules, "number", lambda: _build_number_pattern(rules))


def _build_number_pattern(rules: FactRules) -> re.Pattern[str]:
    currencies = _bounded(_currency_map(rules), rules.word_boundaries)
    percent_before = _bounded(rules.percent_before, rules.word_boundaries)
    percent_after = _bounded((*COMMON_PERCENT_AFTER, *rules.percent_after), rules.word_boundaries)
    scales = _bounded(rules.scale_words, rules.word_boundaries)
    return re.compile(
        rf"(?:(?P<cur_before>{currencies})\s?|(?P<pct_before>{percent_before})\s?)?"
        rf"(?P<number>\d+(?:[.,]\d+)*)"
        rf"(?:\s?(?P<scale>{scales}))?"
        rf"(?:\s?(?P<cur_after>{currencies})|\s?(?P<pct_after>{percent_after}))?",
        re.IGNORECASE,
    )


def _numbers(text: str, rules: FactRules) -> list[_Candidate]:
    found: list[_Candidate] = []
    currencies = _currency_map(rules)
    for match in _number_pattern(rules).finditer(text):
        token = match.group("number")
        readings = number_readings(token, rules.decimal_comma)
        if not readings:
            # "1,2,3": not one number; each part is its own
            for part in _NUMBER_TOKEN.finditer(token.replace(",", " ").replace(".", " ")):
                start = match.start("number") + part.start()
                fact = Fact(
                    kind="number",
                    text=part.group(),
                    start=start,
                    end=start + len(part.group()),
                    keys=frozenset({number_key(int(part.group()))}),
                )
                found.append(_Candidate(fact, "number"))
            continue
        scale_word = match.group("scale")
        scale = (_lookup(rules.scale_words, scale_word) if scale_word else None) or 1
        values = {reading * scale for reading in readings}
        currency_word = match.group("cur_before") or match.group("cur_after")
        currency = _lookup(currencies, currency_word) if currency_word else None
        percent = match.group("pct_before") or match.group("pct_after")
        kind: FactKind = "amount" if currency else "percent" if percent else "number"
        if kind == "number" and not scale_word:
            keys = _number_keys(values, rules)
        else:
            keys = {number_key(value) for value in values}
        fact = Fact(
            kind=kind,
            text=match.group().strip(),
            start=match.start(),
            end=match.end(),
            keys=frozenset(keys),
            currency=currency,
        )
        found.append(_Candidate(fact, "number"))
    return found


def _common_era_year(
    raw: str, value: int, era: str | None, rules: FactRules
) -> tuple[int, str | None]:
    """(Common Era year, calendar note) for a year written ``raw`` in a date."""
    if era is not None:
        return value + (_lookup(rules.eras, era) or 0), None
    if len(raw) == 2 and raw.isdigit():
        value += rules.two_digit_year_base
    calendar = rules.date_calendar
    if calendar is None:
        return value, None
    if value >= calendar.first_year:
        return value + calendar.to_common_era, None
    converted = value - calendar.to_common_era
    note = (
        f"year {value} is in the Common Era; dates in this language use the "
        f"{calendar.name} ({converted})"
    )
    return value, note


def _date_regex(template: str, rules: FactRules) -> re.Pattern[str]:
    return _compiled(rules, f"date:{template}", lambda: _build_date_regex(template, rules))


def _build_date_regex(template: str, rules: FactRules) -> re.Pattern[str]:
    number = rules.numeral_pattern
    pattern = (
        template.replace(" ", r"\s*")
        .replace("{D}", rf"(?P<d>{number})")
        .replace("{M}", rf"(?P<m>{number})")
        .replace("{Y}", rf"(?P<y>{rules.year_pattern})")
        .replace("{CE}", rf"(?P<ce>{rules.year_pattern})")
        .replace("{MONTH}", rf"(?P<month>{_bounded(rules.months, rules.word_boundaries)})")
        .replace("{ERA}", rf"(?P<era>{_bounded(rules.eras, rules.word_boundaries)})")
    )
    return re.compile(rf"(?<![\d.]){pattern}(?![\d])", re.IGNORECASE)


def _dates(text: str, rules: FactRules) -> list[_Candidate]:
    found: list[_Candidate] = []
    for template in rules.date_patterns:
        for match in _date_regex(template, rules).finditer(text):
            fact = _date_fact(match, rules)
            if fact is not None:
                found.append(_Candidate(fact, "date"))
    for template in rules.month_patterns:
        for match in _date_regex(template, rules).finditer(text):
            month = _numeral_value(match.group("m"), rules)
            if month is None or not 1 <= month <= 12:
                continue
            fact = Fact(
                kind="date",
                text=match.group().strip(),
                start=match.start(),
                end=match.end(),
                keys=frozenset({("m", f"{month:02d}")}),
                hard=False,
            )
            found.append(_Candidate(fact, "date"))
    return found


def _times(text: str, rules: FactRules) -> list[_Candidate]:
    """Times of day; "12:00" also matches "1200 GMT" through its number key."""
    found: list[_Candidate] = []
    for pattern in rules.time_patterns:
        for match in re.finditer(pattern, text, re.IGNORECASE):
            hour, minute = int(match.group("h")), int(match.group("m"))
            half = (match.groupdict().get("half") or "").replace(".", "")
            added = _lookup(rules.clock_halves, half) if half else None
            if added is not None and not 1 <= hour <= 12:
                continue
            if added is not None:
                hours = {hour % 12 + added}
            else:
                twelve_hour = not rules.clock_24h and 1 <= hour < 12
                hours = {hour, hour + 12} if twelve_hour else {hour}
            keys: set[FactKey] = set()
            for h in hours:
                keys |= {("t", f"{h:02d}:{minute:02d}"), number_key(h * 100 + minute)}
            fact = Fact(
                kind="time",
                text=match.group().strip(),
                start=match.start(),
                end=match.end(),
                keys=frozenset(keys),
            )
            found.append(_Candidate(fact, "time"))
    return found


def _date_years(
    groups: Mapping[str, str | None], era: str | None, rules: FactRules
) -> tuple[list[int], str | None] | None:
    """(Common Era readings of a date's year, calendar note); None if it is not a date.

    No year group: no readings. A year in another calendar's range with no era marker
    has two readings (`OtherCalendarYears`), unless a {CE} gloss names one of them.
    """
    raw = groups.get("y")
    if not raw:
        return [], None
    value = _numeral_value(raw, rules)
    if value is None:
        return None
    year, note = _common_era_year(raw, value, era, rules)
    years = [year]
    other = rules.other_calendar_years
    converted = other.reading(value) if other is not None and era is None else None
    if converted is not None and converted != year:
        years.append(converted)
    gloss_text = groups.get("ce")
    if not gloss_text:
        return years, note
    # The gloss says which reading is meant. One that matches no reading is not part of
    # the date: the template without it finds the date, and the gloss stays a number.
    gloss = _numeral_value(gloss_text, rules)
    if gloss is None or gloss not in years:
        return None
    return [gloss], None


def _date_fact(match: re.Match[str], rules: FactRules) -> Fact | None:
    groups = match.groupdict()
    era = groups.get("era")
    if era and rules.era_case_sensitive and era not in rules.eras:
        return None
    month: int | None = None
    if groups.get("month"):
        month = _lookup(rules.months, groups["month"])
    elif groups.get("m"):
        month = _numeral_value(groups["m"], rules)
    day = _numeral_value(groups["d"], rules) if groups.get("d") else None
    readings = _date_years(groups, era, rules)
    if readings is None or month is None or not 1 <= month <= 12:
        return None
    years, note = readings
    if day is not None:
        try:
            date(2000, month, day)  # 2000: a leap year, so 29 February is valid
        except ValueError:
            return None
    keys: set[FactKey] = set()
    for year in years:
        keys.add(year_key(year))
        keys.add(("d", f"{year:04d}-{month:02d}" + (f"-{day:02d}" if day is not None else "")))
    if not years:
        if day is None:
            return None
        keys.add(("dm", f"{month:02d}-{day:02d}"))
    return Fact(
        kind="date",
        text=match.group().strip(),
        start=match.start(),
        end=match.end(),
        keys=frozenset(keys),
        calendar_note=note,
    )


def _era_years(text: str, rules: FactRules) -> list[_Candidate]:
    if not rules.eras:
        return []
    pattern = _compiled(rules, "era", lambda: _build_era_pattern(rules))
    found: list[_Candidate] = []
    for match in pattern.finditer(text):
        era = match.group("era") or match.group("era2")
        raw = match.group("y") or match.group("y2")
        value = _numeral_value(raw, rules)
        if value is None:
            continue
        year, _ = _common_era_year(raw, value, era, rules)
        fact = Fact(
            kind="year",
            text=match.group().strip(),
            start=match.start(),
            end=match.end(),
            keys=frozenset({number_key(year), year_key(year)}),
        )
        found.append(_Candidate(fact, "year"))
    return found


def _build_era_pattern(rules: FactRules) -> re.Pattern[str]:
    number = rules.year_pattern
    eras = _bounded(rules.eras, rules.word_boundaries)
    flags = 0 if rules.era_case_sensitive else re.IGNORECASE
    return re.compile(
        rf"(?P<era>{eras})\s?(?P<y>{number})(?!\d)|(?<!\d)(?P<y2>{number})\s?(?P<era2>{eras})",
        flags,
    )


def _masked(text: str, words: Iterable[str], word_boundaries: bool) -> str:
    """``text`` with each of ``words`` blanked out (same length)."""
    pattern = _bounded(words, word_boundaries)
    return re.sub(pattern, lambda m: " " * len(m.group()), text, flags=re.IGNORECASE)


_Token = tuple[int, int, str]  # start, end, vocabulary word


def _word_runs(text: str, words: NumeralWords) -> list[list[_Token]]:
    """Each run of consecutive number words, as its tokens."""
    runs: list[list[_Token]] = []
    current: list[_Token] = []
    if words.spaced:
        vocabulary = {word.casefold() for word in words.vocabulary()}
        for match in re.finditer(r"[^\W\d_]+", text):
            token = match.group().casefold()
            joined = bool(current) and re.fullmatch(r"[\s-]*", text[current[-1][1] : match.start()])
            if current and not (token in vocabulary and joined):
                runs.append(current)
                current = []
            if token in vocabulary:
                current.append((match.start(), match.end(), token))
        if current:
            runs.append(current)
        return runs
    # Longest word first, as the alternation tries them in order.
    vocabulary_pattern = _compiled(
        words, "vocabulary", lambda: re.compile(_alternation(words.vocabulary()) or "(?!)")
    )
    at = 0
    while at < len(text):
        word = vocabulary_pattern.match(text, at)
        found = word.group() if word else None
        if found is None:
            if current:
                runs.append(current)
                current = []
            at += 1
            continue
        current.append((at, at + len(found), found))
        at += len(found)
    if current:
        runs.append(current)
    return runs


def _split_runs(runs: list[list[_Token]], words: NumeralWords) -> list[list[_Token]]:
    """Cut a run where a digit word follows a digit word, unless digits are positional.

    "hai mươi lăm năm" is 25 and then năm (years), not 30; 二〇二四 stays one number.
    """
    if words.positional:
        return runs
    split: list[list[_Token]] = []
    for run in runs:
        current: list[_Token] = []
        for token in run:
            if current and token[2] in words.digits and current[-1][2] in words.digits:
                split.append(current)
                current = []
            current.append(token)
        split.append(current)
    return split


def _trimmed(run: list[_Token], words: NumeralWords) -> list[_Token]:
    """``run`` without fillers or decimal points at either end ("and", จุด): not numbers."""
    edges = words.fillers | words.point
    start, end = 0, len(run)
    while start < end and run[start][2] in edges:
        start += 1
    while end > start and run[end - 1][2] in edges:
        end -= 1
    return run[start:end]


def _word_in(words: Iterable[str], found: str) -> str:
    """The entry of ``words`` that matched as ``found`` (any case)."""
    return next(word for word in words if word.casefold() == found.casefold())


def _starts_with_any(text: str, words: Iterable[str], word_boundaries: bool) -> str | None:
    """The word of ``words`` that ``text`` starts with (a whole word, with boundaries)."""
    pattern = re.compile(_bounded(words, word_boundaries), re.IGNORECASE)
    match = pattern.match(text)
    return _word_in(words, match.group()) if match else None


def _ends_with_any(text: str, words: Iterable[str], word_boundaries: bool) -> str | None:
    """The word of ``words`` that ``text`` ends with (a whole word, with boundaries)."""
    pattern = re.compile(f"(?:{_bounded(words, word_boundaries)})$", re.IGNORECASE)
    match = pattern.search(text)
    return _word_in(words, match.group()) if match else None


def _spelled_numbers(text: str, rules: FactRules) -> list[_Candidate]:
    words = rules.numeral_words
    if words is None:
        return []
    currencies = _currency_map(rules)
    boundaries = rules.word_boundaries
    scan = _masked(text, (*currencies, *rules.percent_before, *rules.percent_after), boundaries)
    found: list[_Candidate] = []
    for whole_run in _split_runs(_word_runs(scan, words), words):
        run = _trimmed(whole_run, words)
        if not run:
            continue
        value = parse_numeral([token for _, _, token in run], words)
        if value is None:
            continue
        start, end = run[0][0], run[-1][1]
        before = text[:start].rstrip()
        after = text[end:].lstrip()
        hard = bool(
            _ends_with_any(before, words.hard_before, boundaries)
            or _starts_with_any(after, words.hard_after, boundaries)
            or (words.hard_at_start and not before and text[end : end + 1].isspace())
        )
        currency_word = _starts_with_any(after, currencies, boundaries)
        currency = currencies[currency_word] if currency_word else None
        percent = _ends_with_any(before, rules.percent_before, boundaries) or _starts_with_any(
            after, rules.percent_after, boundaries
        )
        # Written before a currency or after a percent word, it is an amount for sure.
        hard = hard or bool(currency or percent)
        kind: FactKind = "amount" if currency else "percent" if percent else "number"
        fact = Fact(
            kind=kind,
            text=text[start:end],
            start=start,
            end=end,
            keys=frozenset({number_key(value)}),
            hard=hard,
            currency=currency,
        )
        found.append(_Candidate(fact, "words"))
    return found


def _resolve(candidates: list[_Candidate]) -> list[Fact]:
    """Keep the best candidate per stretch of text; same-span readings merge their keys."""
    merged: dict[tuple[int, int, str], _Candidate] = {}
    for candidate in candidates:
        fact = candidate.fact
        span = (fact.start, fact.end, fact.kind)
        if span in merged:
            kept = merged[span]
            keys = kept.fact.keys | fact.keys
            merged[span] = _Candidate(replace(kept.fact, keys=keys), kept.source)
        else:
            merged[span] = candidate
    ordered = sorted(
        merged.values(),
        key=lambda c: (_PRIORITY[c.source], -(c.fact.end - c.fact.start), c.fact.start),
    )
    taken: list[Fact] = []
    for candidate in ordered:
        fact = candidate.fact
        if all(fact.end <= other.start or fact.start >= other.end for other in taken):
            taken.append(fact)
    return sorted(taken, key=lambda fact: fact.start)


def find_facts(text: str, rules: FactRules) -> list[Fact]:
    """Every fact in ``text``, left to right; offsets are into ``prepare(text)``."""
    prepared = prepare(text)
    candidates = [
        *_dates(prepared, rules),
        *_times(prepared, rules),
        *_era_years(prepared, rules),
        *_ids(prepared),
        *(_roman_items(prepared) if rules.roman_items else []),
        *_numbers(prepared, rules),
        *_spelled_numbers(prepared, rules),
    ]
    facts = _resolve(candidates)
    labels = [
        match.span("label")
        for pattern in rules.soft_labels
        for match in re.finditer(pattern, prepared)
        if match.group("label") is not None
    ]
    return [
        replace(fact, hard=False)
        if any(start <= fact.start and fact.end <= end for start, end in labels)
        else fact
        for fact in facts
    ]


# --- references (translation scoring, PAR-191) ---------------------------------------------


def find_references(text: str, rules: FactRules) -> list[Fact]:
    """Clause references and kept words in ``text``; offsets are into ``prepare(text)``.

    Separate from `find_facts` on purpose: the facts it finds feed the needs-review flag
    and a committed measurement (`docs/results/2026-11-25-fact-check-public/`), which
    these must not change. A clause's key is ``("c", number)``; a kept word's is
    ``("name", word casefolded)``.
    """
    prepared = prepare(text)
    found: list[Fact] = []
    more = re.compile(rules.clause_list, re.IGNORECASE) if rules.clause_list else None
    for pattern in rules.clause_patterns:
        for first in re.finditer(pattern, prepared, flags=re.IGNORECASE):
            if any(fact.start <= first.start() < fact.end for fact in found):
                continue  # already read as part of a list ("sections 66 and 67")
            match: re.Match[str] | None = first
            while match is not None:
                value = _numeral_value(match.group("number"), rules)
                if value is not None:
                    found.append(
                        Fact(
                            kind="clause",
                            text=match.group(0).strip(),
                            start=match.start(),
                            end=match.end(),
                            keys=frozenset({("c", str(value))}),
                        )
                    )
                match = more.match(prepared, match.end()) if more is not None else None
    if rules.kept_words is not None:
        found.extend(
            Fact(
                kind="name",
                text=match.group(0),
                start=match.start(),
                end=match.end(),
                keys=frozenset({("name", match.group(0).casefold())}),
            )
            for match in re.finditer(rules.kept_words, prepared)
        )
    return sorted(found, key=lambda fact: (fact.start, fact.end))
