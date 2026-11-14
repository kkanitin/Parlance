"""Japanese profile (PAR-72): sentences, term matching, dates, tokens and line breaks."""

from datetime import date
from pathlib import Path

import pytest

from parlance.glossary.importer import reverse_terms
from parlance.glossary.matcher import GlossaryMatcher
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, Mode, TranslationRequest
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.pipeline.runner import TranslationPipeline
from parlance.pipeline.term_checker import check_terms
from parlance.profiles import get_profile, resolve_register
from parlance.subtitles.formats import wrap_lines
from parlance.terminology_qa.check import check_pair
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from tests.fakes import FakeChatModel

JA = get_profile("ja")


def _term(term_id: str, source_term: str, target_term: str = "x", **kwargs: object) -> GlossaryTerm:
    return GlossaryTerm(
        term_id=term_id,
        source_lang="ja",
        target_lang="en",
        domain="insurance",
        source_term=source_term,
        target_term=target_term,
        **kwargs,
    )


def _found(terms: list[GlossaryTerm], text: str) -> list[str]:
    return [t.term_id for t in GlossaryMatcher(terms, JA).find_terms(text)]


# --- registry and registers -------------------------------------------------------


def test_registry_resolves_japanese() -> None:
    assert get_profile("ja").code == "ja"
    assert get_profile("ja-JP").name == "Japanese"


def test_registers_distinguish_plain_and_polite_style() -> None:
    assert "である" in resolve_register(JA, None).prompt_instruction
    assert "です・ます" in resolve_register(JA, "polite").prompt_instruction
    assert resolve_register(JA, "honorific").id == "honorific"


# --- sentences -------------------------------------------------------------------


def test_sentences_split_on_japanese_full_stops_and_marks() -> None:
    text = "保険料を支払う。保険金は支払われますか？はい！"
    assert JA.split_sentences(text) == ["保険料を支払う。", "保険金は支払われますか？", "はい！"]


def test_full_stop_inside_brackets_does_not_end_the_sentence() -> None:
    text = "担当者は「保険金を支払います。」と述べた。次の文。"
    assert JA.split_sentences(text) == ["担当者は「保険金を支払います。」と述べた。", "次の文。"]


def test_closing_bracket_stays_with_the_sentence_it_ends() -> None:
    # Unbalanced: the quote opened in an earlier block. Brackets are then ignored.
    sentences = JA.split_sentences("ご確認ください。」次に進む。")
    assert sentences == ["ご確認ください。」", "次に進む。"]


def test_repeated_marks_and_trailing_text_without_a_full_stop() -> None:
    assert JA.split_sentences("本当ですか？！ 第一条") == ["本当ですか？！", "第一条"]


def test_half_width_marks_end_sentences() -> None:
    assert JA.split_sentences("OK!次へ?") == ["OK!", "次へ?"]


# --- normalization and term matching ---------------------------------------------


def test_normalize_folds_full_width_and_half_width_forms() -> None:
    assert JA.normalize("ＡＴＭ　１２３") == "atm 123"  # full-width Latin, ideographic space
    assert JA.normalize("ｶﾞｲﾄﾞ") == "ガイド"  # half-width katakana with a voicing mark
    assert JA.normalize("保険\u200b金") == "保険金"


def test_term_is_found_without_word_spaces() -> None:
    terms = [_term("premium", "保険料")]
    assert _found(terms, "契約者は保険料を支払う。") == ["premium"]


def test_longer_term_wins_over_the_term_it_contains() -> None:
    # 135 of 279 occurrences of 保険者 in the Insurance Act are inside 被保険者 (PAR-71).
    terms = [_term("insurer", "保険者"), _term("insured", "被保険者")]
    assert _found(terms, "被保険者は通知する。") == ["insured"]
    assert _found(terms, "保険者は被保険者に通知する。") == ["insurer", "insured"]


def test_full_width_and_half_width_katakana_match_each_other() -> None:
    terms = [_term("cooling-off", "クーリングオフ")]
    assert _found(terms, "ｸｰﾘﾝｸﾞｵﾌができる。") == ["cooling-off"]


def test_middle_dot_between_words_is_optional() -> None:
    with_dot = [_term("cooling-off", "クーリング・オフ")]
    without_dot = [_term("cooling-off", "クーリングオフ")]
    assert _found(with_dot, "クーリングオフの期間") == ["cooling-off"]
    assert _found(without_dot, "クーリング・オフの期間") == ["cooling-off"]


@pytest.mark.parametrize(
    ("term", "text"),
    [("てん補", "損害を填補する。"), ("填補", "損害をてん補する。"), ("毀損", "建物のき損")],
)
def test_kanji_and_kana_spellings_match_each_other(term: str, text: str) -> None:
    assert _found([_term("t", term)], text) == ["t"]


def test_full_width_digits_and_latin_in_a_term() -> None:
    assert _found([_term("form", "様式第１号")], "様式第1号を提出する。") == ["form"]


def test_layout_space_inside_a_term_still_matches() -> None:
    assert _found([_term("premium", "保険料")], "保険\n料の額") == ["premium"]


def test_latin_term_does_not_match_inside_a_longer_word() -> None:
    terms = [_term("id", "ID")]
    assert _found(terms, "IDEAの資料") == []
    assert _found(terms, "お客様IDを入力") == ["id"]


def test_similar_long_terms_are_not_fuzzy_matched_for_each_other() -> None:
    # 2 of 10 characters differ: below the matcher's fuzzy threshold.
    terms = [_term("fixed", "傷害疾病定額保険契約")]
    assert _found(terms, "傷害疾病損害保険契約を締結する。") == []


def test_post_check_on_japanese_output() -> None:
    insurer = GlossaryTerm(
        term_id="insurer",
        source_lang="en",
        target_lang="ja",
        domain="insurance",
        source_term="insurer",
        target_term="保険者",
    )
    insured = insurer.model_copy(
        update={"term_id": "insured", "source_term": "insured", "target_term": "被保険者"}
    )
    glossary = [insurer, insured]
    assert check_terms([insurer], "被保険者に通知する。", JA, glossary=glossary).missed == [
        "insurer"
    ]
    assert check_terms([insurer], "保険者が通知する。", JA, glossary=glossary).hit == ["insurer"]


# --- dates -----------------------------------------------------------------------


def test_date_in_japanese_gregorian_form() -> None:
    assert JA.format_date(date(2026, 11, 10), "ja-JP") == "2026年11月10日"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (date(2026, 11, 10), "令和8年11月10日"),
        (date(2019, 5, 1), "令和元年5月1日"),  # first year of an era is 元年
        (date(2019, 4, 30), "平成31年4月30日"),
        (date(1989, 1, 7), "昭和64年1月7日"),
        (date(1989, 1, 8), "平成元年1月8日"),
        (date(2008, 6, 6), "平成20年6月6日"),  # Insurance Act, Act No. 56 of 2008
    ],
)
def test_date_in_japanese_era_years(value: date, expected: str) -> None:
    assert JA.format_date(value, "ja-JP-u-ca-japanese") == expected


def test_date_before_the_gregorian_calendar_in_japan_falls_back() -> None:
    assert JA.format_date(date(1868, 10, 23), "ja-JP-u-ca-japanese") == "1868年10月23日"


def test_date_for_another_locale_is_iso() -> None:
    assert JA.format_date(date(2026, 11, 10), "en-GB") == "2026-11-10"


# --- tokens and subtitle line breaks ---------------------------------------------


def test_tokens_are_runs_of_one_script() -> None:
    assert JA.tokenize("被保険者は人々のためにATMとサービスを3ヶ月使う。") == [
        "被保険者",
        "は",
        "人々",
        "のために",
        "ATM",
        "と",
        "サービス",
        "を",
        "3",
        "ヶ月使",  # kanji run: no dictionary, so words are not separated within a script
        "う",
        "。",
    ]


def test_line_breaks_fall_after_particles_never_inside_a_word() -> None:
    text = "保険金受取人は保険金を請求することができる。"
    breaks = JA.line_breaks(text)
    assert breaks == [text.index("保険金を"), text.index("請求")]
    for offset in breaks:
        assert text[offset - 1] in "はを"  # after a particle


def test_line_breaks_keep_long_vowel_mark_and_small_kana_with_their_word() -> None:
    text = "サービスのチェックを行う"
    breaks = JA.line_breaks(text)
    assert text.index("ー") not in breaks
    assert text.index("ェ") not in breaks
    assert text.index("チ") in breaks


def test_subtitle_lines_wrap_at_japanese_phrase_boundaries() -> None:
    text = "保険金受取人は保険金を請求することができる。"
    lines = wrap_lines(text, JA)
    assert "".join(lines) == text  # no space added between Japanese lines
    assert all(len(line) <= JA.subtitle_line_length for line in lines)


# --- end to end: translate and terminology QA in both directions ---------------------

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "src" / "parlance" / "prompts"
EN_JA = [
    GlossaryTerm(
        term_id="ja-001",
        source_lang="en",
        target_lang="ja",
        domain="insurance",
        source_term="insurer",
        target_term="保険者",
    ),
    GlossaryTerm(
        term_id="ja-002",
        source_lang="en",
        target_lang="ja",
        domain="insurance",
        source_term="insured",
        target_term="被保険者",
    ),
]


def _pipeline(reply: str) -> tuple[TranslationPipeline, FakeChatModel]:
    chat = FakeChatModel(reply=lambda _: reply)
    pipeline = TranslationPipeline(
        glossary=InMemoryGlossaryRepository(EN_JA + reverse_terms(EN_JA)),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=chat,
    )
    return pipeline, chat


def test_translate_english_to_japanese() -> None:
    pipeline, chat = _pipeline("被保険者に通知する。")
    result = pipeline.translate(
        TranslationRequest(
            text="The insurer notifies the insured. It pays.",
            source_lang="en",
            target_lang="ja",
            mode=Mode.FULL,
        )
    )
    system, user = chat.prompts[0]
    assert "to Japanese (ja-JP)" in user
    assert "- insurer → 保険者" in user
    assert "である" in system + user  # the default register's instruction
    assert result.lang_pair == "en-GB->ja-JP"
    assert result.text == "被保険者に通知する。被保険者に通知する。"  # no space between sentences
    assert result.terms.hit == ["ja-002"]
    assert result.terms.missed == ["ja-001"]  # 保険者 only occurs inside 被保険者


def test_translate_japanese_to_english() -> None:
    pipeline, chat = _pipeline("The insured shall notify the insurer.")
    result = pipeline.translate(
        TranslationRequest(
            text="被保険者は保険者に通知しなければならない。次の文。",
            source_lang="ja",
            target_lang="en",
            mode=Mode.GLOSSARY,
        )
    )
    _, user = chat.prompts[0]
    assert "from Japanese (ja-JP)" in user
    assert "[1] 被保険者は保険者に通知しなければならない。" in user
    assert "[2] 次の文。" in user
    assert sorted(result.terms.hit) == ["ja-001~rev", "ja-002~rev"]


def test_terminology_qa_english_to_japanese() -> None:
    glossary = InMemoryGlossaryRepository(EN_JA + reverse_terms(EN_JA))
    report = check_pair("The insurer pays.", "被保険者が支払う。", "en", "ja", glossary)
    assert report.report.missed == ["ja-001"]
    report = check_pair("The insurer pays.", "保険者が支払う。", "en", "ja", glossary)
    assert report.report.hit == ["ja-001"]
