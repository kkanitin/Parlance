"""The `naturalize` feature in the pipeline (PAR-220): draft → native rewrite → guard → re-check."""

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from parlance.errors import ModelCallError
from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, Mode, TranslationRequest, Usage
from parlance.naturalize import guard
from parlance.naturalize.guard import GUARD_ERROR, NEGATION_CHANGED, TERMS_LOST
from parlance.naturalize.rewriter import (
    NATURALIZE_FAILED_WARNING,
    NATURALIZE_NUMBERING_WARNING,
    Rewriter,
)
from parlance.output_check import MARKDOWN_OUTPUT_WARNING
from parlance.pipeline import runner
from parlance.pipeline.runner import (
    NATURALIZE_SKIPPED_WARNING,
    PipelineConfigError,
    TranslationPipeline,
)
from parlance.prompt_template import PromptBuilder
from parlance.refine.critic import MqmCritic
from parlance.refine.refiner import Refiner
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from parlance.translators.base import ChatCompletion
from tests.fakes import FakeChatModel, ScriptedChatModel

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "src" / "parlance" / "prompts"
TEXT = "Read your policy. Pay the premium."
DRAFTS = {
    "Read your policy.": "อ่านกรมธรรม์ของท่าน",
    "Pay the premium.": "ชำระเบี้ยประกันภัย",
    "Pay 500 baht.": "ชำระ 500 บาท",
    "The policy does not cover floods.": "กรมธรรม์ไม่คุ้มครองน้ำท่วม",
}
TERM = GlossaryTerm(
    term_id="premium",
    source_lang="en",
    target_lang="th",
    domain="insurance",
    source_term="premium",
    target_term="เบี้ยประกันภัย",
)
CALL_USAGE = Usage(input_tokens=10, output_tokens=5, cost_usd=0.001)  # as FakeChatModel's
NATIVE = {"อ่านกรมธรรม์ของท่าน": "โปรดอ่านกรมธรรม์ของท่าน"}  # a rewrite the guard keeps


class RateLimitError(Exception):
    """HTTP 429, as LiteLLM's, which `is_rate_limit` recognises."""

    status_code = 429


class Writer(FakeChatModel):
    """Drafts from ``DRAFTS`` on the first call; every later call is the rewrite, which
    answers each numbered draft with ``rewrite(draft)`` (or ``answer``, or raises)."""

    def __init__(
        self,
        rewrite: Callable[[str], str] = lambda draft: NATIVE.get(draft, draft),
        *,
        answer: str | None = None,
        error: Exception | None = None,
    ) -> None:
        super().__init__(reply=lambda text: DRAFTS.get(text, rewrite(text)))
        self._answer, self._error = answer, error

    def complete(self, system: str, user: str) -> ChatCompletion:
        if self.prompts and self._error is not None:  # the draft call has been made
            self.prompts.append((system, user))
            raise self._error
        if self.prompts and self._answer is not None:
            self.prompts.append((system, user))
            return ChatCompletion(text=self._answer, model=self.name, usage=CALL_USAGE)
        return super().complete(system, user)


def _pipeline(
    writer: FakeChatModel | None = None, *, with_rewriter: bool = True, **options: Any
) -> TranslationPipeline:
    return TranslationPipeline(
        glossary=InMemoryGlossaryRepository([TERM, *reverse_terms([TERM])]),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=writer or Writer(),
        rewriter=Rewriter(PROMPTS_DIR) if with_rewriter else None,
        **options,
    )


def _request(
    features: list[str] | None = None, text: str = TEXT, **fields: Any
) -> TranslationRequest:
    return TranslationRequest(
        text=text,
        source_lang="en",
        target_lang="th",
        mode=Mode.GLOSSARY,
        features=features,
        **fields,
    )


def test_flag_off_gives_the_same_result_and_no_extra_call() -> None:
    writer = Writer()
    with_rewriter = _pipeline(writer).translate(_request())
    without = _pipeline(with_rewriter=False).translate(_request())
    assert len(writer.prompts) == 1  # the draft only
    assert with_rewriter.naturalize is None
    timing = {"latency_ms", "timings"}  # wall-clock time differs between calls
    assert with_rewriter.model_dump(exclude=timing) == without.model_dump(exclude=timing)


def test_a_clean_rewrite_is_kept_and_the_output_is_checked_again() -> None:
    writer = Writer()
    result = _pipeline(writer).translate(_request(["glossary", "naturalize"]))
    report = result.naturalize
    assert report is not None
    assert result.text.startswith("โปรดอ่านกรมธรรม์ของท่าน")
    assert report.draft.startswith("อ่านกรมธรรม์ของท่าน")
    assert (report.sent, report.rewritten, report.accepted, report.rejected) == (2, 1, 1, 0)
    assert report.template.startswith("naturalize.v2@")
    assert result.segment_signals[0].translation == "โปรดอ่านกรมธรรม์ของท่าน"
    assert result.terms.hit == ["premium"]
    assert report.usage.cost_usd is not None
    assert result.usage.cost_usd == pytest.approx(0.002)  # the draft and the rewrite
    assert result.timings is not None
    assert result.timings.model_calls == 2
    assert "naturalize" in result.timings.stages_ms


def test_the_rewrite_prompt_does_not_contain_the_source() -> None:
    writer = Writer()
    _pipeline(writer).translate(_request(["glossary", "naturalize"]))
    system, user = writer.prompts[1]
    for sentence in ("Read your policy.", "Pay the premium."):
        assert sentence not in system + user
    assert "อ่านกรมธรรม์ของท่าน" in user


def test_a_rewrite_that_loses_a_glossary_term_keeps_its_draft() -> None:
    lose_term = {**NATIVE, "ชำระเบี้ยประกันภัย": "ชำระค่าเบี้ยประกัน"}
    result = _pipeline(Writer(lambda d: lose_term.get(d, d))).translate(
        _request(["glossary", "naturalize"])
    )
    report = result.naturalize
    assert report is not None
    assert (report.rewritten, report.accepted, report.rejected) == (2, 1, 1)
    assert report.rejection_reasons == {TERMS_LOST: 1}
    [rejected] = [s for s in report.segments if not s.accepted]
    assert (rejected.index, rejected.reasons) == (1, [TERMS_LOST])
    assert "ชำระเบี้ยประกันภัย" in result.text
    assert "ชำระค่าเบี้ยประกัน" not in result.text
    assert result.terms.hit == ["premium"]


def test_a_rewrite_that_changes_a_number_keeps_its_draft() -> None:
    result = _pipeline(Writer(lambda d: d.replace("500", "600"))).translate(
        _request(["naturalize"], text="Pay 500 baht.")
    )
    report = result.naturalize
    assert report is not None
    assert (report.accepted, report.rejected) == (0, 1)
    assert report.rejection_reasons == {"facts": 1}
    assert result.text == "ชำระ 500 บาท"


def test_a_rewrite_that_drops_a_negation_keeps_its_draft() -> None:
    result = _pipeline(Writer(lambda d: d.replace("ไม่", ""))).translate(
        _request(["naturalize"], text="The policy does not cover floods.")
    )
    report = result.naturalize
    assert report is not None
    assert report.rejected == 1
    assert "negation" in report.rejection_reasons
    assert result.text == "กรมธรรม์ไม่คุ้มครองน้ำท่วม"


def test_a_rewrite_that_loses_its_numbering_keeps_every_draft() -> None:
    result = _pipeline(Writer(answer="no numbers here")).translate(
        _request(["glossary", "naturalize"])
    )
    assert result.naturalize is not None
    assert result.naturalize.rewritten == 0
    assert NATURALIZE_NUMBERING_WARNING in result.warnings
    assert result.text == result.naturalize.draft


def test_a_draft_without_numbering_is_not_rewritten() -> None:
    writer = FakeChatModel(reply=lambda text: DRAFTS.get(text, text), keep_numbers=False)
    result = _pipeline(writer).translate(_request(["glossary", "naturalize"]))
    assert result.naturalize is not None
    assert result.naturalize.sent == 0
    assert NATURALIZE_SKIPPED_WARNING in result.warnings
    assert len(writer.prompts) == 1


def test_a_rate_limited_rewrite_is_raised_for_the_eval_to_retry() -> None:
    pipeline = _pipeline(Writer(error=RateLimitError("429")), naturalize_raises_rate_limits=True)
    with pytest.raises(ModelCallError, match="RateLimitError"):
        pipeline.translate(_request(["naturalize"]))


def test_a_rate_limited_rewrite_keeps_the_checked_draft_outside_the_eval() -> None:
    # Documents, subtitles and the API would otherwise lose a finished draft.
    result = _pipeline(Writer(error=RateLimitError("429"))).translate(
        _request(["glossary", "naturalize"])
    )
    assert result.naturalize is not None
    assert result.naturalize.accepted == 0
    assert result.text == result.naturalize.draft
    assert NATURALIZE_FAILED_WARNING.format(error="RateLimitError") in result.warnings


def test_another_rewrite_failure_keeps_the_draft_with_a_warning() -> None:
    result = _pipeline(Writer(error=RuntimeError("quotes the text"))).translate(
        _request(["naturalize"])
    )
    assert result.naturalize is not None
    assert result.naturalize.accepted == 0
    assert any("naturalize failed (RuntimeError)" in w for w in result.warnings)
    assert not any("quotes the text" in w for w in result.warnings)


def test_naturalize_without_a_rewriter_is_refused_before_the_draft_call() -> None:
    writer = Writer()
    with pytest.raises(PipelineConfigError, match="rewriter"):
        _pipeline(writer, with_rewriter=False).translate(_request(["naturalize"]))
    assert writer.prompts == []


def test_naturalize_rewrites_the_refined_text_when_refine_is_on_too() -> None:
    # The critic flags every segment; refine (the translator's second call) answers in
    # the refine format, then the third call is the rewrite.
    refined = "กรุณาอ่านกรมธรรม์ของท่าน"  # differs from the draft, so the start is visible
    refined_native = "กรุณาอ่านกรมธรรม์ของท่านให้ละเอียด"

    class RefineThenRewrite(Writer):
        def complete(self, system: str, user: str) -> ChatCompletion:
            if "Fix these draft translations" in user:
                self.prompts.append((system, user))
                drafts = re.findall(r"^\s+DRAFT: (.*)$", user, re.MULTILINE)
                text = "\n".join(f"[{n}] {refined}" for n, _ in enumerate(drafts, 1))
                return ChatCompletion(text=text, model=self.name, usage=CALL_USAGE)
            return super().complete(system, user)

    def flag_first(user: str) -> str:
        return json.dumps(
            {
                "segments": [
                    {
                        "n": 1,
                        "errors": [
                            {
                                "span": "อ่าน",
                                "category": "fluency",
                                "severity": "major",
                                "explanation": "x",
                            }
                        ],
                    },
                ]
            },
            ensure_ascii=False,
        )

    writer = RefineThenRewrite(lambda draft: refined_native if draft == refined else draft)
    pipeline = _pipeline(
        writer,
        critic=MqmCritic(ScriptedChatModel(flag_first, name="fake/critic"), PROMPTS_DIR),
        refiner=Refiner(PROMPTS_DIR),
    )
    result = pipeline.translate(_request(["naturalize", "refine"], text="Read your policy."))
    assert result.refine is not None
    assert result.naturalize is not None
    assert result.refine.refined == 1
    assert result.naturalize.draft == refined  # the rewrite started from refine's output
    _, rewrite_prompt = writer.prompts[-1]
    assert f"[1] {refined}" in rewrite_prompt
    assert f"[1] {DRAFTS['Read your policy.']}" not in rewrite_prompt
    assert result.naturalize.accepted == 1
    assert result.text == refined_native
    assert result.segment_signals[0].critique is not None  # refine's annotations carry over


def test_naturalize_info_names_the_template() -> None:
    info = _pipeline().naturalize_info
    assert info is not None
    assert info["template"].startswith("naturalize.v2@")
    assert _pipeline(with_rewriter=False).naturalize_info is None


def test_blank_drafts_make_no_rewrite_call_and_count_no_model_call() -> None:
    writer = FakeChatModel(reply=lambda _: "")
    result = _pipeline(writer).translate(_request(["naturalize"], text="Read your policy."))
    assert result.naturalize is not None
    assert result.naturalize.sent == 0
    assert len(writer.prompts) == 1  # the draft only
    assert result.timings is not None
    assert result.timings.model_calls == 1
    assert "naturalize" not in result.timings.stages_ms


def test_a_rewrite_that_adds_a_negation_keeps_its_draft() -> None:
    result = _pipeline(Writer(lambda d: d.replace("ชำระ", "ไม่ชำระ"))).translate(
        _request(["glossary", "naturalize"])
    )
    report = result.naturalize
    assert report is not None
    [rejected] = [s for s in report.segments if not s.accepted]
    assert (rejected.index, rejected.reasons) == (1, [NEGATION_CHANGED])
    assert "ไม่ชำระ" not in result.text


def test_a_guard_that_raises_rejects_the_rewrite_instead_of_failing_the_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(*args: Any, **kwargs: Any) -> guard.GuardVerdict:
        raise RuntimeError("alignment found no path")

    monkeypatch.setattr(runner, "check_rewrite", broken)
    result = _pipeline().translate(_request(["glossary", "naturalize"]))
    report = result.naturalize
    assert report is not None
    assert (report.accepted, report.rejection_reasons) == (0, {GUARD_ERROR: 1})
    assert result.text == report.draft


def test_a_looping_rewrite_keeps_the_draft() -> None:
    loop = " ".join(["Read it."] * 40)
    writer = FakeChatModel(
        reply=lambda text: {"กรุณาอ่านกรมธรรม์ของท่าน": "Please read your policy."}.get(text, loop)
    )
    pipeline = _pipeline(writer)
    result = pipeline.translate(
        TranslationRequest(
            text="กรุณาอ่านกรมธรรม์ของท่าน",
            source_lang="th",
            target_lang="en",
            mode=Mode.GLOSSARY,
            features=["naturalize"],
        )
    )
    assert result.text == "Please read your policy."
    assert result.naturalize is not None
    assert result.naturalize.rejection_reasons == {GUARD_ERROR: 1}  # no alignment path


def test_a_number_moved_to_a_neighbour_by_the_draft_and_then_dropped_is_caught() -> None:
    # The draft put "30" (from segment 2's source) in segment 1. Per segment, dropping it
    # looks like a fix; on the whole text the number is gone.
    source = "ผู้เอาประกันภัยต้องชำระเบี้ยประกันภัยให้ครบถ้วน ภายใน 30 วันนับแต่วันครบกำหนด"
    drafts = {
        "ผู้เอาประกันภัยต้องชำระเบี้ยประกันภัยให้ครบถ้วน": (
            "The insured must pay the premium in full within 30 days"
        ),
        "ภายใน 30 วันนับแต่วันครบกำหนด": "from the due date.",
        "The insured must pay the premium in full within 30 days": (
            "The insured must pay the full premium"
        ),
    }
    writer = FakeChatModel(reply=lambda text: drafts.get(text, text))
    result = _pipeline(writer).translate(
        TranslationRequest(
            text=source,
            source_lang="th",
            target_lang="en",
            mode=Mode.GLOSSARY,
            features=["glossary", "naturalize"],
        )
    )
    report = result.naturalize
    assert report is not None
    assert report.accepted == 0
    assert report.rejection_reasons == {"document:facts": 1}
    assert "30" in result.text
    assert result.facts is not None
    assert result.facts.ok


def test_a_rejected_rewrite_with_markdown_does_not_flag_the_output() -> None:
    answer = "[1] โปรดอ่านกรมธรรม์ของท่าน\n[2] **ชำระเบี้ยประกันภัย**"
    result = _pipeline(Writer(answer=answer)).translate(_request(["glossary", "naturalize"]))
    report = result.naturalize
    assert report is not None
    assert (report.accepted, report.rejection_reasons) == (1, {"format": 1})
    assert "**" not in result.text
    assert MARKDOWN_OUTPUT_WARNING not in result.warnings


def test_a_forbidden_variant_of_another_sentences_term_is_rejected() -> None:
    insurer = GlossaryTerm(
        term_id="insurer",
        source_lang="en",
        target_lang="th",
        domain="insurance",
        source_term="insurer",
        target_term="ผู้รับประกันภัย",
        forbidden_variants=["บริษัทประกัน"],
    )
    drafts = {
        "The insurer pays the claim.": "ผู้รับประกันภัยจ่ายค่าสินไหม",
        "The company is based in Bangkok.": "บริษัทตั้งอยู่ในกรุงเทพฯ",
        "บริษัทตั้งอยู่ในกรุงเทพฯ": "บริษัทประกันตั้งอยู่ในกรุงเทพฯ",
    }
    pipeline = TranslationPipeline(
        glossary=InMemoryGlossaryRepository([insurer]),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=FakeChatModel(reply=lambda text: drafts.get(text, text)),
        rewriter=Rewriter(PROMPTS_DIR),
    )
    result = pipeline.translate(
        _request(
            ["glossary", "naturalize"],
            text="The insurer pays the claim. The company is based in Bangkok.",
        )
    )
    report = result.naturalize
    assert report is not None
    assert report.rejection_reasons == {"forbidden": 1}
    assert result.terms.forbidden_used == []
