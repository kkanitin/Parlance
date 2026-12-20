"""The `refine` feature in the pipeline (PAR-166): draft → MQM critique → refine → re-check."""

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from parlance import cli
from parlance.api.app import app, get_pipeline
from parlance.config import Settings
from parlance.errors import ModelCallError
from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, Mode, TranslationRequest, Usage
from parlance.output_check import MARKDOWN_OUTPUT_WARNING
from parlance.pipeline.runner import (
    CRITIQUE_CALL_FAILED_WARNING,
    NUMBERING_WARNING,
    REFINE_SAME_MODEL_WARNING,
    REFINE_SKIPPED_WARNING,
    PipelineConfigError,
    TranslationPipeline,
)
from parlance.prompt_template import PromptBuilder
from parlance.quality.llm_judge import LLMJudgeEstimator
from parlance.refine.critic import CRITIQUE_FAILED_WARNING, MqmCritic
from parlance.refine.refiner import Refiner
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from parlance.translators.base import ChatCompletion, is_rate_limit
from tests.fakes import FakeChatModel, FakeJudgeChatModel, ScriptedChatModel

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "src" / "parlance" / "prompts"
TEXT = "Read your policy. Pay the premium."
DRAFTS = {"Read your policy.": "อ่านกรมธรรม์", "Pay the premium.": "ชำระเงิน"}
TERM = GlossaryTerm(
    term_id="premium",
    source_lang="en",
    target_lang="th",
    domain="insurance",
    source_term="premium",
    target_term="เบี้ยประกันภัย",
)
DRAFT_USAGE = Usage(input_tokens=10, output_tokens=5, cost_usd=0.001)  # FakeChatModel
CRITIC_USAGE = Usage(input_tokens=30, output_tokens=12, cost_usd=0.003)  # ScriptedChatModel
REFINE_USAGE = Usage(input_tokens=7, output_tokens=3, cost_usd=0.0007)
_PAIR = re.compile(r"^\[(\d+)\] SOURCE: .*\n\s+TRANSLATION: (.*)$", re.MULTILINE)
_DRAFT = re.compile(r"^\s+DRAFT: (.*)$", re.MULTILINE)


class Translator(FakeChatModel):
    """Drafts from ``drafts``; answers a refine prompt with ``fix(draft)`` per segment."""

    def __init__(
        self,
        fix: Callable[[str], str] = lambda d: d.replace("เงิน", "เบี้ยประกันภัย"),
        drafts: dict[str, str] = DRAFTS,
    ):
        super().__init__(reply=lambda text: drafts.get(text, text))
        self._fix = fix
        self.refine_prompts: list[str] = []

    def complete(self, system: str, user: str) -> ChatCompletion:
        if "Fix these draft translations" not in user:
            return super().complete(system, user)
        self.refine_prompts.append(user)
        drafts = _DRAFT.findall(user)
        text = "\n".join(f"[{n}] {self._fix(d)}" for n, d in enumerate(drafts, 1))
        return ChatCompletion(text=text, model=self.name, usage=REFINE_USAGE)


def flag_money(user: str) -> str:
    """A critic that flags เงิน (money) as a terminology error wherever a draft has it."""
    segments = []
    for n, translation in _PAIR.findall(user):
        errors = (
            [{"span": "เงิน", "category": "terminology", "severity": "major", "explanation": "x"}]
            if "เงิน" in translation
            else []
        )
        segments.append({"n": int(n), "errors": errors})
    return json.dumps({"segments": segments}, ensure_ascii=False)


def _pipeline(
    *,
    translator: FakeChatModel | None = None,
    critic: ScriptedChatModel | None = None,
    judge: FakeJudgeChatModel | None = None,
    with_refine: bool = True,
    **options: Any,
) -> TranslationPipeline:
    return TranslationPipeline(
        glossary=InMemoryGlossaryRepository([TERM, *reverse_terms([TERM])]),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=translator or Translator(),
        quality_estimator=None if judge is None else LLMJudgeEstimator(judge, PROMPTS_DIR),
        critic=MqmCritic(critic or ScriptedChatModel(flag_money, name="fake/critic"), PROMPTS_DIR)
        if with_refine
        else None,
        refiner=Refiner(PROMPTS_DIR) if with_refine else None,
        **options,
    )


def _request(features: list[str] | None = None, **fields: Any) -> TranslationRequest:
    # 0.4: a segment with no other signal (confidence 0.5) does not need review, so only
    # the missed glossary term flags the draft's second segment.
    return TranslationRequest(
        text=TEXT,
        source_lang="en",
        target_lang="th",
        mode=Mode.GLOSSARY,
        features=features,
        **{"review_threshold": 0.4, **fields},
    )


def test_flag_off_gives_the_same_result_and_no_extra_call() -> None:
    critic = ScriptedChatModel(flag_money, name="fake/critic")
    with_refine = _pipeline(critic=critic).translate(_request())
    without = _pipeline(with_refine=False).translate(_request())
    assert critic.prompts == []
    assert with_refine.refine is None
    timing = {"latency_ms", "timings"}  # wall-clock time differs between calls
    assert with_refine.model_dump(exclude=timing) == without.model_dump(exclude=timing)


def test_refine_all_fixes_the_flagged_segment_and_rechecks_the_output() -> None:
    translator = Translator()
    critic = ScriptedChatModel(flag_money, name="fake/critic")
    result = _pipeline(translator=translator, critic=critic).translate(
        _request(["glossary", "refine"])
    )

    assert result.mode == "llm[glossary+refine]"
    assert result.features == ["glossary", "refine"]
    assert "ชำระเบี้ยประกันภัย" in result.text
    assert "เงิน" not in result.text
    # Re-checked on the final text: the term is now hit and the segment no longer flagged.
    assert result.terms.hit == ["premium"]
    assert result.terms.missed == []
    first, second = result.segment_signals
    assert second.translation == "ชำระเบี้ยประกันภัย"
    assert second.draft == "ชำระเงิน"
    assert second.terms is not None
    assert second.terms.hit == ["premium"]
    assert second.needs_review is False
    assert [e.span for e in second.critique or []] == ["เงิน"]
    assert first.critique == []  # critiqued, nothing found
    assert first.draft is None  # not refined
    assert result.review is not None
    assert result.review.flagged == 0

    report = result.refine
    assert report is not None
    assert (report.scope, report.min_severity) == ("all", "minor")
    assert (report.critiqued, report.refined) == (2, 1)
    assert report.critic.startswith("mqm-critic:fake/critic critique.v1@")
    assert report.refine_template.startswith("refine.v1@")
    assert "ชำระเงิน" in report.draft
    assert report.critique_usage == CRITIC_USAGE
    assert report.refine_usage == REFINE_USAGE
    assert result.usage == DRAFT_USAGE + CRITIC_USAGE + REFINE_USAGE
    assert result.model == "fake/echo"  # the draft's model

    # Only the flagged segment went to refine, with the glossary the draft prompt had.
    [refine_prompt] = translator.refine_prompts
    assert "DRAFT: ชำระเงิน" in refine_prompt
    assert "อ่านกรมธรรม์" not in refine_prompt
    assert "Required terminology" in refine_prompt
    [(_, critic_prompt)] = critic.prompts
    assert "premium → เบี้ยประกันภัย" in critic_prompt


def test_without_the_glossary_feature_neither_step_sees_the_glossary() -> None:
    translator = Translator()
    critic = ScriptedChatModel(flag_money, name="fake/critic")
    result = _pipeline(translator=translator, critic=critic).translate(_request(["refine"]))
    assert result.mode == "llm[refine]"
    [(_, critic_prompt)] = critic.prompts
    assert "glossary" not in critic_prompt.lower()
    [refine_prompt] = translator.refine_prompts
    assert "Required terminology" not in refine_prompt
    assert result.terms.hit == ["premium"]  # the post-check runs in every mode


def test_needs_review_critiques_only_the_flagged_segments() -> None:
    critic = ScriptedChatModel(flag_money, name="fake/critic")
    result = _pipeline(critic=critic).translate(
        _request(["glossary", "refine"], refine_scope="needs_review")
    )
    [(_, critic_prompt)] = critic.prompts
    assert "Pay the premium." in critic_prompt
    assert "Read your policy." not in critic_prompt
    assert result.refine is not None
    assert (result.refine.scope, result.refine.critiqued, result.refine.refined) == (
        "needs_review",
        1,
        1,
    )
    first, second = result.segment_signals
    assert first.critique is None  # not sent
    assert [e.span for e in second.critique or []] == ["เงิน"]
    assert second.needs_review is False  # decided again on the refined text


def test_the_pipeline_default_scope_applies_when_the_request_names_none() -> None:
    critic = ScriptedChatModel(flag_money, name="fake/critic")
    pipeline = _pipeline(critic=critic, refine_scope="needs_review")
    result = pipeline.translate(_request(["glossary", "refine"]))
    assert result.refine is not None
    assert result.refine.scope == "needs_review"
    assert result.refine.critiqued == 1
    overridden = pipeline.translate(_request(["glossary", "refine"], refine_scope="all"))
    assert overridden.refine is not None
    assert overridden.refine.critiqued == 2


def test_needs_review_with_nothing_flagged_makes_no_extra_call() -> None:
    critic = ScriptedChatModel(flag_money, name="fake/critic")
    translator = Translator()
    clean = FakeChatModel(reply=lambda _: "ชำระเบี้ยประกันภัย")
    result = _pipeline(translator=clean, critic=critic).translate(
        _request(["glossary", "refine"], refine_scope="needs_review")
    )
    assert critic.prompts == []
    assert translator.refine_prompts == []
    assert result.refine is not None  # the feature was on, with nothing to do
    assert (result.refine.critiqued, result.refine.refined) == (0, 0)
    assert result.usage == DRAFT_USAGE
    assert all(s.critique is None and s.draft is None for s in result.segment_signals)


def test_needs_review_scores_the_draft_then_rescores_only_refined_segments() -> None:
    judge = FakeJudgeChatModel(score=lambda _s, t: 30 if "เงิน" in t else 90)
    result = _pipeline(judge=judge).translate(
        _request(["glossary", "refine"], refine_scope="needs_review", review_threshold=0.7)
    )
    draft_call, final_call = judge.prompts
    assert draft_call[1].count("TRANSLATION:") == 2
    assert final_call[1].count("TRANSLATION:") == 1
    assert "ชำระเบี้ยประกันภัย" in final_call[1]
    first, second = result.segment_signals
    assert first.quality_score == 0.9  # kept from the draft
    assert second.quality_score == 0.9  # re-scored on the refined text
    judge_usage = Usage(input_tokens=20, output_tokens=4, cost_usd=0.0002)
    assert result.quality_usage == judge_usage + judge_usage
    expected = DRAFT_USAGE + CRITIC_USAGE + REFINE_USAGE + judge_usage + judge_usage
    assert result.usage.model_dump(exclude={"cost_usd"}) == expected.model_dump(
        exclude={"cost_usd"}
    )
    assert result.usage.cost_usd == pytest.approx(expected.cost_usd)


def test_scope_all_scores_only_the_final_text() -> None:
    judge = FakeJudgeChatModel()
    result = _pipeline(judge=judge).translate(_request(["glossary", "refine"]))
    [(_, user)] = judge.prompts
    assert "ชำระเบี้ยประกันภัย" in user
    assert "ชำระเงิน" not in user
    assert all(s.quality_score == 0.9 for s in result.segment_signals)


def test_an_unusable_critique_keeps_the_draft_and_is_not_no_errors() -> None:
    translator = Translator()
    result = _pipeline(
        translator=translator, critic=ScriptedChatModel("I found no issues.", name="fake/critic")
    ).translate(_request(["glossary", "refine"]))
    assert translator.refine_prompts == []
    assert "ชำระเงิน" in result.text
    assert CRITIQUE_FAILED_WARNING in result.warnings
    assert all(s.critique is None for s in result.segment_signals)
    assert result.refine is not None
    assert result.refine.critique_usage == CRITIC_USAGE  # paid for all the same
    assert result.terms.missed == ["premium"]


class Failing(ScriptedChatModel):
    def __init__(self, error: Exception) -> None:
        super().__init__("unused", name="fake/critic")
        self._error = error

    def complete(self, system: str, user: str) -> ChatCompletion:
        raise self._error


class RateLimitError(Exception):
    status_code = 429


def test_a_failed_critic_call_keeps_the_draft_with_a_warning() -> None:
    result = _pipeline(critic=Failing(TimeoutError("with customer text"))).translate(
        _request(["glossary", "refine"])
    )
    assert "ชำระเงิน" in result.text
    assert CRITIQUE_CALL_FAILED_WARNING.format(error="TimeoutError") in result.warnings
    assert not any("customer" in w for w in result.warnings)
    # A document warning only: the draft's own checks decide the flags.
    assert result.segment_signals[0].needs_review is False


def test_a_rate_limited_critic_fails_the_request_for_the_eval_to_retry() -> None:
    with pytest.raises(ModelCallError) as caught:
        _pipeline(critic=Failing(RateLimitError("429"))).translate(_request(["refine"]))
    assert is_rate_limit(caught.value)


def test_a_rate_limited_refine_fails_the_request() -> None:
    class LimitedTranslator(Translator):
        def complete(self, system: str, user: str) -> ChatCompletion:
            if "Fix these draft translations" in user:
                raise RateLimitError("429")
            return super().complete(system, user)

    with pytest.raises(ModelCallError) as caught:
        _pipeline(translator=LimitedTranslator()).translate(_request(["refine"]))
    assert is_rate_limit(caught.value)


def test_a_broken_draft_numbering_skips_refine() -> None:
    critic = ScriptedChatModel(flag_money, name="fake/critic")
    broken = FakeChatModel(reply=lambda text: DRAFTS[text], keep_numbers=False)
    result = _pipeline(translator=broken, critic=critic).translate(_request(["refine"]))
    assert critic.prompts == []
    assert NUMBERING_WARNING in result.warnings
    assert REFINE_SKIPPED_WARNING in result.warnings
    assert result.refine is not None
    assert result.refine.critiqued == 0


PRICED = Usage(input_tokens=10, output_tokens=5, cost_usd=0.001, pricing="provider")


class PricedTranslator(Translator):
    """`Translator` whose calls are priced by the provider, as real LiteLLM calls are."""

    def complete(self, system: str, user: str) -> ChatCompletion:
        completion = super().complete(system, user)
        return completion.model_copy(update={"usage": PRICED})


class PricedCritic(ScriptedChatModel):
    def complete(self, system: str, user: str) -> ChatCompletion:
        return super().complete(system, user).model_copy(update={"usage": PRICED})


@pytest.mark.parametrize("scope", ["all", "needs_review"])
def test_refine_keeps_the_pricing_when_a_step_makes_no_call(scope: str) -> None:
    # Nothing to fix: the critic finds no error (scope all) or is never called (needs_review).
    clean = PricedTranslator(drafts={**DRAFTS, "Pay the premium.": "ชำระเบี้ยประกันภัย"})
    critic = PricedCritic(flag_money, name="fake/critic")
    result = _pipeline(translator=clean, critic=critic).translate(
        _request(["glossary", "refine"], refine_scope=scope)
    )
    assert result.refine is not None
    assert result.refine.refined == 0
    assert result.usage.pricing == "provider"


def test_refine_keeps_the_pricing_when_every_step_calls() -> None:
    critic = PricedCritic(flag_money, name="fake/critic")
    result = _pipeline(translator=PricedTranslator(), critic=critic).translate(
        _request(["glossary", "refine"])
    )
    assert result.refine is not None
    assert result.refine.refined == 1
    assert result.usage.pricing == "provider"


class NotingTranslator(Translator):
    """Drafts end with a markdown note after the last segment, as some models add."""

    def complete(self, system: str, user: str) -> ChatCompletion:
        completion = super().complete(system, user)
        if "Fix these draft translations" in user:
            return completion
        return completion.model_copy(
            update={"text": completion.text + "\n- note: I kept the legal term"}
        )


def test_markdown_in_an_unrefined_segment_is_still_flagged_after_refine() -> None:
    # Only segment 1 has the flagged word, so the note after segment 2 keeps its draft.
    translator = NotingTranslator(
        drafts={"Read your policy.": "ชำระเงิน", "Pay the premium.": "ชำระเบี้ยประกันภัย"}
    )
    result = _pipeline(translator=translator).translate(_request(["glossary", "refine"]))
    assert result.refine is not None
    assert result.refine.refined == 1  # segment 1 only
    assert result.segment_signals[1].draft is None  # the noted segment kept its draft
    assert MARKDOWN_OUTPUT_WARNING in result.warnings


def test_markdown_the_refiner_adds_is_flagged() -> None:
    translator = Translator(
        fix=lambda d: d.replace("เงิน", "เบี้ยประกันภัย") + "\nChanges:\n- replaced X"
    )
    result = _pipeline(translator=translator).translate(_request(["glossary", "refine"]))
    assert result.refine is not None
    assert result.refine.refined == 1
    assert MARKDOWN_OUTPUT_WARNING in result.warnings


def test_a_clean_refine_adds_no_markdown_warning() -> None:
    result = _pipeline().translate(_request(["glossary", "refine"]))
    assert result.refine is not None
    assert result.refine.refined == 1
    assert MARKDOWN_OUTPUT_WARNING not in result.warnings


def test_the_critic_on_the_translation_model_is_a_warning() -> None:
    critic = ScriptedChatModel(flag_money, name="fake/echo")  # the translator's name
    result = _pipeline(critic=critic).translate(_request(["refine"]))
    assert REFINE_SAME_MODEL_WARNING.format(model="fake/echo") in result.warnings
    assert result.refine is not None
    assert result.refine.refined == 1  # still runs


def test_refine_without_a_critic_is_a_configuration_error() -> None:
    with pytest.raises(PipelineConfigError, match="critic"):
        _pipeline(with_refine=False).translate(_request(["refine"]))


def test_refine_info_names_the_critic_and_both_templates() -> None:
    info = _pipeline(refine_scope="needs_review", refine_min_severity="major").refine_info
    assert info is not None
    assert info["critic_model"] == "fake/critic"
    assert info["critique_template"].startswith("critique.v1@")
    assert info["refine_template"].startswith("refine.v1@")
    assert (info["scope"], info["min_severity"]) == ("needs_review", "major")
    assert _pipeline(with_refine=False).refine_info is None


def test_min_severity_skips_minor_annotations() -> None:
    def minor(user: str) -> str:
        return flag_money(user).replace('"major"', '"minor"')

    translator = Translator()
    result = _pipeline(
        translator=translator,
        critic=ScriptedChatModel(minor, name="fake/critic"),
        refine_min_severity="major",
    ).translate(_request(["refine"]))
    assert translator.refine_prompts == []
    assert result.refine is not None
    assert (result.refine.critiqued, result.refine.refined) == (2, 0)
    assert result.refine.min_severity == "major"
    assert [e.severity for e in result.segment_signals[1].critique or []] == ["minor"]


def test_api_translate_with_refine() -> None:
    pipeline = _pipeline()
    app.dependency_overrides[get_pipeline] = lambda: pipeline
    try:
        response = TestClient(app).post(
            "/translate",
            json={
                "text": TEXT,
                "source_lang": "en",
                "target_lang": "th",
                "features": ["glossary", "refine"],
                "refine_scope": "needs_review",
                "review_threshold": 0.4,
            },
        )
        bad = TestClient(app).post(
            "/translate",
            json={"text": TEXT, "source_lang": "en", "target_lang": "th", "refine_scope": "some"},
        )
    finally:
        app.dependency_overrides.clear()
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["refine"]["scope"] == "needs_review"
    assert body["refine"]["refined"] == 1
    assert body["segment_signals"][1]["draft"] == "ชำระเงิน"
    assert body["segment_signals"][1]["critique"][0]["category"] == "terminology"
    assert bad.status_code == 422


def test_cli_translate_with_refine(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    settings = Settings(_env_file=None)
    glossary_csv = tmp_path / "glossary.csv"
    glossary_csv.write_text(
        "term_id,source_lang,target_lang,source_locale,target_locale,domain,"
        "source_term,target_term,forbidden_variants,notes\n"
        "premium,en,th,,,insurance,premium,เบี้ยประกันภัย,,\n",
        encoding="utf-8",
    )

    def chat_model(**kwargs: Any) -> FakeChatModel | ScriptedChatModel:
        if kwargs["model"] == settings.critic_model:
            return ScriptedChatModel(flag_money, name=kwargs["model"])
        return Translator()

    monkeypatch.setattr("parlance.cli.get_settings", lambda: settings)
    monkeypatch.setattr("parlance.pipeline.factory.LiteLLMChatModel", chat_model)
    args = ["translate", "--glossary-csv", str(glossary_csv), "--features", "glossary,refine"]
    result = CliRunner().invoke(
        cli.app, [*args, "--refine-scope", "all", "--review-threshold", "0.4", "--json", TEXT]
    )
    assert result.exit_code == 0, result.output
    body = json.loads(result.stdout)
    assert body["refine"]["refined"] == 1
    assert body["refine"]["critic"].startswith(f"mqm-critic:{settings.critic_model} ")
    assert "ชำระเบี้ยประกันภัย" in body["text"]

    bad = CliRunner().invoke(cli.app, [*args, "--refine-scope", "some", TEXT])
    assert bad.exit_code == 2
    assert "Traceback" not in bad.output


def test_eval_manifest_records_the_refine_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = Path(__file__).resolve().parents[2]

    def chat_model(**kwargs: Any) -> FakeChatModel:
        chat = FakeChatModel()
        chat.name = kwargs["model"]  # as `LiteLLMChatModel` names itself
        return chat

    monkeypatch.setattr("parlance.pipeline.factory.LiteLLMChatModel", chat_model)

    def run(features: str) -> dict[str, Any]:
        out = tmp_path / features.replace(",", "-")
        args = ["eval", "--set", str(root / "tests" / "fixtures" / "smoke.jsonl")]
        args += ["--features", features, "--glossary-csv", str(root / "data" / "glossary.csv")]
        result = CliRunner().invoke(cli.app, [*args, "--out", str(out)])
        assert result.exit_code == 0, result.output
        [run_dir] = out.iterdir()
        manifest: dict[str, Any] = json.loads((run_dir / "manifest.json").read_text("utf-8"))
        return manifest

    refine = run("glossary,refine")["refine"]
    settings = Settings(_env_file=None)
    assert refine["critic_model"] == settings.critic_model
    assert refine["critique_template"].startswith("critique.v1@")
    assert refine["refine_template"].startswith("refine.v1@")
    assert refine["scope"] == settings.refine_scope
    assert refine["min_severity"] == settings.refine_min_severity
    assert "critic_endpoint" in refine
    assert refine["critic_completion_params"] == {}
    assert run("glossary")["refine"] is None


def test_refine_runs_on_the_requested_model() -> None:
    default, other = Translator(), Translator()
    other.name = "other/model"
    pipeline = _pipeline(translator=default, chat_models={"other/model": other})
    result = pipeline.translate(_request(["refine"], model="other/model"))
    assert result.mode == "llm[refine]@other/model"
    assert result.model == "other/model"
    assert default.prompts == []
    assert default.refine_prompts == []
    assert len(other.refine_prompts) == 1
    assert result.refine is not None
    assert result.refine.refined == 1


def test_a_model_variant_on_the_critic_model_is_a_warning() -> None:
    same = Translator()
    same.name = "fake/critic"  # the critic's model, requested as `@fake/critic`
    pipeline = _pipeline(chat_models={"fake/critic": same})
    result = pipeline.translate(_request(["refine"], model="fake/critic"))
    assert REFINE_SAME_MODEL_WARNING.format(model="fake/critic") in result.warnings
