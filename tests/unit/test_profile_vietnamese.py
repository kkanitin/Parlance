"""Vietnamese profile (PAR-111): sentences, term matching, tone marks, dates, translate."""

import unicodedata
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
from parlance.profiles.vi import old_tone_placement
from parlance.subtitles.formats import wrap_lines
from parlance.terminology_qa.check import check_pair
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from tests.fakes import FakeChatModel

VI = get_profile("vi")
PROMPTS_DIR = Path(__file__).resolve().parents[2] / "src" / "parlance" / "prompts"


def _term(term_id: str, source_term: str, target_term: str = "x") -> GlossaryTerm:
    return GlossaryTerm(
        term_id=term_id,
        source_lang="vi",
        target_lang="en",
        domain="insurance",
        source_term=source_term,
        target_term=target_term,
    )


def _found(terms: list[GlossaryTerm], text: str) -> list[str]:
    return [t.term_id for t in GlossaryMatcher(terms, VI).find_terms(text)]


# --- registry and registers -------------------------------------------------------


def test_registry_resolves_vietnamese() -> None:
    assert get_profile("vi").code == "vi"
    assert get_profile("vi-VN").name == "Vietnamese"


def test_registers() -> None:
    assert resolve_register(VI, None).id == "formal_written"
    assert "Quý khách" in resolve_register(VI, "polite").prompt_instruction


# --- sentences -------------------------------------------------------------------


def test_sentences_split_at_full_stops_before_a_capital() -> None:
    text = "Luật này quy định về bảo hiểm. Đối tượng áp dụng là doanh nghiệp! Có đúng không?"
    assert VI.split_sentences(text) == [
        "Luật này quy định về bảo hiểm.",
        "Đối tượng áp dụng là doanh nghiệp!",
        "Có đúng không?",
    ]


def test_numbers_abbreviations_and_lowercase_do_not_split() -> None:
    text = "Phí là 1.000.000 đồng, v.v. và các khoản khác. Tp. Hồ Chí Minh là trụ sở."
    assert VI.split_sentences(text) == [
        "Phí là 1.000.000 đồng, v.v. và các khoản khác.",
        "Tp. Hồ Chí Minh là trụ sở.",
    ]


def test_article_headings_and_enumerators_stay_with_their_text() -> None:
    text = "Điều 1. Phạm vi điều chỉnh. 1. Luật này quy định về kinh doanh bảo hiểm."
    assert VI.split_sentences(text) == [
        "Điều 1. Phạm vi điều chỉnh.",
        "1. Luật này quy định về kinh doanh bảo hiểm.",
    ]


def test_closing_quote_stays_with_its_sentence() -> None:
    text = "Ông nói: “Đã nhận hồ sơ.” Sau đó gửi thư."
    assert VI.split_sentences(text) == ["Ông nói: “Đã nhận hồ sơ.”", "Sau đó gửi thư."]


# --- normalization and term matching ---------------------------------------------


def test_composed_and_decomposed_diacritics_match() -> None:
    composed = "bảo hiểm"
    decomposed = unicodedata.normalize("NFD", composed)
    assert decomposed != composed
    assert VI.normalize(decomposed) == VI.normalize(composed) == "bảo hiểm"
    assert _found([_term("ins", decomposed)], "Hợp đồng " + composed) == ["ins"]


@pytest.mark.parametrize(
    ("new", "old"),
    [("hoà", "hòa"), ("khoẻ", "khỏe"), ("thuỷ", "thủy"), ("toà", "tòa"), ("uỷ", "ủy")],
)
def test_tone_mark_placement_is_unified(new: str, old: str) -> None:
    assert VI.normalize(new) == VI.normalize(old) == old


def test_tone_placement_is_kept_where_only_one_is_correct() -> None:
    # A final consonant fixes the tone on the second vowel; after q, u is part of qu.
    for word in ("hoàn", "toán", "quý", "quỳnh", "thuyền"):
        assert old_tone_placement(word) == word


def test_normalizing_never_changes_the_length() -> None:
    text = "Bảo hiểm sức khoẻ, thuỷ sản và toà án. HOÀ"
    assert len(VI.normalize(text)) == len(" ".join(text.split()))


def test_term_with_either_tone_placement_matches_the_other() -> None:
    terms = [_term("health", "bảo hiểm sức khỏe")]
    assert _found(terms, "Hợp đồng bảo hiểm sức khoẻ có hiệu lực.") == ["health"]


def test_multi_syllable_term_matches_whole_syllables_only() -> None:
    terms = [_term("premium", "phí bảo hiểm")]
    assert _found(terms, "Bên mua đóng phí bảo hiểm hằng năm.") == ["premium"]
    # The profile's pattern needs whole syllables (the matcher's fuzzy pass may still
    # report a near match as loose, as for English "license" inside "licensed").
    pattern = VI.term_pattern(VI.normalize("phí bảo hiểm"))
    assert pattern.search(VI.normalize("đóng phí bảo hiểmx")) is None
    assert pattern.search(VI.normalize("miễn phí bảo hiểm")) is not None


def test_case_does_not_matter() -> None:
    terms = [_term("insurer", "doanh nghiệp bảo hiểm")]
    assert _found(terms, "DOANH NGHIỆP BẢO HIỂM phải bồi thường.") == ["insurer"]


def test_line_break_between_syllables_still_matches() -> None:
    terms = [_term("contract", "hợp đồng bảo hiểm")]
    assert _found(terms, "Theo hợp đồng\nbảo hiểm này.") == ["contract"]


def test_longer_term_wins_over_the_term_it_contains() -> None:
    coinsurance = _term("coinsurance", "đồng bảo hiểm")
    contract = _term("contract", "hợp đồng bảo hiểm")
    assert _found([coinsurance, contract], "Theo hợp đồng bảo hiểm này.") == ["contract"]
    assert _found([coinsurance], "Theo hợp đồng bảo hiểm này.") == ["coinsurance"]


def test_post_check_on_vietnamese_output() -> None:
    coinsurance = GlossaryTerm(
        term_id="coinsurance",
        source_lang="en",
        target_lang="vi",
        domain="insurance",
        source_term="co-insurance",
        target_term="đồng bảo hiểm",
    )
    contract = coinsurance.model_copy(
        update={
            "term_id": "contract",
            "source_term": "insurance contract",
            "target_term": "hợp đồng bảo hiểm",
        }
    )
    glossary = [coinsurance, contract]
    output = "Theo hợp đồng bảo hiểm này."
    assert check_terms([coinsurance], output, VI, glossary=glossary).missed == ["coinsurance"]
    output = "Đây là đồng bảo hiểm."
    assert check_terms([coinsurance], output, VI, glossary=glossary).hit == ["coinsurance"]


# --- dates, tokens, subtitles -------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (date(2026, 11, 10), "ngày 10 tháng 11 năm 2026"),
        (date(2026, 3, 5), "ngày 05 tháng 3 năm 2026"),  # zero before days 1-9
        (date(2026, 2, 14), "ngày 14 tháng 02 năm 2026"),  # and before months 1 and 2
        (date(2022, 6, 16), "ngày 16 tháng 6 năm 2022"),  # Law 08/2022/QH15
    ],
)
def test_date_in_vietnamese_form(value: date, expected: str) -> None:
    assert VI.format_date(value, "vi-VN") == expected


def test_date_for_another_locale_is_iso() -> None:
    assert VI.format_date(date(2026, 11, 10), "en-GB") == "2026-11-10"


def test_tokens_are_syllables() -> None:
    assert VI.tokenize("Phí bảo hiểm: 1.000 đồng.") == [
        "Phí",
        "bảo",
        "hiểm",
        ":",
        "1",
        ".",
        "000",
        "đồng",
        ".",
    ]


def test_subtitle_lines_break_at_spaces() -> None:
    text = "Doanh nghiệp bảo hiểm phải bồi thường cho người được bảo hiểm trong ba mươi ngày."
    lines = wrap_lines(text, VI)
    assert " ".join(lines) == text
    assert all(len(line) <= VI.subtitle_line_length for line in lines)


# --- end to end: translate and terminology QA in both directions ---------------------

EN_VI = [
    GlossaryTerm(
        term_id="vi-001",
        source_lang="en",
        target_lang="vi",
        domain="insurance",
        source_term="insurance contract",
        target_term="hợp đồng bảo hiểm",
    ),
    GlossaryTerm(
        term_id="vi-002",
        source_lang="en",
        target_lang="vi",
        domain="insurance",
        source_term="co-insurance",
        target_term="đồng bảo hiểm",
    ),
]


def _pipeline(reply: str) -> tuple[TranslationPipeline, FakeChatModel]:
    chat = FakeChatModel(reply=lambda _: reply)
    pipeline = TranslationPipeline(
        glossary=InMemoryGlossaryRepository(EN_VI + reverse_terms(EN_VI)),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=chat,
    )
    return pipeline, chat


def test_translate_english_to_vietnamese() -> None:
    pipeline, chat = _pipeline("Hợp đồng bảo hiểm có hiệu lực.")
    result = pipeline.translate(
        TranslationRequest(
            text="The insurance contract takes effect. Co-insurance applies.",
            source_lang="en",
            target_lang="vi",
            mode=Mode.FULL,
        )
    )
    system, user = chat.prompts[0]
    assert "to Vietnamese (vi-VN)" in user
    assert "- insurance contract → hợp đồng bảo hiểm" in user
    assert "văn phong pháp lý" in system + user
    assert result.lang_pair == "en-GB->vi-VN"
    assert result.text == "Hợp đồng bảo hiểm có hiệu lực. Hợp đồng bảo hiểm có hiệu lực."
    assert result.terms.hit == ["vi-001"]
    assert result.terms.missed == ["vi-002"]  # only inside "hợp đồng bảo hiểm"


def test_translate_vietnamese_to_english() -> None:
    pipeline, chat = _pipeline("The insurance contract takes effect.")
    result = pipeline.translate(
        TranslationRequest(
            text="Hợp đồng bảo hiểm có hiệu lực. Điều khoản đồng bảo hiểm áp dụng.",
            source_lang="vi",
            target_lang="en",
            mode=Mode.GLOSSARY,
        )
    )
    _, user = chat.prompts[0]
    assert "from Vietnamese (vi-VN)" in user
    assert "[1] Hợp đồng bảo hiểm có hiệu lực." in user
    assert "[2] Điều khoản đồng bảo hiểm áp dụng." in user
    assert result.terms.hit == ["vi-001~rev"]
    assert result.terms.missed == ["vi-002~rev"]


def test_terminology_qa_english_to_vietnamese() -> None:
    glossary = InMemoryGlossaryRepository(EN_VI + reverse_terms(EN_VI))
    report = check_pair("Co-insurance applies.", "Hợp đồng bảo hiểm áp dụng.", "en", "vi", glossary)
    assert report.report.missed == ["vi-002"]
    report = check_pair("Co-insurance applies.", "Đồng bảo hiểm áp dụng.", "en", "vi", glossary)
    assert report.report.hit == ["vi-002"]
