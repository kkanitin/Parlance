"""translate.v2 and the document-context features in the pipeline (PAR-173)."""

import os
from pathlib import Path

import pytest

from parlance.glossary.importer import read_glossary_csv, reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import DefinedTerm, Mode, TranslationRequest
from parlance.pipeline.modes import (
    FEATURE_NAMES,
    FEATURES,
    document_context_notes,
    feature_variant,
    parse_features,
)
from parlance.pipeline.prompt_builder import (
    MAX_WINDOW_CHARS,
    DocumentWindow,
    PromptBuilder,
    format_window,
)
from parlance.pipeline.runner import TranslationPipeline
from parlance.translation_memory.embedder import HashingEmbedder
from parlance.translation_memory.importer import read_memory_file, reverse_entries
from parlance.translation_memory.repository import InMemoryTranslationMemoryRepository
from tests.fakes import FakeChatModel

# Wall-clock time differs between two calls of the same request.
TIMING = {"latency_ms", "timings"}

ROOT = Path(__file__).resolve().parents[2]
PROMPTS = ROOT / "src" / "parlance" / "prompts"
SNAPSHOT = ROOT / "tests" / "fixtures" / "prompts" / "insurance-en-th-full-document-v2.txt"
UPDATE = os.environ.get("PARLANCE_UPDATE_PROMPT_SNAPSHOTS") == "1"
FULL = FEATURES[Mode.FULL].enabled
DOCUMENT_FEATURES = ("stable_prefix", "summary", "defined_terms", "window")

SUMMARY = (
    "Purpose: a motor policy schedule.\nParties: the insurer and the insured.\nRegister: formal."
)
DEFINED = [
    DefinedTerm(source_term="insured", target_term="ผู้เอาประกันภัย", origin="glossary"),
    DefinedTerm(source_term="Schedule", target_term="ตารางกรมธรรม์", origin="proposed"),
]


def _pipeline(chat: FakeChatModel | None = None) -> TranslationPipeline:
    terms = read_glossary_csv(ROOT / "data" / "glossary.csv")
    entries = read_memory_file(ROOT / "data" / "translation_memory.csv")
    return TranslationPipeline(
        glossary=InMemoryGlossaryRepository(terms + reverse_terms(terms)),
        memory=InMemoryTranslationMemoryRepository(
            HashingEmbedder(), entries + reverse_entries(entries)
        ),
        prompt_builder=PromptBuilder(PROMPTS),
        chat_model=chat or FakeChatModel(),
    )


def _request(*features: str, **fields: object) -> TranslationRequest:
    return TranslationRequest(
        text="The insured must pay the premium shown in the Schedule. The deductible applies.",
        source_lang="en",
        target_lang="th",
        domain="insurance",
        context_before="Policy schedule, section 2.",
        features=[*FULL, *features],
        document_summary=SUMMARY,
        defined_terms=DEFINED,
        preceding_source=["Section 1. Cover.", "Section 2. Premium."],
        preceding_target=["มาตรา ๑ ความคุ้มครอง", "มาตรา ๒ เบี้ยประกันภัย"],
        following_source=["Section 3. Claims."],
        **fields,
    )


def test_document_features_are_not_in_full_and_have_no_leave_one_out() -> None:
    for name in DOCUMENT_FEATURES:
        assert name in FEATURE_NAMES
        assert not getattr(FEATURES[Mode.FULL], name)
        assert f"full-minus-{name}" not in {m.value for m in Mode}
    assert parse_features(["glossary", "window"]).document_template
    assert not FEATURES[Mode.FULL].document_template
    label = feature_variant([*FULL, "summary"]).label
    assert label == "llm[domain+glossary+register+context+memory+summary]"


@pytest.mark.parametrize("mode", [Mode.PLAIN, Mode.GLOSSARY, Mode.FULL], ids=str)
def test_with_the_flags_off_the_prompt_and_result_are_as_before(mode: Mode) -> None:
    # The document fields are given but no feature uses them: translate.v1, byte for byte.
    plain = TranslationRequest(
        text="The insured must pay the premium.",
        source_lang="en",
        target_lang="th",
        context_before="Policy schedule, section 2.",
        mode=mode,
    )
    loaded = plain.model_copy(
        update={
            "document_summary": SUMMARY,
            "defined_terms": DEFINED,
            "preceding_source": ["Section 1."],
            "preceding_target": ["มาตรา ๑"],
            "following_source": ["Section 3."],
        }
    )
    pipeline = _pipeline()
    before, after = pipeline.prepare(plain).prompt, pipeline.prepare(loaded).prompt
    assert before == after
    assert after is not None
    assert after.template_id.startswith("translate.v1@")
    first, second = pipeline.translate(plain), pipeline.translate(loaded)
    assert second.model_dump(exclude=TIMING) == first.model_dump(exclude=TIMING)
    assert second.defined_terms is None


def test_stable_prefix_alone_only_moves_the_document_part_first() -> None:
    v1 = _pipeline().prepare(_request()).prompt
    v2 = _pipeline().prepare(_request("stable_prefix")).prompt
    assert v1 is not None
    assert v2 is not None
    assert v2.template_id.startswith("translate.v2@")
    assert "Domain: insurance" in v2.system
    assert "Register:" in v2.system
    assert "Domain: insurance" not in v2.user
    for marker in ("Required terminology", "Approved translations", "Policy schedule"):
        assert marker in v2.user
    for marker in ("About the document", "Terms this document defines", "Neighbouring text"):
        assert marker not in v2.system + v2.user
    # The same sections and segments, only in other places.
    words_v1 = f"{v1.system} {v1.user}".split()
    words_v2 = f"{v2.system} {v2.user}".split()
    assert sorted(words_v1) == sorted(words_v2)


def test_summary_goes_in_the_stable_part() -> None:
    prompt = _pipeline().prepare(_request("summary")).prompt
    assert prompt is not None
    assert "About the document these segments come from" in prompt.system
    assert "Parties: the insurer and the insured." in prompt.system
    assert "Terms this document defines" not in prompt.system


def test_defined_terms_go_in_the_stable_part_and_are_checked_apart_from_terms() -> None:
    chat = FakeChatModel(reply=lambda text: "ผู้เอาประกันภัย ต้องชำระ")
    result = _pipeline(chat).translate(_request("defined_terms"))
    system, _ = chat.prompts[0]
    assert "- insured → ผู้เอาประกันภัย\n- Schedule → ตารางกรมธรรม์" in system
    assert result.defined_terms is not None
    assert result.defined_terms.hit == ["insured"]
    assert result.defined_terms.missed == ["Schedule"]
    # Glossary term checking is unchanged by the feature.
    without = _pipeline(FakeChatModel(reply=lambda text: "ผู้เอาประกันภัย ต้องชำระ")).translate(
        _request()
    )
    assert result.terms == without.terms
    assert [s.needs_review for s in result.segment_signals] == [
        s.needs_review for s in without.segment_signals
    ]


def test_a_defined_term_not_in_the_source_is_not_checked() -> None:
    request = _request("defined_terms").model_copy(
        update={"text": "The deductible applies.", "defined_terms": DEFINED}
    )
    result = _pipeline().translate(request)
    assert result.defined_terms is not None
    assert result.defined_terms.hit == []
    assert result.defined_terms.missed == []


def test_window_replaces_the_single_context_section() -> None:
    prompt = _pipeline().prepare(_request("window")).prompt
    assert prompt is not None
    assert "Neighbouring text from the same document" in prompt.user
    assert "Before:\n<<<\nSection 1. Cover.\nSection 2. Premium.\n>>>" in prompt.user
    assert "Your translation of the text before:\n<<<\nมาตรา ๑ ความคุ้มครอง" in prompt.user
    assert "After:\n<<<\nSection 3. Claims.\n>>>" in prompt.user
    assert "Preceding text from the same document" not in prompt.user
    assert "Neighbouring text" not in prompt.system


def test_window_without_neighbours_keeps_the_context_section() -> None:
    request = _request("window").model_copy(
        update={"preceding_source": None, "preceding_target": None, "following_source": None}
    )
    prompt = _pipeline().prepare(request).prompt
    assert prompt is not None
    assert "Preceding text from the same document" in prompt.user


def test_window_sides_are_capped_keeping_the_nearest_text() -> None:
    far, near = "far " * MAX_WINDOW_CHARS, "near text"
    body = format_window(DocumentWindow(preceding_source=[far, near], following_source=[near, far]))
    before, after = body.split("After:")
    assert before.rstrip().endswith("near text\n>>>")
    assert after.lstrip().startswith("<<<\nnear text")
    assert len(before) < MAX_WINDOW_CHARS + 40
    assert not DocumentWindow(preceding_target=["only targets"])


def test_all_features_prompt_matches_snapshot() -> None:
    prompt = (
        _pipeline().prepare(_request("stable_prefix", "summary", "defined_terms", "window")).prompt
    )
    assert prompt is not None
    text = f"=== system ===\n{prompt.system}\n=== user ===\n{prompt.user}\n"
    if UPDATE:
        SNAPSHOT.write_text(text, encoding="utf-8", newline="\n")
    assert SNAPSHOT.read_text(encoding="utf-8") == text


def test_a_prompts_dir_without_v2_still_builds_v1(tmp_path: Path) -> None:
    (tmp_path / "translate.v1.md").write_bytes((PROMPTS / "translate.v1.md").read_bytes())
    builder = PromptBuilder(tmp_path)
    assert builder.template.template_id.startswith("translate.v1@")


def test_dry_run_notes_point_at_missing_document_context() -> None:
    features = parse_features([*DOCUMENT_FEATURES])
    bare = TranslationRequest(text="x", source_lang="en", target_lang="th")
    assert document_context_notes(bare, features) == [
        "summary: none given (made by a model call, so not in a dry run)",
        "defined terms: none given",
        "window: no neighbouring text given",
    ]
    assert document_context_notes(_request(), features) == []
    assert document_context_notes(bare, FEATURES[Mode.FULL]) == []
