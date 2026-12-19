"""English language profile (rule-based; no external models)."""

import re
from collections.abc import Mapping
from datetime import date
from types import MappingProxyType

from parlance.profiles.base import RegisterOption
from parlance.profiles.common import base_normalize, find_definitions, space_breaks
from parlance.profiles.facts import (
    Fact,
    FactRules,
    NumeralWords,
    OtherCalendarYears,
    find_facts,
    find_references,
)

# Abbreviations that end with a period but do not end a sentence.
_ABBREVIATIONS = ("e.g.", "i.e.", "etc.", "no.", "vs.", "mr.", "mrs.", "ms.", "dr.", "art.", "sec.")
# Group 1 keeps closing quotes/brackets with the sentence they end.
_SENTENCE_END = re.compile(r"(?<=[.!?])([\"')\]]*)\s+(?=[\"'(\[]?[A-Z0-9])")
_CONSONANT_Y = re.compile(r"(?<=[^aeiou])y$")
# Closed-class words a glossary term does not start or end with (glossary extraction,
# PAR-68). Normalized (casefolded). "no" and "other" are left out on purpose: they open
# terms ("no-claim bonus").
_FUNCTION_WORD_LIST = """
    a an the of to in on at by for with from as into onto upon within without under over
    and or but nor if than then so that which who whom whose what when where while
    this these those it its they their them he his she her we our you your i me my
    is are was were be been being am has have had do does did
    shall should may might must will would can could not
    any all each every such also only very per
    there here thereof hereof herein therein"""
_FUNCTION_WORDS = frozenset(_FUNCTION_WORD_LIST.split())
# Definitions (PAR-172): '"X" means/includes', 'referred to (below) as (the) "X"',
# 'hereinafter (called) "X"' and a contract's '(the "X")'.
_TERM = r'["“](?P<term>[^"“”\n]+?)[,.]?["”]'
_DEFINITIONS = (
    re.compile(_TERM + r"\s+(?:means|includes|shall\s+mean|shall\s+include)\b", re.IGNORECASE),
    re.compile(
        r"\b(?:referred\s+to|hereinafter\s+(?:referred\s+to|called))"
        r"(?:\s+(?:below|hereinafter))?"
        r'(?:\s+in\s+[^"“]{1,60}?)?\s+as\s+(?:the\s+|a\s+|an\s+)?' + _TERM,
        re.IGNORECASE,
    ),
    re.compile(r"\((?:the\s+|a\s+|an\s+)?" + _TERM + r"\)", re.IGNORECASE),
)
_TOKEN = re.compile(r"\w+(?:[-']\w+)*|[^\w\s]")

_REGISTERS = [
    RegisterOption(
        id="formal",
        description="Formal written English for official documents and letters.",
        prompt_instruction="Use formal, precise English.",
        domain_instructions={
            "insurance": "Use formal, precise English as in insurance policy wording.",
        },
    ),
    RegisterOption(
        id="plain",
        description="Plain English for customer emails.",
        prompt_instruction="Use plain, friendly English that a customer can easily understand.",
    ),
]

_MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)


_MONTH_ABBREVIATIONS = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)
_ORDINAL = "(?:st|nd|rd|th)?"
_DATE_STARTS = (
    rf"{{D}}{_ORDINAL} (?:of )?{{MONTH}},?",
    rf"{{MONTH}} {{D}}{_ORDINAL},?",
    r"{MONTH},?",
)
# The era marker before or after the year (B.E. 2510, 2510 B.E.), with or without the
# Common Era year in brackets (2510 (1967)), which says which reading of 2510 is meant.
# One template per form, as a template holds one {ERA}; the longest match wins.
# After the year, an undotted era must end the date (2567 BE. / 2567 BE (2024)): in
# all-caps text "1 MAY 2024 BE SURE" the next word is the verb. B.E. may be followed by
# anything.
_ERA_AFTER_YEAR_END = r"(?:(?<=\.)|(?!\s*[^\W\d_]))"
_DATE_YEARS = (r"(?:{ERA} )?{Y}", r"{Y} {ERA}" + _ERA_AFTER_YEAR_END)
_DATE_GLOSSES = ("", r" \({CE}\)")
_FACT_RULES = FactRules(
    currency_words={
        "baht": "THB",
        "yen": "JPY",
        "dollars": "USD",
        "dollar": "USD",
        "dong": "VND",
        "euros": "EUR",
        "euro": "EUR",
    },
    percent_after=("percent", "per cent"),
    scale_words={"thousand": 10**3, "million": 10**6, "billion": 10**9, "trillion": 10**12},
    months={
        **{name: number for number, name in enumerate(_MONTHS, start=1)},
        **{f"{abbreviation}.": n for n, abbreviation in enumerate(_MONTH_ABBREVIATIONS, start=1)},
        **{abbreviation: n for n, abbreviation in enumerate(_MONTH_ABBREVIATIONS, start=1)},
        "Sept": 9,
        "Sept.": 9,
    },
    date_patterns=(
        *(
            f"{start} {year}{gloss}"
            for start in _DATE_STARTS
            for year in _DATE_YEARS
            for gloss in _DATE_GLOSSES
        ),
        rf"{{D}}{_ORDINAL} (?:of )?{{MONTH}}",
        rf"{{MONTH}} {{D}}{_ORDINAL}(?![\d,])",
        # Numeric dates are read both ways: 03/04/2024 is 3 April or March 4.
        r"{D}/{M}/{Y}",
        r"{M}/{D}/{Y}",
        r"{Y}-{M}-{D}",
    ),
    # Thai years in English text: "B.E. 2535 (1992)". Case-sensitive: not the verb "be".
    eras={"B.E.": -543, "BE": -543, "A.D.": 0, "AD": 0, "C.E.": 0, "CE": 0},
    era_case_sensitive=True,
    # English translations of Thai law keep Buddhist Era years in dates: 14 April 2510.
    other_calendar_years=OtherCalendarYears(first=2400, last=2700, to_common_era=-543),
    numeral_words=NumeralWords(
        digits={
            "zero": 0,
            "one": 1,
            "two": 2,
            "three": 3,
            "four": 4,
            "five": 5,
            "six": 6,
            "seven": 7,
            "eight": 8,
            "nine": 9,
        },
        additive={
            "ten": 10,
            "eleven": 11,
            "twelve": 12,
            "thirteen": 13,
            "fourteen": 14,
            "fifteen": 15,
            "sixteen": 16,
            "seventeen": 17,
            "eighteen": 18,
            "nineteen": 19,
            "twenty": 20,
            "thirty": 30,
            "forty": 40,
            "fifty": 50,
            "sixty": 60,
            "seventy": 70,
            "eighty": 80,
            "ninety": 90,
            # Ordinals: "finished eleventh" is อันดับ 11; "twenty-first" adds up.
            "first": 1,
            "second": 2,
            "third": 3,
            "fourth": 4,
            "fifth": 5,
            "sixth": 6,
            "seventh": 7,
            "eighth": 8,
            "ninth": 9,
            "tenth": 10,
            "eleventh": 11,
            "twelfth": 12,
            "thirteenth": 13,
            "fourteenth": 14,
            "fifteenth": 15,
            "sixteenth": 16,
            "seventeenth": 17,
            "eighteenth": 18,
            "nineteenth": 19,
            "twentieth": 20,
            "thirtieth": 30,
            "fortieth": 40,
            "fiftieth": 50,
        },
        units={"hundred": 100},
        big_units={"thousand": 10**3, "million": 10**6, "billion": 10**9},
        fillers=frozenset({"and"}),
        point=frozenset({"point"}),
    ),
    roman_items=True,  # statutes number items (i), (ii), (iv)
    clock_24h=False,
    clock_halves={"am": 0, "pm": 12},
    time_patterns=(
        r"(?<![\d.:])(?P<h>[01]?\d|2[0-3]):(?P<m>[0-5]\d)(?![\d:])"
        r"(?:\s?(?P<half>[ap]\.?m\.?)(?![a-z]))?",
    ),
    # A paragraph label opening the text, after an optional article heading:
    # "Article 44  (1) A beneficiary ..." (the Japanese leaves paragraph 1 unnumbered).
    soft_labels=(r"^\s*(?:(?:Article|Section)\s+\d+\s+)?(?P<label>\(\d+\))",),
    # Top-level units only: "paragraph (2)" is often left implicit in translations.
    clause_patterns=(r"\b(?:section|article|clause|chapter)s?\s+(?:no\.\s*)?(?P<number>\d+)\b",),
    clause_list=(
        r"\s*(?:,|,?\s*and|,?\s*or|to|through)\s*(?:(?:section|article|clause|chapter)s?\s+)?"
        r"(?P<number>\d+)\b"
    ),
)
# Negations (PAR-191). "No." before a number is "number", not a negation.
# Group `neg`: a negation. Group `weak`: words a translation renders a negation with
# ("fails to" for ไม่ปฏิบัติ, "unable", "at least" for ไม่น้อยกว่า), which only count in a
# translation; bounds such as "not more than" are `weak`, not negations of the source.
_NEGATIONS = (
    re.compile(
        r"\bwhether\s+or\s+not\b|\bnot\s+only\b"
        r"|(?P<weak>\b(?:not|no)\s+(?:more|less|later|earlier|fewer|greater|longer|shorter"
        r"|lower|higher)\s+than\b|\bnot\s+(?:exceeding|to\s+exceed)\b"
        r"|\b(?:other\s+than|fail(?:s|ed|ing|ure)?|unable|inability|impossible"
        r"|prohibit\w*|forbid\w*|forbade|bann?(?:ed|s)?|refus\w*|reject\w*|deny|denie[sd]"
        r"|denial|lack\w*|free\s+(?:from|of)|exclud\w*|exclusion|except\w*|unless|absen\w*"
        r"|contraven\w*|contrary|violat\w*|non-?\w+|neglect\w*|void|ceas\w*|revok\w*"
        r"|revocation|at\s+least|at\s+most|up\s+to|maximum|minimum|exceed\w*"
        r"|un(?:able|claimed|contested|fair|paid|stable|authori[sz]ed|lawful|known|true"
        r"|sound|inhabited|interrupted|insured|covered|less|reasonabl\w*)"
        r"|in(?:correct|complete|valid|sufficient|adequate|capable|competent|eligible"
        r"|accurate)\w*|dis(?:agree|qualif|allow|continu|approv)\w*)\b)"
        r"|(?P<neg>\b(?:not|never|none|nothing|nobody|neither|nor|cannot|without)\b"
        r"|\bno\b(?!\.?\s*\d)|n't\b)",
        re.IGNORECASE,
    ),
)


class EnglishProfile:
    """English (en)."""

    code = "en"
    name = "English"
    native_name = "English"
    default_locale = "en-GB"
    default_register = "formal"
    sentence_separator = " "
    relative_length = 1.0  # the reference point
    docx_fonts: Mapping[str, str] = MappingProxyType({})  # the document's fonts cover Latin
    ocr_script = "latin"
    speech_to_text_model = "large-v3-turbo"  # OpenAI Whisper (MIT), PAR-89
    subtitle_line_length = 42  # common subtitle guideline

    def split_sentences(self, text: str) -> list[str]:
        sentences: list[str] = []
        buffer = ""
        last = 0
        for match in _SENTENCE_END.finditer(text):
            candidate = buffer + text[last : match.end(1)]
            gap = text[match.end(1) : match.end()]
            last = match.end()
            if candidate.rstrip().lower().endswith(_ABBREVIATIONS):
                buffer = candidate + gap
                continue
            sentences.append(candidate)
            buffer = ""
        sentences.append(buffer + text[last:])
        return [s.strip() for s in sentences if s.strip()]

    def tokenize(self, text: str) -> list[str]:
        return _TOKEN.findall(text)

    def normalize(self, text: str) -> str:
        return base_normalize(text)

    def term_pattern(self, normalized_term: str) -> re.Pattern[str]:
        # Whole words only; allow a regular plural on the last word
        # (claim/claims, policy/policies) and space-or-hyphen between words.
        words = [re.escape(w) for w in re.split(r"[\s-]+", normalized_term) if w]
        last = words[-1]
        if _CONSONANT_Y.search(last):
            last = last[:-1] + "(?:y|ies)"
        else:
            last += "(?:s|es)?"
        body = r"[\s-]+".join([*words[:-1], last])
        return re.compile(rf"(?<!\w){body}(?!\w)")

    def register_options(self) -> list[RegisterOption]:
        return list(_REGISTERS)

    def format_date(self, value: date, locale: str) -> str:
        month = _MONTHS[value.month - 1]
        if locale == "en-US":
            return f"{month} {value.day}, {value.year}"
        return f"{value.day} {month} {value.year}"

    def fix_ocr_text(self, text: str) -> str:
        return text

    def line_breaks(self, text: str) -> list[int]:
        return space_breaks(text)

    def function_words(self) -> frozenset[str]:
        return _FUNCTION_WORDS

    def find_facts(self, text: str) -> list[Fact]:
        return find_facts(text, _FACT_RULES)

    def find_references(self, text: str) -> list[Fact]:
        return find_references(text, _FACT_RULES)

    def negations(self) -> tuple[re.Pattern[str], ...]:
        return _NEGATIONS

    def find_definitions(self, text: str) -> list[str]:
        return find_definitions(text, _DEFINITIONS)
