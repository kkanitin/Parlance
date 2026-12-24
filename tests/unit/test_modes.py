from dataclasses import asdict

import pytest

from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, Mode, TranslationMemoryMatch, TranslationRequest
from parlance.pipeline.modes import (
    FEATURE_NAMES,
    FEATURES,
    LEAVE_ONE_OUT_MODES,
    ModeFeatures,
    UnknownModeError,
    feature_variant,
    leave_one_out,
    parse_features,
    resolve,
)
from parlance.pipeline.runner import TranslationPipeline
from parlance.prompt_template import PromptBuilder
from tests.fakes import FakeChatModel
from tests.unit.test_pipeline import PROMPTS_DIR, OneMatchMemory

# The text each optional prompt section contributes for the request built below.
SECTION_MARKERS = {
    "domain": "Domain: insurance",
    "glossary": "Required terminology",
    "register": "Register:",
    "context": "Dear customer,",
    "memory": "Approved translations of similar segments",
}


def test_every_mode_has_features() -> None:
    assert set(FEATURES) == set(Mode)


def test_section_markers_cover_every_feature() -> None:
    # `refine` and `naturalize` add no prompt section: they are passes after the draft
    # (PAR-166, PAR-220); `language_pack` changes only the naturalize prompt (PAR-219) and
    # `locale_formatting` only the output (PAR-236); the genre flags (PAR-235) need a genre
    # and are tested in `test_genre_conventions.py`. The
    # document-context features (PAR-173) render translate.v2 and are tested on their own
    # (`test_document_context_prompt.py`).
    document = {"stable_prefix", "summary", "defined_terms", "window"}
    passes = {"refine", "naturalize", "language_pack", "locale_formatting"}
    passes |= {"genre_conventions", "genre_rewrite"}
    assert set(SECTION_MARKERS) == set(FEATURE_NAMES) - passes - document


def test_naturalize_is_a_feature_but_not_in_full() -> None:
    assert "naturalize" in FEATURE_NAMES
    assert not FEATURES[Mode.FULL].naturalize
    assert "full-minus-naturalize" not in {m.value for m in Mode}
    assert feature_variant(["naturalize", "glossary"]).label == "llm[glossary+naturalize]"


def test_language_pack_is_a_feature_that_needs_naturalize() -> None:
    assert not FEATURES[Mode.FULL].language_pack
    assert "full-minus-language_pack" not in {m.value for m in Mode}
    variant = feature_variant(["glossary", "language_pack", "naturalize"])
    assert variant.label == "llm[glossary+naturalize+language_pack]"
    # Alone it would change nothing but the label.
    with pytest.raises(UnknownModeError, match="`language_pack` needs `naturalize`"):
        feature_variant(["glossary", "language_pack"])


def test_locale_formatting_is_a_feature_of_its_own_but_not_in_full() -> None:
    assert not FEATURES[Mode.FULL].locale_formatting
    assert "full-minus-locale_formatting" not in {m.value for m in Mode}
    variant = feature_variant(["locale_formatting", "glossary"])  # needs no other pass
    assert variant.label == "llm[glossary+locale_formatting]"


def _asks(**fields: object) -> TranslationRequest:
    values = {"text": "x", "source_lang": "en", "target_lang": "th", "genre": "legislation"}
    return TranslationRequest.model_validate(values | fields)


@pytest.mark.parametrize("mode", [m for m in Mode if FEATURES[m].engine == "llm"])
def test_a_genre_turns_formatting_on_in_a_named_llm_mode(mode: Mode) -> None:
    variant = resolve(_asks(mode=mode))
    assert variant.label == mode.value
    assert asdict(variant.features) == asdict(FEATURES[mode]) | {"locale_formatting": True}
    assert not variant.features.naturalize  # the rewrite stays opt-in (ADR 0016)


@pytest.mark.parametrize(
    "fields",
    [
        {"genre": None, "mode": "full"},
        {"genre_defaults": False, "mode": "full"},
        {"mode": "google"},
        {"features": ["glossary"]},  # an explicit set is used exactly
    ],
)
def test_nothing_else_turns_formatting_on(fields: dict[str, object]) -> None:
    assert not resolve(_asks(**fields)).features.locale_formatting


def test_a_genre_default_keeps_the_requests_model() -> None:
    variant = resolve(_asks(mode="full", model="fake/model"))
    assert variant.label == "full@fake/model"
    assert variant.features.locale_formatting


def test_the_genre_flags_are_separate_features_and_not_in_full() -> None:
    full = FEATURES[Mode.FULL]
    assert not full.genre_conventions
    assert not full.genre_rewrite
    assert not any("genre" in m.value for m in Mode)
    assert feature_variant(["genre_conventions"]).label == "llm[genre_conventions]"
    both = feature_variant(["genre_rewrite", "genre_conventions", "naturalize", "stable_prefix"])
    assert both.label == "llm[naturalize+genre_conventions+genre_rewrite+stable_prefix]"
    with pytest.raises(UnknownModeError, match="`genre_rewrite` needs `naturalize`"):
        feature_variant(["glossary", "genre_rewrite"])


def test_refine_is_a_feature_but_not_in_full() -> None:
    assert "refine" in FEATURE_NAMES
    assert not FEATURES[Mode.FULL].refine
    assert "full-minus-refine" not in {m.value for m in Mode}
    assert parse_features(["glossary", "refine"]).enabled == ["glossary", "refine"]
    assert feature_variant(["refine", "glossary"]).label == "llm[glossary+refine]"


def test_leave_one_out_modes_are_full_minus_exactly_one_feature() -> None:
    full = FEATURES[Mode.FULL]
    assert [m.value for m in LEAVE_ONE_OUT_MODES] == [f"full-minus-{name}" for name in full.enabled]
    for name in full.enabled:
        assert FEATURES[leave_one_out(name)] == ModeFeatures(**{**asdict(full), name: False})


def _full_request(mode: Mode) -> TranslationRequest:
    return TranslationRequest(
        text="The insured must pay the premium.",
        source_lang="en",
        target_lang="th",
        mode=mode,
        register="polite_spoken_female",
        context_before="Dear customer,",
    )


@pytest.mark.parametrize("mode", LEAVE_ONE_OUT_MODES, ids=str)
def test_leave_one_out_prompt_drops_only_its_section(
    glossary_terms: list[GlossaryTerm], mode: Mode
) -> None:
    removed = mode.value.removeprefix("full-minus-")
    chat = FakeChatModel()
    pipeline = TranslationPipeline(
        glossary=InMemoryGlossaryRepository(glossary_terms + reverse_terms(glossary_terms)),
        memory=OneMatchMemory(),  # type: ignore[arg-type]
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=chat,
    )
    result = pipeline.translate(_full_request(mode))
    _, user = chat.prompts[0]
    for name, marker in SECTION_MARKERS.items():
        assert (marker in user) is (name != removed), name
    # Term checking still runs, so the variant stays comparable with `full`.
    assert sorted(result.terms.hit + result.terms.missed) == ["ins-001", "ins-005"]
    one_match = [TranslationMemoryMatch(source_text="Hello.", target_text="สวัสดี", score=0.8)]
    assert result.memory == ([] if removed == "memory" else one_match)


def _pipeline(terms: list[GlossaryTerm], chat: FakeChatModel) -> TranslationPipeline:
    return TranslationPipeline(
        glossary=InMemoryGlossaryRepository(terms),
        memory=OneMatchMemory(),  # type: ignore[arg-type]
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=chat,
    )


def test_custom_label_is_stable_and_in_field_order() -> None:
    variant = feature_variant([" memory", "glossary", "", "memory"])
    assert variant.label == "llm[glossary+memory]"
    assert variant.mode is None
    assert variant.feature_names == ["glossary", "memory"]
    with pytest.raises(ValueError, match="no features given"):
        feature_variant([" ", ""])


def test_unknown_feature_names_are_rejected() -> None:
    with pytest.raises(ValueError, match=r"unknown feature\(s\) \['telepathy'\]"):
        parse_features(["glossary", "telepathy"])
    with pytest.raises(ValueError, match="unknown feature"):
        parse_features(["engine"])  # a field, but not a context feature


def test_request_features_override_mode(glossary_terms: list[GlossaryTerm]) -> None:
    request = _full_request(Mode.FULL).model_copy(update={"features": ["register", "domain"]})
    assert resolve(request).label == "llm[domain+register]"
    chat = FakeChatModel()
    result = _pipeline(glossary_terms, chat).translate(request)
    assert result.mode == "llm[domain+register]"
    assert result.features == ["domain", "register"]
    assert result.memory == []
    _, user = chat.prompts[0]
    present = {name for name, marker in SECTION_MARKERS.items() if marker in user}
    assert present == {"domain", "register"}
    assert result.terms.hit + result.terms.missed  # terms are still checked


def test_named_mode_result_reports_its_features(glossary_terms: list[GlossaryTerm]) -> None:
    result = _pipeline(glossary_terms, FakeChatModel()).translate(
        _full_request(Mode.FULL_MINUS_CONTEXT)
    )
    assert result.mode == "full-minus-context"
    assert result.features == ["domain", "glossary", "register", "memory"]


def test_pipeline_rejects_unknown_feature(glossary_terms: list[GlossaryTerm]) -> None:
    request = _full_request(Mode.FULL).model_copy(update={"features": ["nope"]})
    with pytest.raises(ValueError, match="unknown feature"):
        _pipeline(glossary_terms, FakeChatModel()).translate(request)
