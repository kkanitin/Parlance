"""Fact check: numbers, amounts, percentages, IDs and dates per language (PAR-158)."""

from decimal import Decimal

import pytest

from parlance.fact_check import check_facts
from parlance.models import FactReport
from parlance.profiles import get_profile
from parlance.profiles.facts import NumeralWords, parse_numeral, prepare
from parlance.scoring.gates import facts_gate, gate_input


def check(source: str, target: str, pair: str = "en-th") -> FactReport:
    source_lang, target_lang = pair.split("-")
    return check_facts(source, target, get_profile(source_lang), get_profile(target_lang))


def issues(report: FactReport) -> list[tuple[str, str]]:
    return [(issue.kind, issue.fact.text) for issue in report.issues]


def keys(lang: str, text: str) -> list[list[tuple[str, str]]]:
    return [sorted(fact.keys) for fact in get_profile(lang).find_facts(text) if fact.hard]


# --- seeded mismatches (the epic's three, plus currency and IDs) -----------------------


def test_wrong_digit_is_missing_and_extra() -> None:
    report = check("The premium is 12,500 baht.", "เบี้ยประกันภัย 12,600 บาท")
    assert issues(report) == [("missing", "12,500 baht"), ("extra", "12,600 บาท")]
    assert not report.ok


def test_buddhist_era_year_left_unconverted_is_a_calendar_issue() -> None:
    report = check("Cover starts on 1 January 2024.", "ความคุ้มครองเริ่มวันที่ 1 มกราคม 2024")
    assert issues(report) == [("calendar", "1 มกราคม 2024")]
    assert "Buddhist Era (2567)" in report.issues[0].message


def test_converted_buddhist_era_year_matches() -> None:
    assert check("Cover starts on 1 January 2024.", "เริ่มวันที่ 1 มกราคม 2567").ok
    assert check("Cover starts on 1 January 2024.", "เริ่มวันที่ ๑ ม.ค. ๖๗").ok


def test_buddhist_era_year_kept_in_an_english_date_is_accepted() -> None:
    # English translations of Thai law keep BE years ("14 April 2510 (1967)" in the
    # public test set), so an English date year in 2400-2700 also reads as BE.
    assert check("เริ่มวันที่ 1 มกราคม 2567", "Cover starts on 1 January 2567.", "th-en").ok
    report = check("เริ่มวันที่ 1 มกราคม 2567", "Cover starts on 1 January 2568.", "th-en")
    assert issues(report) == [("missing", "1 มกราคม 2567"), ("extra", "1 January 2568")]


def test_dropped_amount_is_missing() -> None:
    report = check(
        "ปรับไม่เกินห้าแสนบาท และปรับอีกวันละหนึ่งหมื่นบาท",
        "a fine not exceeding Baht 500,000",
        "th-en",
    )
    assert issues(report) == [("missing", "หนึ่งหมื่น")]


def test_changed_currency_is_reported() -> None:
    report = check("a deductible of 500 baht", "ค่าเสียหายส่วนแรก 500 ดอลลาร์")
    assert issues(report) == [("currency", "500 baht")]
    assert report.issues[0].message == "500 baht is in THB but in USD in the translation"


def test_changed_policy_number_is_caught() -> None:
    report = check("Policy POL-2024-000123 is renewed.", "กรมธรรม์ POL-2024-000132 ได้รับการต่ออายุ")
    assert issues(report) == [
        ("missing", "POL-2024-000123"),
        ("extra", "POL-2024-000132"),
    ]
    assert check("Policy POL-2024-000123 is renewed.", "กรมธรรม์ POL-2024-000123").ok


def test_dropped_day_is_not_excused_by_the_year() -> None:
    report = check("On 15 August 1940 the war spread.", "ในปี 1940 สงครามขยายตัว")
    assert issues(report) == [("missing", "15 August 1940")]


# --- correct translations stay quiet ----------------------------------------------------


def test_public_test_set_item_one_is_not_flagged() -> None:
    english = 'Section 1 This Act is called the "Life Insurance Act, B.E. 2535 (1992)."'
    thai = "มาตรา ๑ พระราชบัญญัตินี้เรียกว่า “พระราชบัญญัติประกันชีวิต พ.ศ. ๒๕๓๕”"
    assert check(english, thai).ok
    assert check(thai, english, "th-en").ok


def test_thai_spelled_amounts_and_percentages_match_digits() -> None:
    english = (
        "a fine from Baht 200,000 up to Baht 500,000, at least 75 percent, "
        "a surcharge of 1.5 percent and 0.5 percent"
    )
    thai = "ปรับตั้งแต่สองแสนบาทถึงห้าแสนบาท ไม่ต่ำกว่าร้อยละเจ็ดสิบห้า เงินเพิ่มร้อยละหนึ่งจุดห้า และร้อยละศูนย์จุดห้า"
    assert check(english, thai).ok
    assert check(thai, english, "th-en").ok


def test_english_date_with_a_buddhist_era_year_matches_thai() -> None:
    english = "before the date of 14 April 2510 (1967)"
    thai = "ก่อนวันที่ ๑๔ เมษายน ๒๕๑๐"
    assert check(english, thai).ok
    assert check(thai, english, "th-en").ok


@pytest.mark.parametrize(
    "date",
    [
        "14 April 2510 B.E.",
        "14 April B.E. 2510",
        "April 14, 2510 BE",
        "14 April 2510 (1967)",
        "14 April 2510 B.E. (1967)",
        "14 April B.E. 2510 (1967)",
    ],
)
def test_an_era_marker_or_common_era_year_gives_an_english_date_one_reading(date: str) -> None:
    # PAR-224: the era may follow the year, and "(1967)" says which reading of 2510 is meant.
    assert keys("en", f"before {date}.") == [[("d", "1967-04-14"), ("y", "1967")]]


def test_an_english_buddhist_era_year_alone_has_both_readings() -> None:
    assert keys("en", "before April 14, 2510.") == [
        [("d", "1967-04-14"), ("d", "2510-04-14"), ("y", "1967"), ("y", "2510")]
    ]


def test_a_bracketed_year_that_is_neither_reading_stays_a_number() -> None:
    found = [fact.text for fact in get_profile("en").find_facts("before 14 April 2510 (1968).")]
    assert found == ["14 April 2510", "1968"]
    report = check("ก่อนวันที่ ๑๔ เมษายน ๒๕๑๐", "before 14 April 2510 (1968).", "th-en")
    assert ("extra", "1968") in issues(report)


def test_a_lowercase_be_after_the_year_is_not_an_era() -> None:
    assert keys("en", "on 1 January 2024 be sure") == [[("d", "2024-01-01"), ("y", "2024")]]
    assert keys("en", "on 1 January 2024 Be sure") == [[("d", "2024-01-01"), ("y", "2024")]]


def test_an_all_caps_be_followed_by_a_word_is_not_an_era() -> None:
    # "BE SURE" in all-caps text is the verb: the date keeps its year (2024, not 1481).
    text = "PAYMENT IS DUE ON 1 MAY 2024 BE SURE TO PAY ON TIME."
    assert keys("en", text) == [[("d", "2024-05-01"), ("y", "2024")]]


@pytest.mark.parametrize(
    "translation", ["PAYMENT IS DUE ON 1 MAY 2024 BE SURE TO PAY ON TIME.", "Pay by 1 May 2024."]
)
def test_an_all_caps_be_sure_passes_the_facts_gate(translation: str) -> None:
    source = "ชำระภายในวันที่ ๑ พฤษภาคม ๒๕๖๗"
    data = gate_input(source, translation, get_profile("th"), get_profile("en"))
    assert facts_gate(data) == []


@pytest.mark.parametrize(
    "text",
    [
        "from 1 January 2567 BE.",
        "from 1 January 2567 BE, and",
        "from 1 January 2567 BE (2024)",
        "from 1 January 2567 BE",
        "from 1 January 2567 B.E. The contract",
    ],
)
def test_an_era_after_the_year_before_punctuation_or_the_end_is_an_era(text: str) -> None:
    # An undotted era must end the date (punctuation, a bracketed year or the end of the
    # text); a dotted one is an era whatever follows.
    assert keys("en", text) == [[("d", "2024-01-01"), ("y", "2024")]]


def test_spelled_out_word_never_accuses() -> None:
    # "one" may be a word; with no 1 on the other side it is not reported.
    assert check("one of the parties may cancel", "คู่สัญญาฝ่ายใดฝ่ายหนึ่งอาจบอกเลิก").ok
    # ...but it excuses a digit on the other side.
    assert check("within two years", "ภายใน 2 ปี").ok


def test_same_value_twice_is_compared_once() -> None:
    assert check("Section 5 and again section 5", "มาตรา ๕").ok


def test_times_across_clocks_and_scripts() -> None:
    assert check("by 11:35 pm", "ในเวลา 23:35 น.").ok
    assert check("Between 10:00-11:00 pm MDT", "ระหว่าง 22.00-23.00 น.").ok
    assert check("at approximately 1200 GMT", "เวลาประมาณ 12.00 น.").ok
    assert not check("by 11:35 pm", "ในเวลา 11:35 น.").ok
    assert check("by 11:35 pm", "Tới 11:35 tối", "en-vi").ok
    assert check("Between 10:00-11:00 pm MDT", "trong khoảng 10:00 – 11:00 đêm", "en-vi").ok
    assert not check("by 11:35 pm", "Tới 11:35 sáng", "en-vi").ok


def test_ordinal_words_excuse_numbers() -> None:
    assert check("finished eleventh", "จบที่อันดับ 11").ok


# --- Japanese -------------------------------------------------------------------------


def test_japanese_kanji_numerals_match_english_digits() -> None:
    japanese = "第十二条　保険料は百万円とし、第五条第一項の規定による。"
    english = "Article 12  The premium is 1,000,000 yen under Article 5, paragraph (1)."
    assert check(japanese, english, "ja-en").ok
    assert check(english, japanese, "en-ja").ok


def test_japanese_item_number_and_roman_item() -> None:
    assert check("一　保険契約　保険契約、共済契約", "(i) insurance policy: a contract", "ja-en").ok
    report = check("二　保険者", "(iii) insurer", "ja-en")
    assert issues(report) == [("missing", "二"), ("extra", "(iii)")]


def test_japanese_word_with_a_numeral_is_not_a_number() -> None:
    assert keys("ja", "第三者のためにする契約、一定の事由、同一の") == []


def test_japanese_unnumbered_first_paragraph() -> None:
    assert check(
        "第四十四条　保険金受取人の変更は", "Article 44  (1) A beneficiary may", "ja-en"
    ).ok


def test_japanese_era_dates_and_years() -> None:
    assert check("令和六年四月一日から施行する", "takes effect on 1 April 2024", "ja-en").ok
    assert check(
        "商法（明治三十二年法律第四十八号）", "Commercial Code (Act No. 48 of 1899)", "ja-en"
    ).ok
    assert not check("令和五年四月一日から", "from 1 April 2024", "ja-en").ok


def test_japanese_full_width_digits_are_folded() -> None:
    assert check("２　前項の規定", "(2) The provisions of the preceding paragraph", "ja-en").ok


# --- Vietnamese -----------------------------------------------------------------------


def test_vietnamese_digit_grouping_matches_english() -> None:
    assert check("a population of just under 40,000", "dân số gần 40.000 người", "en-vi").ok
    assert check("the 2.4Ghz frequency", "tần số 2.4 Ghz", "en-vi").ok
    assert check("1.5 million dong", "1,5 triệu đồng", "en-vi").ok


def test_vietnamese_dates_and_month_words() -> None:
    assert check("on 5 February 2026", "ngày 05 tháng 02 năm 2026", "en-vi").ok
    assert check("in September 2017", "vào tháng Chín năm 2017", "en-vi").ok
    # A month alone is soft: English often names it.
    assert check("as of late March", "tính đến cuối tháng 3", "en-vi").ok


def test_vietnamese_currency_sign_is_not_the_start_of_a_word() -> None:
    # "đ" (dong) must not turn "không đúng" (not true) into an amount.
    assert keys("vi", "điều đó không đúng, chỉ sau một đêm") == []


def test_vietnamese_number_then_the_word_for_years() -> None:
    # "hai mươi lăm năm" is 25 years, not 30.
    facts = get_profile("vi").find_facts("hai mươi lăm năm")
    assert [sorted(fact.keys) for fact in facts] == [[("n", "25")], [("n", "5")]]


# --- building blocks -------------------------------------------------------------------


def test_prepare_folds_digits_and_keeps_length() -> None:
    text = "๑๒๓ ２０２４ 　ทำ"
    assert prepare(text) == "123 2024  ทำ"
    assert len(prepare(text)) == len(text)


THAI_WORDS = NumeralWords(
    digits={"หนึ่ง": 1, "เอ็ด": 1, "สอง": 2, "ยี่": 2, "ห้า": 5, "เจ็ด": 7, "ศูนย์": 0},
    units={"สิบ": 10, "ร้อย": 100, "หมื่น": 10**4, "แสน": 10**5},
    big_units={"ล้าน": 10**6},
    point=frozenset({"จุด"}),
)


@pytest.mark.parametrize(
    ("tokens", "value"),
    [
        (["สอง", "แสน", "ห้า", "หมื่น"], Decimal(250000)),
        (["สิบ", "เอ็ด"], Decimal(11)),
        (["ยี่", "สิบ", "ห้า"], Decimal(25)),
        (["เจ็ด", "สิบ", "ห้า"], Decimal(75)),
        (["หนึ่ง", "จุด", "ห้า"], Decimal("1.5")),
        (["ศูนย์", "จุด", "ห้า"], Decimal("0.5")),
        (["หนึ่ง", "ร้อย", "ล้าน"], Decimal(10**8)),
        (["จุด"], None),
        (["หนึ่ง", "จุด"], None),
    ],
)
def test_parse_thai_numerals(tokens: list[str], value: Decimal | None) -> None:
    assert parse_numeral(tokens, THAI_WORDS) == value


@pytest.mark.parametrize(
    ("text", "value"),
    [("千九百九十二", "1992"), ("二〇二四", "2024"), ("百万", "1000000"), ("三十", "30")],
)
def test_parse_kanji_numerals(text: str, value: str) -> None:
    assert keys("ja", f"{text}円") == [[("n", value)]]


def test_report_serializes_ok() -> None:
    dumped = check("500 baht", "500 บาท").model_dump()
    assert dumped["ok"] is True
    assert dumped["source_facts"] == [
        {"kind": "amount", "text": "500 baht", "currency": "THB", "values": ["n:500"]}
    ]
