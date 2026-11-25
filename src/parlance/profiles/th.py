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
from parlance.profiles.common import base_normalize, space_breaks

SENTENCE_ENGINE = "crfcut"
WORD_ENGINE = "newmm"

# Sara am is sometimes typed as NIKHAHIT + SARA AA instead of the single code point.
_DECOMPOSED_SARA_AM = "\u0e4d\u0e32"
_SARA_AM = "\u0e33"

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
