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
