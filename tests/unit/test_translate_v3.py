"""translate.v3 (PAR-208): translate.v2 plus the tuning round 3 rules, picked by a setting."""

from dataclasses import replace
from pathlib import Path

import pytest
from pydantic import ValidationError

from parlance.config import Settings
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, Mode, TranslationRequest
from parlance.pipeline.factory import build_pipeline
from parlance.pipeline.modes import FEATURES
from parlance.pipeline.prompt_builder import PromptBuilder, PromptTemplate
from parlance.pipeline.runner import TranslationPipeline
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from tests.fakes import FakeChatModel

PROMPTS = Path(__file__).resolve().parents[2] / "src" / "parlance" / "prompts"
FULL = FEATURES[Mode.FULL].enabled
TERM = GlossaryTerm(
    term_id="t1",
    source_lang="en",
    target_lang="th",
    domain="insurance",
    source_term="premium",
    target_term="เบี้ยประกันภัย",
)


def _pipeline(document_version: str) -> TranslationPipeline:
    return TranslationPipeline(
        glossary=InMemoryGlossaryRepository([TERM]),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS, document_version=document_version),
        chat_model=FakeChatModel(),
    )


def _request(*features: str) -> TranslationRequest:
    return TranslationRequest(
        text="The insured must pay the premium.",
        source_lang="en",
        target_lang="th",
        domain="insurance",
        features=[*FULL, *features],
        document_summary="Purpose: a policy.",
    )


def test_v3_has_the_same_sections_as_v2() -> None:
    v2, v3 = (
        PromptTemplate(PROMPTS / "translate.v2.md"),
        PromptTemplate(PROMPTS / "translate.v3.md"),
    )
    assert v3.sections.keys() == v2.sections.keys()


@pytest.mark.parametrize("features", [("stable_prefix",), ("summary", "window")])
def test_v3_adds_the_rules_and_keeps_everything_else(features: tuple[str, ...]) -> None:
    v2 = _pipeline("v2").prepare(_request(*features)).prompt
    v3 = _pipeline("v3").prepare(_request(*features)).prompt
    assert v2 is not None
    assert v3 is not None
    assert v3.template_id.startswith("translate.v3@")
    assert "never add a note or comment" in v3.system
    assert "End a segment's translation with a full stop only" in v3.system
    assert "a Thai legal drafter" in v3.system  # target and source names are filled in
    assert "not their capitalisation" in v3.user
    assert "never add a note" not in v2.system
    v3_glossary, v2_glossary = (
        "translation; never use a forbidden variant.\nAn entry fixes the words, not their "
        "capitalisation: capitalise a term that names a particular\nbody, office or document "
        "as the target language requires, even when the entry is in lower case:",
        "translation; never use a forbidden variant:",
    )
    assert v3.user.replace(v3_glossary, v2_glossary) == v2.user


def test_without_a_document_feature_v1_is_used_whatever_the_setting() -> None:
    prompt = _pipeline("v3").prepare(_request()).prompt
    assert prompt is not None
    assert prompt.template_id.startswith("translate.v1@")


def test_the_setting_picks_the_template_and_defaults_to_v2() -> None:
    assert Settings.model_validate({}).document_template_version == "v2"
    with pytest.raises(ValidationError):
        Settings.model_validate({"document_template_version": "v4"})
    settings = Settings.model_validate({"embedder": "hashing", "document_template_version": "v3"})
    pipeline = build_pipeline(settings, memory=EmptyTranslationMemoryRepository())
    with_prefix = replace(FEATURES[Mode.FULL], stable_prefix=True)
    assert pipeline.prompt_template_id_for(with_prefix).startswith("translate.v3@")
