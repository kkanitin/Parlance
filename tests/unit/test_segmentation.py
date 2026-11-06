from parlance.profiles import get_profile


def test_english_splits_on_sentence_punctuation() -> None:
    text = "Your claim has been received. We will reply within 14 days! Any questions?"
    assert get_profile("en").split_sentences(text) == [
        "Your claim has been received.",
        "We will reply within 14 days!",
        "Any questions?",
    ]


def test_english_does_not_split_on_abbreviations() -> None:
    text = "Some losses, e.g. flood damage, are excluded. See Sec. 4 for details."
    assert get_profile("en").split_sentences(text) == [
        "Some losses, e.g. flood damage, are excluded.",
        "See Sec. 4 for details.",
    ]


def test_english_keeps_closing_quote_with_sentence() -> None:
    text = 'The term "Insured" means the policyholder." Next sentence.'
    sentences = get_profile("en").split_sentences('He said "stop." Then left.')
    assert sentences == ['He said "stop."', "Then left."]
    assert len(get_profile("en").split_sentences(text)) == 2


def test_thai_splits_on_space_boundaries() -> None:
    text = "ผู้เอาประกันภัยต้องแจ้งเหตุภายใน 30 วัน บริษัทจะพิจารณาค่าสินไหมทดแทนตามเงื่อนไขกรมธรรม์"
    sentences = get_profile("th").split_sentences(text)
    assert sentences == [
        "ผู้เอาประกันภัยต้องแจ้งเหตุภายใน 30 วัน",
        "บริษัทจะพิจารณาค่าสินไหมทดแทนตามเงื่อนไขกรมธรรม์",
    ]


def test_thai_tokenizer_handles_unspaced_text() -> None:
    tokens = get_profile("th").tokenize("บริษัทจะพิจารณาค่าสินไหมทดแทน")
    assert "".join(tokens) == "บริษัทจะพิจารณาค่าสินไหมทดแทน"
    assert len(tokens) > 1
    assert all(t.strip() for t in tokens)


def test_empty_text_yields_no_sentences() -> None:
    assert get_profile("th").split_sentences("   ") == []
    assert get_profile("en").split_sentences("") == []


def test_thai_keeps_numeric_fragment_with_its_sentence() -> None:
    # crfcut splits the Buddhist-era year off on its own; the profile re-attaches it.
    text = "เบี้ยประกันภัยของคุณครบกำหนดชำระในวันที่ 15 มกราคม 2570"
    assert get_profile("th").split_sentences(text) == [text]


def test_thai_leading_non_thai_fragment_is_kept() -> None:
    sentences = get_profile("th").split_sentences("4.2 ข้อยกเว้นทั่วไป")
    assert "".join(sentences).replace(" ", "") == "4.2ข้อยกเว้นทั่วไป"
