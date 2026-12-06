"""DeepL baseline (PAR-203): request shape, rate limits, quota, unsupported directions."""

import json
from pathlib import Path

import httpx
import pytest
from typer.testing import CliRunner

from parlance import cli
from parlance.config import Settings
from parlance.eval import cli as eval_cli
from parlance.eval.dataset import load_dataset
from parlance.eval.runner import RateLimitBackoff, run_eval
from parlance.eval.tables import summarize, summary_table
from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, Mode, TranslationRequest, Usage
from parlance.pipeline.factory import build_machine_translator, configured_machines
from parlance.pipeline.modes import machines_for, mode_variant
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.pipeline.runner import TranslationPipeline
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from parlance.translators.base import (
    SegmentTranslation,
    UnsupportedDirectionError,
    is_rate_limit,
)
from parlance.translators.deepl import (
    FREE_ENDPOINT,
    MAX_TEXTS_PER_REQUEST,
    PRO_ENDPOINT,
    DeepLError,
    DeepLTranslator,
)
from tests.fakes import FakeChatModel

ROOT = Path(__file__).resolve().parents[2]
SMOKE = ROOT / "tests" / "fixtures" / "smoke.jsonl"
PROMPTS = ROOT / "src" / "parlance" / "prompts"


def _translator(handler: httpx.MockTransport, key: str = "k123") -> DeepLTranslator:
    return DeepLTranslator(key, client=httpx.Client(transport=handler))


def _echo(seen: list[httpx.Request]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        texts = json.loads(request.content)["text"]
        return httpx.Response(200, json={"translations": [{"text": t.upper()} for t in texts]})

    return httpx.MockTransport(handler)


def test_sends_the_key_in_a_header_and_asks_for_the_target_locale() -> None:
    seen: list[httpx.Request] = []
    output = _translator(_echo(seen)).translate(["ผู้เอาประกันภัย", "two"], "th", "en", "en-US")
    assert output.texts == ["ผู้เอาประกันภัย", "TWO"]
    [request] = seen
    assert request.headers["Authorization"] == "DeepL-Auth-Key k123"  # a header (PAR-141) ...
    assert "k123" not in str(request.url)  # ... never the URL, which gets logged
    assert str(request.url) == PRO_ENDPOINT
    assert json.loads(request.content) == {
        "text": ["ผู้เอาประกันภัย", "two"],
        "source_lang": "TH",
        "target_lang": "EN-US",  # a bare EN target is not accepted
        "model_type": "quality_optimized",
    }
    assert output.model == "deepl/quality_optimized"
    assert output.usage.cost_usd == pytest.approx(18 * 25 / 1_000_000)
    assert output.usage.pricing == "configured"


def test_free_keys_use_the_free_endpoint() -> None:
    seen: list[httpx.Request] = []
    translator = _translator(_echo(seen), key="abc:fx")
    translator.translate(["hello"], "en", "th")
    assert str(seen[0].url) == FREE_ENDPOINT
    assert translator.endpoint == FREE_ENDPOINT


def test_batches_at_the_api_limit() -> None:
    seen: list[httpx.Request] = []
    segments = [f"s{n}" for n in range(MAX_TEXTS_PER_REQUEST + 3)]
    output = _translator(_echo(seen)).translate(segments, "en", "th")
    assert [len(json.loads(r.content)["text"]) for r in seen] == [MAX_TEXTS_PER_REQUEST, 3]
    assert output.texts == [s.upper() for s in segments]


@pytest.mark.parametrize(("status", "limited"), [(429, True), (456, False), (500, False)])
def test_errors_carry_their_status(status: int, limited: bool) -> None:
    translator = _translator(httpx.MockTransport(lambda _: httpx.Response(status, text="no")))
    with pytest.raises(DeepLError) as caught:
        translator.translate(["hello"], "en", "th")
    assert caught.value.status_code == status
    assert is_rate_limit(caught.value) is limited  # 456 (quota used up) is never retried
    if status == 456:
        assert "quota" in str(caught.value)


def test_missing_key_and_bad_model_type_are_clear_errors() -> None:
    with pytest.raises(DeepLError, match="PARLANCE_DEEPL_API_KEY"):
        DeepLTranslator(None)
    with pytest.raises(DeepLError, match="model_type"):
        DeepLTranslator("k", model_type="fastest")


def test_an_unsupported_direction_is_refused_before_any_call() -> None:
    seen: list[httpx.Request] = []
    translator = _translator(_echo(seen))
    assert translator.supports("en", "th")
    assert not translator.supports("en", "xx")
    with pytest.raises(UnsupportedDirectionError, match="en->xx"):
        translator.translate(["hello"], "en", "xx")
    assert seen == []


def test_settings_build_deepl_only_when_its_key_is_set() -> None:
    no_keys = {"deepl_api_key": "", "google_translate_api_key": ""}
    assert configured_machines(Settings.model_validate(no_keys)) == set()
    settings = Settings.model_validate(
        {**no_keys, "deepl_api_key": "abc:fx", "deepl_model_type": "latency_optimized"}
    )
    assert configured_machines(settings) == {"deepl"}
    translator = build_machine_translator(settings, "deepl")
    assert translator.name == "deepl/latency_optimized"
    assert machines_for([mode_variant(Mode.DEEPL), mode_variant(Mode.FULL)]) == {"deepl"}


class EnglishOnlyTranslator:
    """Translates into Thai only, like a machine translator without the reverse direction."""

    name = "fake/en-th-only"

    def translate(
        self,
        segments: list[str],
        source_lang: str,
        target_lang: str,
        target_locale: str | None = None,
    ) -> SegmentTranslation:
        if target_lang != "th":
            raise UnsupportedDirectionError(f"no {source_lang}->{target_lang}")
        return SegmentTranslation(texts=segments, model=self.name, usage=Usage())


def test_eval_reports_an_unsupported_direction_apart_from_errors(
    glossary_terms: list[GlossaryTerm],
) -> None:
    items = load_dataset(SMOKE)
    pipeline = TranslationPipeline(
        glossary=InMemoryGlossaryRepository(glossary_terms + reverse_terms(glossary_terms)),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS),
        chat_model=FakeChatModel(),
        machine_translators={"deepl": EnglishOnlyTranslator()},
    )
    results = run_eval(
        items,
        [Mode.DEEPL],
        pipeline.translate,
        glossary_terms,
        backoff=RateLimitBackoff(max_retries=0),
    )
    unsupported = [r for r in results if r.unsupported]
    assert unsupported
    assert all(r.pair != "en->th" and r.hypothesis is None for r in unsupported)
    rows = {row.pair: row for row in summarize(results)}
    for pair, row in rows.items():
        assert row.errors == 0
        assert (row.unsupported > 0) is (pair != "en->th")
    assert "unsupported)" in "\n".join(summary_table(list(rows.values())).rows[-1])


def test_pipeline_passes_an_unsupported_direction_through_unwrapped() -> None:
    pipeline = TranslationPipeline(
        glossary=InMemoryGlossaryRepository([]),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS),
        chat_model=FakeChatModel(),
        machine_translators={"deepl": EnglishOnlyTranslator()},
    )
    request = TranslationRequest(text="สวัสดี", source_lang="th", target_lang="en", mode="deepl")
    with pytest.raises(UnsupportedDirectionError):  # a RequestError: the API's 422
        pipeline.translate(request)


def test_eval_records_the_machine_translator_endpoint_host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings.model_validate({"embedder": "hashing", "deepl_api_key": "secret:fx"})
    monkeypatch.setattr(eval_cli, "get_settings", lambda: settings)
    monkeypatch.setattr(
        "parlance.pipeline.factory.DeepLTranslator",
        lambda *_, **__: _translator(_echo([]), key="secret:fx"),
    )
    args = ["eval", "--set", str(SMOKE), "--modes", "deepl", "--quiet", "--limit", "2"]
    args += ["--glossary-csv", str(ROOT / "data" / "glossary.csv"), "--out", str(tmp_path)]
    result = CliRunner().invoke(cli.app, args)
    assert result.exit_code == 0, result.output
    [run_dir] = tmp_path.iterdir()
    text = (run_dir / "manifest.json").read_text(encoding="utf-8")
    assert json.loads(text)["machine_translators"] == {
        "deepl": {"model": "deepl/quality_optimized", "endpoint": "https://api-free.deepl.com"}
    }
    assert "secret" not in text


@pytest.mark.parametrize(
    ("target_lang", "locale", "code"),
    [
        ("en", "en-US", "EN-US"),
        ("en", "en-GB", "EN-GB"),
        ("en", None, "EN-GB"),  # English's default locale
        ("en", "en-AU", "EN-GB"),
        ("th", "th-TH", "TH"),
    ],
)
def test_english_asks_for_the_variant_of_the_target_locale(
    target_lang: str, locale: str | None, code: str
) -> None:
    seen: list[httpx.Request] = []
    source = "en" if target_lang != "en" else "th"
    _translator(_echo(seen)).translate(["x"], source, target_lang, locale)
    assert json.loads(seen[0].content)["target_lang"] == code


class LocaleRecorder:
    name = "fake/locale"

    def __init__(self) -> None:
        self.locales: list[str | None] = []

    def translate(
        self,
        segments: list[str],
        source_lang: str,
        target_lang: str,
        target_locale: str | None = None,
    ) -> SegmentTranslation:
        self.locales.append(target_locale)
        return SegmentTranslation(texts=segments, model=self.name, usage=Usage())


@pytest.mark.parametrize(("locale", "passed"), [(None, "en-GB"), ("en-US", "en-US")])
def test_the_pipeline_passes_the_requests_target_locale(locale: str | None, passed: str) -> None:
    recorder = LocaleRecorder()
    pipeline = TranslationPipeline(
        glossary=InMemoryGlossaryRepository([]),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS),
        chat_model=FakeChatModel(),
        machine_translators={"deepl": recorder},
    )
    pipeline.translate(
        TranslationRequest(
            text="สวัสดี", source_lang="th", target_lang="en", target_locale=locale, mode="deepl"
        )
    )
    assert recorder.locales == [passed]
