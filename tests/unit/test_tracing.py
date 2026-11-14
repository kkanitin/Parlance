import builtins
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from parlance.cli import app
from parlance.config import Settings, get_settings
from parlance.langfuse_tracer import LangfuseTracer, create_langfuse_tracer
from parlance.models import TranslationRequest
from parlance.pipeline.factory import build_pipeline
from parlance.tracing import NoopTracer, TracingConfigError, build_tracer
from tests.fakes import FakeLangfuseClient

ROOT = Path(__file__).resolve().parents[2]
GLOSSARY_CSV = ROOT / "data" / "glossary.csv"


def _settings(**kwargs: object) -> Settings:
    return Settings.model_validate({"embedder": "hashing"} | kwargs)


def test_no_keys_means_no_tracing() -> None:
    assert isinstance(build_tracer(_settings()), NoopTracer)


def test_blank_keys_count_as_unset() -> None:
    settings = _settings(LANGFUSE_PUBLIC_KEY=" ", LANGFUSE_SECRET_KEY="")
    assert settings.langfuse_public_key is None
    assert isinstance(build_tracer(settings), NoopTracer)


def test_keys_are_read_from_unprefixed_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf-test")
    monkeypatch.setenv("LANGFUSE_SECRET_KEY", "sk-lf-test")
    monkeypatch.setenv("LANGFUSE_HOST", "http://localhost:3000")
    settings = Settings()
    assert settings.langfuse_public_key == "pk-lf-test"
    assert settings.langfuse_host == "http://localhost:3000"
    assert "sk-lf-test" not in repr(settings)


def test_one_key_alone_is_a_configuration_error() -> None:
    with pytest.raises(TracingConfigError, match="LANGFUSE_SECRET_KEY is not set"):
        build_tracer(_settings(LANGFUSE_PUBLIC_KEY="pk-lf-test"))


def test_both_keys_select_the_langfuse_tracer(monkeypatch: pytest.MonkeyPatch) -> None:
    created: list[tuple[str, str, str | None, bool]] = []

    def fake_create(
        public_key: str, secret_key: str, host: str | None, *, content: bool
    ) -> LangfuseTracer:
        created.append((public_key, secret_key, host, content))
        return _tracer(FakeLangfuseClient())

    monkeypatch.setattr("parlance.langfuse_tracer.create_langfuse_tracer", fake_create)
    keys = {"LANGFUSE_PUBLIC_KEY": "pk", "LANGFUSE_SECRET_KEY": "sk"}
    tracer = build_tracer(_settings(**keys))
    assert isinstance(tracer, LangfuseTracer)
    build_tracer(_settings(**keys, trace_content=True))
    assert created == [("pk", "sk", None, False), ("pk", "sk", None, True)]


def test_missing_extra_fails_with_install_hint(monkeypatch: pytest.MonkeyPatch) -> None:
    real_import = builtins.__import__

    def no_langfuse(name: str, *args: Any, **kwargs: Any) -> Any:
        if name == "langfuse" or name.startswith("langfuse."):
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_langfuse)
    with pytest.raises(TracingConfigError, match="uv sync --extra langfuse"):
        create_langfuse_tracer("pk", "sk", None)


def test_cli_reports_tracing_misconfiguration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LANGFUSE_PUBLIC_KEY", "pk-lf-test")
    get_settings.cache_clear()
    args = ["translate", "--glossary-csv", str(GLOSSARY_CSV), "Hello."]  # fails before any call
    try:
        result = CliRunner().invoke(app, args)
    finally:
        get_settings.cache_clear()
    assert result.exit_code == 2
    assert "LANGFUSE_SECRET_KEY is not set" in result.output


def test_dry_run_is_not_traced(monkeypatch: pytest.MonkeyPatch) -> None:
    built: list[object] = []

    def fake_build(settings: Settings, *args: Any, tracer: object = None, **kwargs: Any) -> Any:
        built.append(tracer)
        return build_pipeline(settings, *args, tracer=tracer, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr("parlance.cli_common.build_pipeline", fake_build)
    args = ["translate", "--dry-run", "--glossary-csv", str(GLOSSARY_CSV), "Hello."]
    assert CliRunner().invoke(app, args).exit_code == 0
    [tracer] = built
    assert isinstance(tracer, NoopTracer)


def test_spans_nest_and_carry_attributes() -> None:
    client = FakeLangfuseClient()
    tracer = _tracer(client)
    with tracer.span("outer", mode="full") as outer:
        with tracer.span("inner"):
            pass
        outer.update(tokens=3)
    tracer.flush()
    first, second = client.observations
    assert (first.name, first.parent) == ("outer", None)
    assert first.kwargs["metadata"] == {"mode": "full"}
    assert first.kwargs["as_type"] == "span"
    assert first.updates == [{"metadata": {"tokens": 3}}]
    assert (second.name, second.parent) == ("inner", first)
    assert client.flushes == 1


def test_pipeline_sends_every_stage_to_langfuse() -> None:
    client = FakeLangfuseClient()
    pipeline = build_pipeline(_settings(), glossary_csv=GLOSSARY_CSV, tracer=_tracer(client))
    pipeline.prepare(_request())
    pipeline.flush_traces()
    assert [o.name for o in client.observations] == ["segment", "glossary_lookup", "build_prompt"]
    assert client.flushes == 1


def _tracer(client: FakeLangfuseClient) -> LangfuseTracer:
    return LangfuseTracer(client, client.propagate_attributes)


def _request() -> TranslationRequest:
    return TranslationRequest(text="Read your policy.", source_lang="en", target_lang="th")
