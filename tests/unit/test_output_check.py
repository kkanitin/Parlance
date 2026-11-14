"""Output check (PAR-94): flag text that is probably not just a translation.

Examples are real outputs from the 2026-11-08 runs on the public test set.
"""

from pathlib import Path

import pytest

from parlance.eval.dataset import load_dataset
from parlance.eval.report import render_summary, summarize
from parlance.eval.runner import run_eval
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, Mode
from parlance.pipeline.modes import mode_variant
from parlance.pipeline.output_check import (
    MARKDOWN_OUTPUT_WARNING,
    OVERLONG_OUTPUT_WARNING,
    check_output,
)
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.pipeline.runner import TranslationPipeline
from parlance.profiles import get_profile
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from tests.fakes import FakeChatModel

ROOT = Path(__file__).resolve().parents[2]
SMOKE = ROOT / "tests" / "fixtures" / "smoke.jsonl"
EN = get_profile("en")
TH = get_profile("th")

S18_SOURCE = (
    "Section 18 No person shall act as an insurer by entering into a life insurance contract "
    "with any person, unless he or she has obtained a license to undertake life insurance "
    "business. No person shall use a form of insurance contract of a company, which he or "
    "she is not entitled to use under this Act."
)
# qwen3:8b with thinking on (PAR-32): a wrong translation plus its own explanation.
S18_COMMENTARY = (
    "**มาตรา 18**\n"
    "ผู้เอาประกันภัยจะไม่สามารถทำสัญญาประกันชีวิตกับบุคคลใดได้ "
    "ยกเว้นเมื่อผู้นั้มีใบอนุญาตให้ดำเนินธุรกิจประกันชีวิต\n\n"
    "**มาตรา 2**\n"
    "บุคคลใดไม่สามารถใช้แบบฟอร์มของสัญญาประกันภัยของบริษัท "
    "ซึ่งบุคคลนั้นไม่มีสิทธิ์ในการใช้ภายใต้พระราชบัญญัตินี้\n\n"
    "---\n\n"
    "### คำอธิบายเพิ่มเติม:\n"
    '1. **การแปล "insurer"**\n'
    '   - ตามคำสั่งของผู้ใช้ "insured" แปลเป็น "ผู้เอาประกันภัย" แต่ "insurer" '
    "ไม่ได้ระบุในคำสั่ง ดังนั้นการแปล insurer อาจต้องใช้คำทั่วไปในภาษาไทย\n"
)
S18_GOOD = (
    "มาตรา ๑๘ ห้ามมิให้ผู้ใดทำการเป็นผู้รับประกันภัยโดยทำสัญญาประกันชีวิตกับบุคคลใด ๆ "
    "เว้นแต่จะเป็นผู้ได้รับใบอนุญาตประกอบธุรกิจประกันชีวิต "
    "ห้ามมิให้ผู้ใดใช้กรมธรรม์ประกันภัยของบริษัทซึ่งตนไม่มีสิทธิใช้ตามพระราชบัญญัตินี้"
)


def test_commentary_with_markdown_is_flagged() -> None:
    warnings = check_output(S18_SOURCE, S18_COMMENTARY, EN, TH)
    assert MARKDOWN_OUTPUT_WARNING in warnings
    assert OVERLONG_OUTPUT_WARNING in warnings


def test_a_normal_translation_is_not_flagged() -> None:
    assert check_output(S18_SOURCE, S18_GOOD, EN, TH) == []


@pytest.mark.parametrize(
    ("source", "output"),
    [
        # The sentence repeated twice (qwen3:8b, `full`).
        (
            "Section 3 The Life Insurance Act, B.E. 2510 (1967) shall be repealed.",
            "มาตรา ๓ พระราชบัญญัติประกันชีวิต พ.ศ. ๒๕๑๐ (๑๙๖๗) ให้สิ้นสุดลง "
            "พระราชบัญญัติประกันชีวิต พ.ศ. ๒๕๑๐ (๑๙๖๗) ให้สิ้นสุดลง",
        ),
        # "government subsidies" turned into "benefits or dividends from government money
        # or property".
        (
            "(11) government subsidies.",
            "(11) ผลประโยชน์หรือเงินปันผลที่ได้รับจากเงินหรือทรัพย์สินของรัฐบาล",
        ),
    ],
)
def test_much_longer_output_is_flagged(source: str, output: str) -> None:
    assert check_output(source, output, EN, TH) == [OVERLONG_OUTPUT_WARNING]


@pytest.mark.parametrize(
    ("source", "output", "source_profile", "target_profile"),
    [
        # Short items are long relative to their source; the 20-character slack covers it.
        ("(3) reinsurance;", "(3) การประกันภัยต่อ;", EN, TH),
        (
            "(3) is, or has been, declared bankrupt;",
            "(3) เป็นบุคคลที่ถูกพิพากษาให้ล้มละลาย หรือเคยถูกพิพากษาให้ล้มละลาย;",
            EN,
            TH,
        ),
        # Thai to English: English needs more characters for the same content.
        (
            "มาตรา ๓ ให้ยกเลิกพระราชบัญญัติประกันชีวิต พ.ศ. ๒๕๑๐",
            "Section 3 The Life Insurance Act, B.E. 2510 (1967) shall be repealed.",
            TH,
            EN,
        ),
    ],
)
def test_normal_length_differences_are_not_flagged(
    source: str, output: str, source_profile: object, target_profile: object
) -> None:
    assert check_output(source, output, source_profile, target_profile) == []  # type: ignore[arg-type]


def test_markdown_that_the_source_has_is_not_flagged() -> None:
    source = "**Warning:** the premium is due.\n- first item"
    output = "**คำเตือน:** ต้องชำระเบี้ยประกันภัย\n- รายการแรก"
    assert check_output(source, output, EN, TH) == []


def test_profiles_give_relative_lengths() -> None:
    assert EN.relative_length == 1.0
    assert 0.5 < TH.relative_length < 1.0


def test_pipeline_adds_the_warning_and_summary_counts_it(
    glossary_terms: list[GlossaryTerm],
) -> None:
    def ramble(text: str) -> str:
        return f"{text}\n\n### Note\nI translated this carefully and kept every term."

    pipeline = TranslationPipeline(
        glossary=InMemoryGlossaryRepository(glossary_terms),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(ROOT / "src" / "parlance" / "prompts"),
        chat_model=FakeChatModel(reply=ramble),
    )
    item = load_dataset(SMOKE)[0]
    results = run_eval([item], [mode_variant(Mode.PLAIN)], pipeline.translate, glossary_terms)
    [result] = results
    assert result.result is not None
    assert MARKDOWN_OUTPUT_WARNING in result.result.warnings

    [row] = summarize(results)
    assert (row.extra_text, row.extra_text_rate) == (1, 1.0)
    manifest = {
        "started_at": "2026-11-08T00:00:00+00:00",
        "dataset": "smoke.jsonl",
        "dataset_sha256": "0" * 64,
        "items": 1,
        "origins": ["synthetic"],
        "llm_model": "fake/echo",
        "llm_temperature": 0.0,
        "prompt_template": "translate.v1@x",
        "git_sha": "abc",
    }
    summary = render_summary([row], manifest)
    assert "| Extra text |" in summary
    assert "| 1 (100%) |" in summary
