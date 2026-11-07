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
    leave_one_out,
)
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.pipeline.runner import TranslationPipeline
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
    assert set(SECTION_MARKERS) == set(FEATURE_NAMES)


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
