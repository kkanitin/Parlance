"""Vietnamese language profile (rule-based; no word segmenter).

Vietnamese is written in Latin script with a space between every syllable, so a
multi-syllable word ("bảo hiểm") is several space-separated syllables. PAR-71 found
that glossary terms match as syllable sequences with word boundaries on normalised
text, and that a word segmenter (pyvi, underthesea) adds nothing for matching: on the
Law on Insurance Business the boundary pattern never rejected a substring hit.
Overlapping terms ("đồng bảo hiểm" inside "hợp đồng bảo hiểm") are resolved by the
matcher and the post-check (the longest glossary term wins).

`normalize` puts the tone mark in one place. The same official text writes both "hòa"
and "hoà", "khỏe" and "khoẻ" (old and new placement for oa, oe, uy at the end of a
syllable); NFC keeps them apart. The old placement (on the first vowel) is used, and
the length never changes, so offsets line up with the displayed text.
"""

import re
from collections.abc import Mapping
from datetime import date
from types import MappingProxyType

from parlance.profiles.base import RegisterOption
from parlance.profiles.common import base_normalize, find_definitions, space_breaks
from parlance.profiles.facts import Fact, FactRules, NumeralWords, find_facts, find_references

# Abbreviations that end with a period but do not end a sentence.
_ABBREVIATIONS = ("v.v.", "tp.", "tr.", "ths.", "ts.", "gs.", "pgs.", "nxb.", "e.g.", "i.e.")
# A sentence ends at . ! ? or … followed by space; closing quotes/brackets stay with it.
_SENTENCE_END = re.compile(r"(?<=[.!?…])([\"'”’)\]]*)\s+")
# "1." or "a." on its own, and legal headings "Điều 1." / "Khoản 2.": not a sentence.
_ENUMERATOR = re.compile(r"(?:^|\s)(?:\d+|[a-zđ])\.$|(?:điều|khoản|chương|mục|phần)\s+\d+\.$")
# Definitions (PAR-172): '"X" là', '"X" được hiểu là' and a definitions article's
# numbered '1. X là …' items (after 'được hiểu như sau').
_TERM = r'["“](?P<term>[^"“”\n]+?)["”]'
_DEFINITIONS = (
    re.compile(_TERM + r"\s+(?:được\s+hiểu\s+là|có\s+nghĩa\s+là|là)\b"),
    re.compile(
        r"(?:^|\s)\d{1,2}\.\s+"
        r'(?P<term>[^\W\d][^.:;\n"“”]{0,60}?)\s+(?:được\s+hiểu\s+)?là\s'
    ),
)
_TOKEN = re.compile(r"\w+(?:[-']\w+)*|[^\w\s]")

# Closed-class words a glossary term does not start or end with (glossary extraction,
# PAR-68). Syllables, normalized. Classifiers that open terms (người, nhà, bên, sự) are
# not here ("người được bảo hiểm", "nhà khoa học").
_FUNCTION_WORD_LIST = """
    và của các những là có được cho với trong theo này đó kia khi để thì mà hoặc hay từ
    đến về không một bị đã sẽ đang ra vào tại như nếu cũng rằng do bởi trên dưới sau trước
    ở cùng đều vẫn còn rất lại nên vì nhưng hơn"""
_FUNCTION_WORDS = frozenset(_FUNCTION_WORD_LIST.split())
# Old tone placement for oa, oe, uy closing a syllable: "hoà" -> "hòa", "thuỷ" -> "thủy".
# Not after q ("quý": u belongs to qu, the tone stays on y). Each is two characters for
# two characters, so normalising never changes the length.
_TONED = {
    "a": "àáảãạ",
    "e": "èéẻẽẹ",
    "y": "ỳýỷỹỵ",
    "o": "òóỏõọ",
    "u": "ùúủũụ",
}
_NEW_TO_OLD: dict[str, str] = {}
for _first, _second in (("o", "a"), ("o", "e"), ("u", "y")):
    for _index, _mark in enumerate(_TONED[_second]):
        _NEW_TO_OLD[_first + _mark] = _TONED[_first][_index] + _second
_NEW_PLACEMENT = re.compile(r"(?<!q)(" + "|".join(sorted(_NEW_TO_OLD)) + r")(?!\w)")

_REGISTERS = [
    RegisterOption(
        id="formal_written",
        description="Formal written Vietnamese for official documents and letters.",
        prompt_instruction=(
            "Use formal written Vietnamese: precise, impersonal, no conversational particles."
        ),
        domain_instructions={
            "insurance": (
                "Use formal written Vietnamese as in Vietnamese laws and insurance policy "
                "wording (văn phong pháp lý): precise, impersonal, no conversational particles."
            ),
            "software-docs": (
                "Use formal written Vietnamese as in Vietnamese technical documentation: "
                "precise, impersonal, no conversational particles. "
                "Keep product names, commands and metric names in English. Keep every {{n}} "
                "placeholder exactly as written, and write numbers as in the source (ASCII "
                "digits, '.' as the decimal mark)."
            ),
        },
    ),
    RegisterOption(
        id="polite",
        description="Polite Vietnamese for letters and emails to customers.",
        prompt_instruction=(
            "Use polite, customer-friendly Vietnamese for a letter or email to a customer. "
            "Address the customer as Quý khách."
        ),
    ),
    RegisterOption(
        id="neutral",
        description="Plain neutral Vietnamese.",
        prompt_instruction="Use clear, neutral Vietnamese.",
    ),
]

# Vietnamese groups thousands with "." and writes decimals with "," (40.000; 1,5), but
# text translated from English often keeps "2.4": both readings of a number count.
_FACT_RULES = FactRules(
    decimal_comma=True,
    currency_words={
        "đồng": "VND",
        "đ": "VND",
        "baht": "THB",
        "bạt": "THB",
        "yên": "JPY",
        "đô la": "USD",
        "đô-la": "USD",
        "euro": "EUR",
    },
    percent_after=("phần trăm",),
    scale_words={"nghìn": 10**3, "ngàn": 10**3, "triệu": 10**6, "tỷ": 10**9, "tỉ": 10**9},
    # Months are numbered (tháng 9) or named with a number word (tháng Chín, tháng Giêng).
    months={
        "giêng": 1,
        "một": 1,
        "hai": 2,
        "ba": 3,
        "tư": 4,
        "bốn": 4,
        "năm": 5,
        "sáu": 6,
        "bảy": 7,
        "tám": 8,
        "chín": 9,
        "mười": 10,
        "mười một": 11,
        "mười hai": 12,
        "chạp": 12,
    },
    date_patterns=(
        r"ngày {D} tháng {M} năm {Y}",
        r"ngày {D} tháng {MONTH} năm {Y}",
        r"tháng {M} năm {Y}",
        r"tháng {MONTH} năm {Y}",
        r"ngày {D} tháng {M}",
        r"ngày {D} tháng {MONTH}",
        r"{D}/{M}/{Y}",
        r"{D}-{M}-{Y}",
    ),
    month_patterns=(r"tháng {M}(?![\d/])",),
    # 11:35 tối (evening), 10:00 đêm (night), 7:00 sáng (morning): a 12-hour clock.
    clock_24h=False,
    clock_halves={"sáng": 0, "trưa": 12, "chiều": 12, "tối": 12, "đêm": 12},
    time_patterns=(
        r"(?<![\d.:])(?P<h>[01]?\d|2[0-3]):(?P<m>[0-5]\d)(?![\d:])"
        r"(?:\s?(?P<half>sáng|trưa|chiều|tối|đêm)(?![^\W\d_]))?",
    ),
    numeral_words=NumeralWords(
        digits={
            "không": 0,
            "một": 1,
            "mốt": 1,
            "hai": 2,
            "ba": 3,
            "bốn": 4,
            "tư": 4,
            "năm": 5,
            "lăm": 5,
            "nhăm": 5,
            "sáu": 6,
            "bảy": 7,
            "tám": 8,
            "chín": 9,
        },
        additive={"mười": 10},
        units={"mươi": 10, "trăm": 100},
        big_units={"nghìn": 10**3, "ngàn": 10**3, "triệu": 10**6, "tỷ": 10**9, "tỉ": 10**9},
        fillers=frozenset({"linh", "lẻ"}),
        point=frozenset({"phẩy"}),
    ),
    clause_patterns=(r"\b(?:điều|khoản|chương)\s+(?P<number>\d+)\b",),
    clause_list=r"\s*(?:,|và|hoặc|đến)\s*(?P<number>\d+)\b",
)
# Negations (PAR-191). Not the không of hàng không (aviation), không gian (space), không
# khí (air), không trung (sky), tĩnh không (clearance), hay/hoặc không "whether or not",
# không phân biệt "regardless" or không lâu sau "shortly after". Group `weak`: bounds
# (không quá "not more than") and words that render a negation (trừ "except", thiếu
# "lacks"), which only count in a translation.
_NEGATIONS = (
    re.compile(
        r"\b(?:hàng|tĩnh)\s+không\b|\b(?:hay|hoặc)\s+không\b"
        r"|\bkhông\s+(?:gian|khí|trung|phân\s+biệt|lâu\s+sau)\b"
        r"|(?P<weak>\bkhông\s+(?:quá|vượt\s+quá|ít\s+hơn|dưới|thấp\s+hơn|chậm\s+hơn"
        r"|sớm\s+hơn|nhiều\s+hơn)\b|\b(?:ngoài|trừ|miễn|từ\s+chối|thiếu|vi\s+phạm)\b)"
        r"|(?P<neg>\b(?:không|chưa|chẳng|chả|đừng|chớ|cấm)\b)",
        re.IGNORECASE,
    ),
)


def old_tone_placement(text: str) -> str:
    """``text`` with oa/oe/uy tone marks on the first vowel ("hoà" -> "hòa"); same length."""
    return _NEW_PLACEMENT.sub(lambda match: _NEW_TO_OLD[match.group(1)], text)


def _leading_zero(value: int, below: int) -> str:
    return f"{value:02d}" if value < below else str(value)


class VietnameseProfile:
    """Vietnamese (vi). Latin script, a space between every syllable."""

    code = "vi"
    name = "Vietnamese"
    native_name = "Tiếng Việt"
    default_locale = "vi-VN"
    default_register = "formal_written"
    sentence_separator = " "
    # Median character-length ratio Vietnamese/English: 1.04 on FLEURS vi_vn/en_us test
    # sentences (PAR-111).
    relative_length = 1.04
    docx_fonts: Mapping[str, str] = MappingProxyType({})  # the document's fonts cover Latin script
    ocr_script = "vietnamese"  # not "latin": its tone marks are unmeasured; OCR is refused
    # Whisper large-v3-turbo (MIT) handles Vietnamese; not measured here (PAR-89 chose
    # models for th/en only). Override with PARLANCE_SPEECH_TO_TEXT_MODELS.
    speech_to_text_model = "large-v3-turbo"
    subtitle_line_length = 42  # Latin script: the common subtitle guideline, as English

    def split_sentences(self, text: str) -> list[str]:
        sentences: list[str] = []
        buffer = ""
        last = 0
        for match in _SENTENCE_END.finditer(text):
            following = text[match.end() : match.end() + 2].lstrip("\"'“‘([")
            if not following or not (following[0].isupper() or following[0].isdigit()):
                continue  # a period inside a sentence ("1.000 đồng", "v.v. và")
            candidate = buffer + text[last : match.end(1)]
            gap = text[match.end(1) : match.end()]
            last = match.end()
            lowered = candidate.rstrip().lower()
            if lowered.endswith(_ABBREVIATIONS) or _ENUMERATOR.search(lowered):
                buffer = candidate + gap
                continue
            sentences.append(candidate)
            buffer = ""
        sentences.append(buffer + text[last:])
        return [s.strip() for s in sentences if s.strip()]

    def tokenize(self, text: str) -> list[str]:
        return _TOKEN.findall(text)

    def normalize(self, text: str) -> str:
        # base_normalize: NFC (composed and decomposed diacritics match), zero-width
        # characters dropped, whitespace collapsed, casefold.
        return old_tone_placement(base_normalize(text))

    def term_pattern(self, normalized_term: str) -> re.Pattern[str]:
        # Whole syllables only ("bảo hiểm" not inside "bảo hiểmx"); any run of spaces or
        # a hyphen between syllables. No inflection: Vietnamese does not inflect.
        syllables = [re.escape(s) for s in re.split(r"[\s-]+", normalized_term) if s]
        return re.compile(r"(?<!\w)" + r"[\s-]+".join(syllables) + r"(?!\w)")

    def register_options(self) -> list[RegisterOption]:
        return list(_REGISTERS)

    def format_date(self, value: date, locale: str) -> str:
        if locale.startswith("vi"):
            # Decree 30/2020/ND-CP (administrative documents): a zero before days 1-9 and
            # before months 1 and 2, so the date cannot be altered.
            day = _leading_zero(value.day, 10)
            month = _leading_zero(value.month, 3)
            return f"ngày {day} tháng {month} năm {value.year}"
        return value.isoformat()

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
