from datetime import date

import pytest

from parlance.profiles import (
    LanguageProfile,
    UnknownLanguageError,
    available_languages,
    get_profile,
    resolve_register,
)


def test_registry_resolves_codes_and_locales() -> None:
    assert get_profile("th").code == "th"
    assert get_profile("th-TH").code == "th"
    assert get_profile("EN-gb").code == "en"
    assert available_languages() == ["en", "ja", "th", "vi"]


def test_unknown_language_raises() -> None:
    with pytest.raises(UnknownLanguageError, match="known: en, ja, th, vi"):
        get_profile("xx")


@pytest.mark.parametrize("code", ["th", "en", "ja", "vi"])
def test_profiles_satisfy_protocol(code: str) -> None:
    profile = get_profile(code)
    assert isinstance(profile, LanguageProfile)
    ids = [r.id for r in profile.register_options()]
    assert profile.default_register in ids


def test_thai_registers_carry_politeness_particles() -> None:
    th = get_profile("th")
    assert "ครับ" in resolve_register(th, "polite_spoken_male").prompt_instruction
    assert "ค่ะ" in resolve_register(th, "polite_spoken_female").prompt_instruction
    assert resolve_register(th, None).id == "formal_written"


def test_invalid_register_lists_choices() -> None:
    with pytest.raises(ValueError, match="formal_written"):
        resolve_register(get_profile("th"), "casual")


def test_thai_date_uses_buddhist_era() -> None:
    assert get_profile("th").format_date(date(2026, 11, 6), "th-TH") == "6 พฤศจิกายน 2569"


def test_english_date_by_locale() -> None:
    en = get_profile("en")
    assert en.format_date(date(2026, 11, 6), "en-GB") == "6 November 2026"
    assert en.format_date(date(2026, 11, 6), "en-US") == "November 6, 2026"


def test_thai_normalize_fixes_sara_am_and_zero_width() -> None:
    th = get_profile("th")
    decomposed = "\u0e04\u0e48\u0e32\u0e19\u0e4d\u0e32"  # NIKHAHIT + SARA AA instead of SARA AM
    assert th.normalize(decomposed) == th.normalize("\u0e04\u0e48\u0e32\u0e19\u0e33")
    assert th.normalize("ค่า\u200bสินไหม") == "ค่าสินไหม"


def test_english_normalize_casefolds_and_collapses_space() -> None:
    assert get_profile("en").normalize("  Sum   Insured\u200b ") == "sum insured"


@pytest.mark.parametrize("code", ["th", "en", "ja", "vi"])
def test_register_text_names_insurance_only_for_the_insurance_domain(code: str) -> None:
    # PAR-106: neutral by default; insurance keeps its policy-wording text.
    profile = get_profile(code)
    default = resolve_register(profile, None)
    assert "insurance" in default.instruction_for("insurance")
    for domain in (None, "general", "cooking"):
        text = default.instruction_for(domain)
        assert text == default.prompt_instruction
        assert "insurance" not in text
        assert "insurer" not in text
    for option in profile.register_options():
        for domain in (None, "general"):
            assert "insur" not in option.instruction_for(domain)
            assert "policy wording" not in option.description


def test_register_wording_per_domain_is_exact() -> None:
    thai = resolve_register(get_profile("th"), "formal_written")
    assert thai.instruction_for("insurance") == (
        "Use formal written Thai (ภาษาเขียนทางการ) as in Thai insurance policy wording. "
        "Do not add polite particles such as ครับ or ค่ะ."
    )
    assert thai.instruction_for(None) == (
        "Use formal written Thai (ภาษาเขียนทางการ). Do not add polite particles such as ครับ or ค่ะ."
    )
    honorific = resolve_register(get_profile("ja"), "honorific")
    assert "insurer" in honorific.instruction_for("insurance")
    assert "insurer" not in honorific.instruction_for(None)
