"""The app's lifespan builds the pipeline at start-up and releases it at shutdown (PAR-142).

`TestClient(app)` without `with` skips the lifespan (how every other API test runs);
these tests use `with TestClient(app)` and override `get_pipeline`, which the lifespan
resolves through `app.dependency_overrides`.
"""

import logging
from collections.abc import Iterator
from functools import lru_cache
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from parlance.api import app as app_module
from parlance.api.app import app, get_pipeline
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.pipeline.prompt_builder import PromptBuilder
from parlance.pipeline.runner import TranslationPipeline
from parlance.tracing import TracingConfigError
from parlance.translation_memory.repository import EmptyTranslationMemoryRepository
from tests.fakes import FakeChatModel

PROMPTS_DIR = Path(__file__).resolve().parents[2] / "src" / "parlance" / "prompts"


class _SpyPipeline(TranslationPipeline):
    flushed = 0

    def flush_traces(self) -> None:
        self.flushed += 1


class _FakeEngine:
    disposed = 0

    def dispose(self) -> None:
        self.disposed += 1


@pytest.fixture(autouse=True)
def _clear_overrides() -> Iterator[None]:
    yield
    app.dependency_overrides.clear()


def _spy() -> _SpyPipeline:
    return _SpyPipeline(
        glossary=InMemoryGlossaryRepository([]),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=FakeChatModel(),
    )


def _engine_factory(monkeypatch: pytest.MonkeyPatch) -> tuple[_FakeEngine, object]:
    engine = _FakeEngine()

    @lru_cache
    def get_engine() -> _FakeEngine:
        return engine

    monkeypatch.setattr(app_module, "get_engine", get_engine)
    return engine, get_engine


def test_start_up_builds_the_pipeline_and_shutdown_flushes_and_disposes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pipeline = _spy()
    built: list[TranslationPipeline] = []

    def build() -> TranslationPipeline:
        built.append(pipeline)
        return pipeline

    app.dependency_overrides[get_pipeline] = build
    engine, get_engine = _engine_factory(monkeypatch)

    with TestClient(app) as client:
        assert built == [pipeline]  # built before the first request
        get_engine()  # type: ignore[operator]  # a request used the database
        assert client.get("/health").status_code == 200
        assert pipeline.flushed == 0

    assert pipeline.flushed == 1
    assert engine.disposed == 1


def test_shutdown_creates_no_engine_just_to_dispose_it(monkeypatch: pytest.MonkeyPatch) -> None:
    app.dependency_overrides[get_pipeline] = _spy
    engine, get_engine = _engine_factory(monkeypatch)

    with TestClient(app):
        pass

    assert get_engine.cache_info().currsize == 0  # type: ignore[attr-defined]
    assert engine.disposed == 0


def test_a_configuration_error_stops_start_up(caplog: pytest.LogCaptureFixture) -> None:
    def build() -> TranslationPipeline:
        raise TracingConfigError("Langfuse tracing needs both keys; LANGFUSE_SECRET_KEY is not set")

    app.dependency_overrides[get_pipeline] = build

    with pytest.raises(TracingConfigError), caplog.at_level(logging.ERROR), TestClient(app):
        pass  # pragma: no cover - start-up fails first

    assert "Parlance could not start: TracingConfigError" in caplog.text
    assert "LANGFUSE_SECRET_KEY is not set" in caplog.text
