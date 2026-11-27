"""Japanese language profile (rule-based; no tokenizer dependency).

PAR-71 chose substring matching on NFKC-normalised text for glossary terms, as for
Thai: on the Insurance Act, SudachiPy (mode A) split so finely it filtered nothing,
mode C dropped correct hits (告知義務 inside 告知義務違反) and Janome split てん補.
Japanese has no spaces between words, so a term is a substring; overlaps with longer
terms are resolved by the matcher and the post-check (longest glossary term wins).

`tokenize` and `line_breaks` use runs of one script (kanji, hiragana, katakana,
Latin/digits). That is enough for WER on transcripts and subtitle line breaks; if
either needs real words later, a pure-Python tokenizer (Janome) can go in an extra.
"""

import itertools
import re
import unicodedata
from collections.abc import Mapping
from datetime import date
from types import MappingProxyType

from parlance.profiles.base import RegisterOption
from parlance.profiles.common import base_normalize, find_definitions, space_breaks
from parlance.profiles.facts import (
    LATIN_NAME,
    Fact,
    FactRules,
    NumeralWords,
    find_facts,
    find_references,
)

_KANJI = "㐀-䶿一-鿿豈-﫿々〆〇ヶ"
_HIRAGANA = "ぁ-ゟ"
_KATAKANA = "゠-ヿㇰ-ㇿｦ-ﾟ"
_LATIN = "A-Za-z0-9０-９Ａ-Ｚａ-ｚ"
_TOKEN = re.compile(
    rf"[{_KANJI}]+|[{_HIRAGANA}]+|[{_KATAKANA}]+|[{_LATIN}]+(?:['.,-][{_LATIN}]+)*|\S"
)
# Particles and grammatical endings a glossary term does not start or end with (glossary
# extraction, PAR-68). Tokens are runs of one script, so these are whole hiragana runs
# and conjunction kanji; a hiragana run that is part of a term (てん補) is not here.
_FUNCTION_WORD_LIST = """
    の に は を が と で も へ や か な から まで より など ね よ
    において における について による により によって に対し に対する として とする とは
    する し した して される され された ます です である であって であり ない
    こと もの ため ところ とき 場合 その この これ それ 当該 及び 並びに 又は 若しくは 等"""
_FUNCTION_WORDS = frozenset(_FUNCTION_WORD_LIST.split())
# Definitions (PAR-172): '「X」とは' and the in-line '（以下「X」という。）', which
# Japanese statutes use far more than a definitions article.
_DEFINITIONS = (
    re.compile(r"「(?P<term>[^「」\n]+)」とは"),
    re.compile(r"「(?P<term>[^「」\n]+)」という"),
)
_HIRAGANA_CHAR = re.compile(f"[{_HIRAGANA}]")
_ASCII_WORD = re.compile("[a-z0-9]")

# Sentence ends: full stop and exclamation/question marks (full- and half-width).
_SENTENCE_END = frozenset("。！？!?")
_OPENING = "「『（(【〔［[｛{〈《“‘"
_CLOSING = "」』）)】〕］]｝}〉》”’"
# Closing, final-quote, other and dash punctuation never starts a line.
_NO_BREAK_BEFORE = frozenset({"Pe", "Pf", "Po", "Pd"})
# Punctuation after which a subtitle line may break.
_BREAK_AFTER = frozenset("、。，！？!?・")

# Middle dot between the words of a compound (クーリング・オフ): optional, like the space
# or hyphen between English words. A layout space (a PDF line wrap) is tolerated too.
_JOINER = r"[\s・]?"
# Spellings of the same legal word in kanji or with kana for a non-joyo kanji (交ぜ書き):
# statutes write てん補, policy wording often 填補. Either form matches the other.
_SPELLING_VARIANTS: tuple[tuple[str, ...], ...] = (
    ("填補", "てん補"),
    ("毀損", "き損"),
    ("遡及", "そ及"),
    ("瑕疵", "かし"),
)

# Japanese era (gengō) start dates. Dates before 1873 (the lunar calendar) are given in
# the Gregorian form.
_ERAS = (
    (date(2019, 5, 1), "令和"),
    (date(1989, 1, 8), "平成"),
    (date(1926, 12, 25), "昭和"),
    (date(1912, 7, 30), "大正"),
    (date(1873, 1, 1), "明治"),
)
_KANJI_NUMERAL = "〇零一二三四五六七八九十百千"
# Counters after which a kanji numeral is a number for sure (第三条, 二年, 五万円).
_COUNTERS = (
    "条",
    "項",
    "号",
    "年",
    "月",
    "日",
    "円",
    "歳",
    "回",
    "件",
    "割",
    "倍",
    "箇月",
    "か月",
    "ヶ月",
    "カ月",
    "週間",
    "時間",
    "名",
    "章",
    "節",
    "款",
)
_FACT_RULES = FactRules(
    word_boundaries=False,
    currency_words={"円": "JPY", "ドル": "USD", "バーツ": "THB", "ユーロ": "EUR", "ドン": "VND"},
    percent_after=("パーセント",),
    scale_words={"千": 10**3, "万": 10**4, "億": 10**8, "兆": 10**12},
    date_patterns=(
        r"(?:{ERA})?{Y}年{M}月{D}日",
        r"(?:{ERA})?{Y}年{M}月",
        r"{M}月{D}日",
        r"{Y}/{M}/{D}",
    ),
    month_patterns=(r"{M}月(?![\d〇一二三四五六七八九十])",),
    # Era name -> years added for the Common Era (令和6年 = 2024). Meiji years count from
    # 1868, not from 1873 (where `_ERAS` starts, with the Gregorian calendar).
    eras={"令和": 2018, "平成": 1988, "昭和": 1925, "大正": 1911, "明治": 1867, "西暦": 0},
    era_one=("元",),
    numeral_pattern=rf"\d{{1,2}}|[{_KANJI_NUMERAL}]+",
    year_pattern=rf"\d{{1,4}}|[{_KANJI_NUMERAL}]+|元",
    # Statutes write numbers in kanji: 第十二条, 百万円, 二〇二四年.
    numeral_words=NumeralWords(
        digits={
            "〇": 0,
            "零": 0,
            "一": 1,
            "二": 2,
            "三": 3,
            "四": 4,
            "五": 5,
            "六": 6,
            "七": 7,
            "八": 8,
            "九": 9,
        },
        units={"十": 10, "百": 100, "千": 10**3},
        big_units={"万": 10**4, "億": 10**8, "兆": 10**12},
        positional=True,
        spaced=False,
        # Not hard_before 第: 第三者 is "third party". 第三条 is hard through 条.
        hard_after=_COUNTERS,
        hard_at_start=True,
    ),
    # Articles, chapters and sections (第五条, 第2章, 第一節); not 項/号, which translations
    # often leave implicit ("Article 5 (2)").
    clause_patterns=(rf"第(?P<number>\d+|[{_KANJI_NUMERAL}]+)(?:条|章|節)",),
    kept_words=LATIN_NAME,
)
# Negations (PAR-191): verbal endings only (group `neg`). Obligations that contain ない
# (しなければならない "must") are consumed first by `_NOT_NEGATIONS`, and so are words that
# only contain the characters: 少ない "few", 損ない "impair", ないし "to/or" (ranges), 必ず
# "always", まず "first", ずつ "each", 問わず "regardless", 準ずる-type verbs (ずる/ずれ).
# Group `weak`: bounds (満たない "less than") and kanji that render a negation (不実 "false",
# 無効 "void", 未払 "unpaid", 以外 "other than", 除く "except"), counted in a translation only.
_NOT_NEGATIONS = (
    "なければならない|なければならず|なくてはならない|なければいけない|ねばならない"
    "|ざるを得ない|少な|損な|ないし|必ず|まず|ずつ|はず|問わず|ずる|ずれ|ずべき"
)
_NEGATIONS = (
    re.compile(
        rf"(?:{_NOT_NEGATIONS})"
        r"|(?P<weak>満たない|超えない|下らない|不|非|無|未|禁止|拒|欠|以外|除)"
        r"|(?P<neg>ない|なかっ|なく|ません|ず|ぬ|ざる)"
    ),
)
# BCP-47 calendar extension asking for era years, e.g. "ja-JP-u-ca-japanese".
ERA_CALENDAR = "-u-ca-japanese"

_REGISTERS = [
    RegisterOption(
        id="formal_written",
        description="Formal written Japanese (である調) for official documents.",
        prompt_instruction=(
            "Use formal written Japanese in the plain style (である調). Do not use です・ます."
        ),
        domain_instructions={
            "insurance": (
                "Use formal written Japanese in the plain style (である調), as in Japanese "
                "statutes and insurance policy wording. Do not use です・ます."
            ),
            "software-docs": (
                "Use formal written Japanese in the plain style (である調), as in Japanese "
                "technical documentation. Do not use です・ます. "
                "Keep product names, commands and metric names in English. Keep every {{n}} "
                "placeholder exactly as written, and write numbers as in the source (ASCII "
                "digits, '.' as the decimal mark)."
            ),
        },
    ),
    RegisterOption(
        id="polite",
        description="Polite Japanese (です・ます調) for letters and emails to customers.",
        prompt_instruction=(
            "Use polite Japanese (です・ます調) suitable for a letter or email to a "
            "customer. Refer to the customer as お客様."
        ),
    ),
    RegisterOption(
        id="honorific",
        description="Honorific business Japanese (敬語) for formal customer correspondence.",
        prompt_instruction=(
            "Use formal business Japanese with honorific and humble language (尊敬語・謙譲語), "
            "as in a formal business letter to a customer."
        ),
        domain_instructions={
            "insurance": (
                "Use formal business Japanese with honorific and humble language (尊敬語・謙譲語), "
                "as in a formal letter from an insurer to a customer."
            ),
        },
    ),
]


def _variant_alternatives(term: str, at: int) -> tuple[tuple[str, ...], int] | None:
    """The spelling group starting at ``term[at:]`` and the length of the form there."""
    for group in _SPELLING_VARIANTS:
        for form in group:
            if term.startswith(form, at):
                return group, len(form)
    return None


def _chars(text: str) -> str:
    return _JOINER.join(re.escape(char) for char in text)


def era_year(value: date) -> tuple[str, int] | None:
    """(era name, year of the era) for ``value``; None before 1873."""
    for start, name in _ERAS:
        if value >= start:
            return name, value.year - start.year + 1
    return None


def _split(text: str, *, nested: bool) -> list[str]:
    """Cut after each sentence end outside brackets (inside too when not ``nested``)."""
    sentences: list[str] = []
    depth = 0
    start = 0
    position = 0
    while position < len(text):
        char = text[position]
        if nested and char in _OPENING:
            depth += 1
        elif nested and char in _CLOSING:
            depth = max(0, depth - 1)
        elif char in _SENTENCE_END and depth == 0:
            end = position + 1
            # Keep "？！", "。」" (a stray closer) and the like with the sentence they end.
            while end < len(text) and (text[end] in _SENTENCE_END or text[end] in _CLOSING):
                end += 1
            sentences.append(text[start:end])
            start = position = end
            continue
        position += 1
    sentences.append(text[start:])
    return [s.strip() for s in sentences if s.strip()]


def _brackets_balance(text: str) -> bool:
    depth = 0
    for char in text:
        if char in _OPENING:
            depth += 1
        elif char in _CLOSING:
            depth -= 1
            if depth < 0:
                return False
    return depth == 0


class JapaneseProfile:
    """Japanese (ja). Written without spaces between words, in mixed scripts."""

    code = "ja"
    name = "Japanese"
    native_name = "日本語"
    default_locale = "ja-JP"
    default_register = "formal_written"
    sentence_separator = ""  # Japanese sentences follow each other without a space
    # Median character-length ratio Japanese/English: 0.31 on the Insurance Act's line
    # pairs, 0.42 on FLEURS ja_jp/en_us test sentences (PAR-71/72). The higher one is
    # used, so a correct en→ja translation of general text is not flagged as too long.
    relative_length = 0.42
    # Word picks its East Asian font from the document theme.
    docx_fonts: Mapping[str, str] = MappingProxyType({})
    ocr_script = "japanese"  # no RapidOCR model wired up for it yet, so OCR is refused
    # Whisper large-v3-turbo (MIT) handles Japanese; not measured here (PAR-89 chose
    # models for th/en only). Override with PARLANCE_SPEECH_TO_TEXT_MODELS.
    speech_to_text_model = "large-v3-turbo"
    subtitle_line_length = 13  # common Japanese subtitle guideline (full-width characters)

    def split_sentences(self, text: str) -> list[str]:
        # A full stop inside brackets (「…です。」と述べた。) does not end the sentence.
        # Unbalanced brackets (a quote cut off by the block) would swallow every later
        # sentence, so then brackets are ignored.
        return _split(text, nested=_brackets_balance(text))

    def tokenize(self, text: str) -> list[str]:
        return _TOKEN.findall(text)

    def normalize(self, text: str) -> str:
        # NFKC folds full-width Latin letters and digits, half-width katakana and the
        # ideographic space; it can change the length (㈱ → (株)).
        return base_normalize(unicodedata.normalize("NFKC", text))

    def term_pattern(self, normalized_term: str) -> re.Pattern[str]:
        # Substring match (no word spaces). Middle dots in the term are optional and
        # known kanji/kana spellings match each other; overlaps with longer terms are
        # resolved by the matcher and the post-check.
        # A space in the term is covered by the optional joiner between characters.
        term = "".join(char for char in normalized_term if char != "・" and not char.isspace())
        parts: list[str] = []
        at = 0
        while at < len(term):
            variants = _variant_alternatives(term, at)
            if variants is not None:
                group, length = variants
                parts.append("(?:" + "|".join(_chars(form) for form in group) + ")")
                at += length
            else:
                parts.append(re.escape(term[at]))
                at += 1
        body = _JOINER.join(parts)
        # A Latin word in Japanese text (ID, ATM) must not match inside a longer word.
        if term and _ASCII_WORD.match(term[0]):
            body = "(?<![a-z0-9])" + body
        if term and _ASCII_WORD.match(term[-1]):
            body += "(?![a-z0-9])"
        return re.compile(body)

    def register_options(self) -> list[RegisterOption]:
        return list(_REGISTERS)

    def format_date(self, value: date, locale: str) -> str:
        if locale.endswith(ERA_CALENDAR):
            era = era_year(value)
            if era is not None:
                name, year = era
                return f"{name}{'元' if year == 1 else year}年{value.month}月{value.day}日"
        if locale.startswith("ja"):
            return f"{value.year}年{value.month}月{value.day}日"
        return value.isoformat()

    def fix_ocr_text(self, text: str) -> str:
        return text

    def line_breaks(self, text: str) -> list[int]:
        # Roughly between phrases (bunsetsu): after a hiragana run (particle or verb
        # ending) or punctuation, before the next word; also at spaces. Never inside a
        # run of one script, so small kana and ー stay with their word.
        offsets = set(space_breaks(text))
        tokens = list(_TOKEN.finditer(text))
        for before, after in itertools.pairwise(tokens):
            last = before.group()[-1]
            first = after.group()[0]
            if unicodedata.category(first) in _NO_BREAK_BEFORE:
                continue  # 。、」 stay at the end of the line (kinsoku)
            after_phrase = _HIRAGANA_CHAR.match(last) and not _HIRAGANA_CHAR.match(first)
            if after_phrase or last in _BREAK_AFTER:
                offsets.add(after.start())
        return sorted(o for o in offsets if 0 < o < len(text))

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
