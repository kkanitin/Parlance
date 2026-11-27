"""Thai language profile.

Uses PyThaiNLP engines that ship their models inside the package (``crfcut`` for
sentences, ``newmm`` for words), so nothing is downloaded at runtime and unit
tests stay offline. Engines are pinned explicitly so a PyThaiNLP default change
cannot silently change segmentation.
"""

import re
from collections.abc import Mapping
from datetime import date
from types import MappingProxyType

from pythainlp.tokenize import sent_tokenize, word_tokenize

from parlance.profiles.base import RegisterOption
from parlance.profiles.common import base_normalize, find_definitions, space_breaks
from parlance.profiles.facts import (
    CLOCK,
    LATIN_NAME,
    DateCalendar,
    Fact,
    FactRules,
    NumeralWords,
    OtherCalendarYears,
    find_facts,
    find_references,
)

SENTENCE_ENGINE = "crfcut"
WORD_ENGINE = "newmm"

# Sara am is sometimes typed as NIKHAHIT + SARA AA instead of the single code point.
_DECOMPOSED_SARA_AM = "\u0e4d\u0e32"
_SARA_AM = "\u0e33"

# Definitions (PAR-172): '“X” หมายความว่า', '“X” หมายความรวมถึง' and
# '(ซึ่งต่อไปนี้เรียกว่า) “X”'.
_TERM = r'["“](?P<term>[^"“”\n]+?)["”]'
_DEFINITIONS = (
    re.compile(_TERM + r"\s*(?:หมายความว่า|หมายความรวมถึง|หมายถึง)"),
    re.compile(r"(?:ต่อไปนี้|ต่อไป)\s*(?:จะ)?เรียกว่า\s*" + _TERM),
)
_THAI_LETTER = re.compile("[ก-ฮ]")
_THAI_DIGIT = re.compile("[๐-๙]")
_NUMBER = re.compile("[0-9๐-๙][0-9๐-๙,.]*")  # Thai consonants ko kai .. ho nokhuk

# Closed-class words a glossary term does not start or end with (glossary extraction,
# PAR-68). Nominalizers (ผู้, การ, ความ, นัก, ผู้รับ) are not here: terms start with them
# (ผู้เอาประกันภัย, การประกันภัย).
_FUNCTION_WORD_LIST = """
    และ หรือ ของ ที่ ซึ่ง อัน ใน จาก กับ แก่ แด่ แต่ โดย เพื่อ ให้ ได้ ไม่ เป็น คือ ว่า ถ้า หาก
    จะ ต้อง นี้ นั้น ไว้ แล้ว ก็ ต่อ เมื่อ ถึง ทั้ง อยู่ ด้วย หรือไม่ ไม่ว่า ดังกล่าว เช่น ตลอด
    จึง เพราะ เนื่องจาก ระหว่าง สำหรับ บรรดา แห่ง"""
_FUNCTION_WORDS = frozenset(_FUNCTION_WORD_LIST.split())
# Buddhist Era = Common Era + 543. Thai official documents use BE years.
BUDDHIST_ERA_OFFSET = 543

_THAI_MONTHS = (
    "มกราคม",
    "กุมภาพันธ์",
    "มีนาคม",
    "เมษายน",
    "พฤษภาคม",
    "มิถุนายน",
    "กรกฎาคม",
    "สิงหาคม",
    "กันยายน",
    "ตุลาคม",
    "พฤศจิกายน",
    "ธันวาคม",
)

_REGISTERS = [
    RegisterOption(
        id="formal_written",
        description="Formal written Thai for official documents and letters.",
        prompt_instruction=(
            "Use formal written Thai (ภาษาเขียนทางการ). "
            "Do not add polite particles such as ครับ or ค่ะ."
        ),
        domain_instructions={
            "insurance": (
                "Use formal written Thai (ภาษาเขียนทางการ) as in Thai insurance policy wording. "
                "Do not add polite particles such as ครับ or ค่ะ."
            ),
            "software-docs": (
                "Use clear written Thai as in Thai software documentation, without polite "
                "particles. Keep product names, commands and metric names in English. Keep "
                "every {{n}} placeholder exactly as written, and write numbers as in the "
                "source (ASCII digits, '.' as the decimal mark)."
            ),
        },
    ),
    RegisterOption(
        id="polite_spoken_male",
        description="Polite customer-facing Thai, male speaker (ครับ).",
        prompt_instruction=(
            "Use polite, customer-friendly Thai. The writer is male: end sentences with ครับ "
            "where natural, and refer to the customer as คุณ or ท่าน."
        ),
    ),
    RegisterOption(
        id="polite_spoken_female",
        description="Polite customer-facing Thai, female speaker (ค่ะ/คะ).",
        prompt_instruction=(
            "Use polite, customer-friendly Thai. The writer is female: end statements with ค่ะ "
            "and questions with คะ where natural, and refer to the customer as คุณ or ท่าน."
        ),
    ),
    RegisterOption(
        id="neutral",
        description="Plain neutral Thai without particles.",
        prompt_instruction="Use clear, neutral Thai without polite particles.",
    ),
]


_THAI_MONTH_ABBREVIATIONS = (
    "ม.ค.",
    "ก.พ.",
    "มี.ค.",
    "เม.ย.",
    "พ.ค.",
    "มิ.ย.",
    "ก.ค.",
    "ส.ค.",
    "ก.ย.",
    "ต.ค.",
    "พ.ย.",
    "ธ.ค.",
)
_FACT_RULES = FactRules(
    word_boundaries=False,
    currency_words={
        "บาท": "THB",
        "ดอลลาร์สหรัฐ": "USD",
        "ดอลลาร์": "USD",
        "เยน": "JPY",
        "ยูโร": "EUR",
        "ด่ง": "VND",
    },
    percent_before=("ร้อยละ",),
    percent_after=("เปอร์เซ็นต์",),
    scale_words={"พัน": 10**3, "หมื่น": 10**4, "แสน": 10**5, "ล้าน": 10**6},
    months={
        **{name: number for number, name in enumerate(_THAI_MONTHS, start=1)},
        **{name: number for number, name in enumerate(_THAI_MONTH_ABBREVIATIONS, start=1)},
    },
    date_patterns=(
        r"{D} {MONTH} (?:ปี )?(?:{ERA} )?{Y}",
        r"{MONTH} (?:ปี )?(?:{ERA} )?{Y}",
        r"{D} {MONTH}",
        r"{D}/{M}/{Y}",
    ),
    eras={
        "พ.ศ.": -BUDDHIST_ERA_OFFSET,
        "พุทธศักราช": -BUDDHIST_ERA_OFFSET,
        "ค.ศ.": 0,
        "คริสต์ศักราช": 0,
    },
    date_calendar=DateCalendar(
        name="Buddhist Era",
        to_common_era=-BUDDHIST_ERA_OFFSET,
        first_year=2400,
    ),
    other_calendar_years=OtherCalendarYears(
        first=2400, last=2700, to_common_era=-BUDDHIST_ERA_OFFSET
    ),
    # Thai writes times with a dot before น. (นาฬิกา): 06.30 น., 22.00-23.00 น.
    time_patterns=(
        CLOCK,
        r"(?<![\d.])(?P<h>[01]?\d|2[0-3])\.(?P<m>[0-5]\d)(?=(?:\s*(?:-|–|ถึง|และ|หรือ)\s*\d{1,2}\.\d{2})?\s*น\.)",
    ),
    two_digit_year_base=2500,  # "ม.ค. 67" is BE 2567
    year_pattern=r"\d{4}|\d{2}",
    # Thai statutes spell amounts out: สองแสนบาท, ร้อยละเจ็ดสิบห้า, ร้อยละหนึ่งจุดห้า.
    numeral_words=NumeralWords(
        digits={
            "ศูนย์": 0,
            "หนึ่ง": 1,
            "เอ็ด": 1,
            "สอง": 2,
            "ยี่": 2,
            "สาม": 3,
            "สี่": 4,
            "ห้า": 5,
            "หก": 6,
            "เจ็ด": 7,
            "แปด": 8,
            "เก้า": 9,
        },
        units={"สิบ": 10, "ร้อย": 100, "พัน": 10**3, "หมื่น": 10**4, "แสน": 10**5},
        big_units={"ล้าน": 10**6},
        point=frozenset({"จุด"}),
        spaced=False,
    ),
    clause_patterns=(r"(?:มาตรา|ข้อ|หมวด)\s*(?P<number>\d+)",),
    clause_list=r"\s*(?:,|และ|หรือ|ถึง)\s*(?P<number>\d+)",
    # Latin-script words in Thai text are names and codes kept as written (ABC Insurance).
    kept_words=LATIN_NAME,
)
# Negations (PAR-191): ไม่ (not ไม่ว่า "regardless"), มิ- before a verb, ห้าม (prohibited),
# ปราศจาก (without).
# Group `weak`: bounds (ไม่เกิน "not more than", ไม่น้อยกว่า "at least") and words that
# render a negation (เว้นแต่ "unless", ขาด "lacks"), which only count in a translation.
# ไม่ว่า "regardless" and หรือไม่ "whether or not" are neither.
_NEGATIONS = (
    re.compile(
        r"ไม่ว่า|หรือไม่"
        r"|(?P<weak>ไม่(?:เกิน|น้อยกว่า|ต่ำกว่า|ถึง|ช้ากว่า|มากกว่า|สูงกว่า)"
        r"|นอกจาก|เว้นแต่|ยกเว้น|ปฏิเสธ|ขาด|ฝ่าฝืน|เพิกถอน|ต้องห้าม|ไร้)"
        r"|(?P<neg>ไม่|มิ(?:ได้|ให้|ใช่|อาจ|ต้อง|ควร|พัก)|ห้าม|ปราศจาก)"
    ),
)


class ThaiProfile:
    """Thai (th). Thai is written without spaces between words."""

    code = "th"
    name = "Thai"
    native_name = "ไทย"
    default_locale = "th-TH"
    default_register = "formal_written"
    sentence_separator = " "  # Thai marks sentence breaks with a space
    # Thai needs about 0.76 English characters' worth: the median length ratio of the
    # reference translations in the public v0.2 test set, in both directions.
    relative_length = 0.76
    # Word draws Thai with the complex-script ("cs") font. Tahoma has Thai glyphs and
    # ships with Windows and macOS, so a translated document renders without font setup.
    docx_fonts: Mapping[str, str] = MappingProxyType({"cs": "Tahoma"})
    ocr_script = "thai"
    # Thonburian Whisper medium (biodatlab, Apache-2.0) as CTranslate2: best Thai CER on
    # the PAR-89 spike sample. A third-party conversion; see docs/usage.md "Audio and video".
    speech_to_text_model = "Vinxscribe/biodatlab-whisper-th-medium-faster"
    subtitle_line_length = 35  # common Thai subtitle guideline (vs 42 for English)

    def split_sentences(self, text: str) -> list[str]:
        # crfcut treats spaces as candidate boundaries, which is how Thai marks
        # sentence/clause breaks; it may over-split long legal clauses.
        raw = sent_tokenize(text, engine=SENTENCE_ENGINE)
        sentences: list[str] = []
        for piece in (s.strip() for s in raw if isinstance(s, str)):
            if not piece:
                continue
            # A fragment with no Thai letters (e.g. the year in "15 มกราคม 2570",
            # a clause number, a code) is not a sentence: keep it with its neighbour.
            if sentences and not _THAI_LETTER.search(piece):
                sentences[-1] = f"{sentences[-1]} {piece}"
            else:
                sentences.append(piece)
        return sentences

    def tokenize(self, text: str) -> list[str]:
        return [t for t in word_tokenize(text, engine=WORD_ENGINE) if t.strip()]

    def normalize(self, text: str) -> str:
        return base_normalize(text.replace(_DECOMPOSED_SARA_AM, _SARA_AM))

    def term_pattern(self, normalized_term: str) -> re.Pattern[str]:
        # Thai has no inter-word spaces, so a term is a plain substring. Overlaps
        # with longer terms are resolved by the matcher (longest match wins).
        return re.compile(re.escape(normalized_term))

    def register_options(self) -> list[RegisterOption]:
        return list(_REGISTERS)

    def format_date(self, value: date, locale: str) -> str:
        if locale == "th-TH":
            year = value.year + BUDDHIST_ERA_OFFSET
            return f"{value.day} {_THAI_MONTHS[value.month - 1]} {year}"
        return value.isoformat()

    def fix_ocr_text(self, text: str) -> str:
        # Thai zero (U+0E50) and Latin "0" look alike, so OCR reads "๑,๐๐๐" as "๑,000".
        # A number that already uses Thai digits gets its Latin zeros back as Thai ones.
        return _NUMBER.sub(
            lambda m: m.group().replace("0", "๐") if _THAI_DIGIT.search(m.group()) else m.group(),
            text,
        )

    def line_breaks(self, text: str) -> list[int]:
        # Word boundaries from the tokenizer (newmm keeps whitespace, so the tokens
        # rebuild the text); if they ever do not, fall back to the spaces.
        tokens = word_tokenize(text, engine=WORD_ENGINE, keep_whitespace=True)
        if "".join(tokens) != text:
            return space_breaks(text)
        offsets, position = [], 0
        for token in tokens[:-1]:
            position += len(token)
            offsets.append(position)
        return offsets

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
