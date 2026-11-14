"""Local LLM endpoints: settings reach LiteLLM, and manifests describe the endpoint."""

import json
from pathlib import Path
from typing import Any

import httpx
import litellm
import pytest
from typer.testing import CliRunner

from parlance import cli
from parlance.config import Settings
from parlance.eval import cli as eval_cli
from parlance.models import Mode, TranslationRequest
from parlance.pipeline.factory import build_pipeline
from parlance.translators.local import (
    describe_local_model,
    endpoint_host,
    is_local_model,
    model_endpoint,
    provider,
)
from tests.fakes import FakeChatModel

ROOT = Path(__file__).resolve().parents[2]
GLOSSARY_CSV = ROOT / "data" / "glossary.csv"


class _FakeResponse:
    def __init__(self, text: str) -> None:
        message = type("Message", (), {"content": text})()
        self.choices = [type("Choice", (), {"message": message})()]
        self.usage = type("Usage", (), {"prompt_tokens": 7, "completion_tokens": 3})()
        self.model = None


def _settings(**kwargs: object) -> Settings:
    # model_validate skips env and .env, so a developer's settings cannot leak in.
    return Settings.model_validate({"embedder": "hashing"} | kwargs)


def _capture_completion(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    def fake_completion(**kwargs: Any) -> _FakeResponse:
        calls.append(kwargs)
        return _FakeResponse("[1] ผู้เอาประกันภัย")

    monkeypatch.setattr(litellm, "completion", fake_completion)
    return calls


def test_api_base_from_settings_reaches_litellm(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _capture_completion(monkeypatch)
    settings = _settings(
        llm_model="ollama_chat/qwen3:8b",
        llm_api_base="http://localhost:11434",
        llm_timeout_seconds=300,
        llm_num_retries=0,
    )
    pipeline = build_pipeline(settings, glossary_csv=GLOSSARY_CSV)
    request = TranslationRequest(
        text="insured", source_lang="en", target_lang="th", mode=Mode.PLAIN
    )

    result = pipeline.translate(request)

    [call] = calls
    assert call["model"] == "ollama_chat/qwen3:8b"
    assert call["api_base"] == "http://localhost:11434"
    assert call["timeout"] == 300
    assert call["num_retries"] == 0
    assert result.text == "ผู้เอาประกันภัย"
    assert result.model == "ollama_chat/qwen3:8b"


def test_no_api_base_is_sent_for_a_cloud_model(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _capture_completion(monkeypatch)
    pipeline = build_pipeline(_settings(), glossary_csv=GLOSSARY_CSV)
    pipeline.translate(
        TranslationRequest(text="insured", source_lang="en", target_lang="th", mode=Mode.PLAIN)
    )
    assert "api_base" not in calls[0]


@pytest.mark.parametrize(
    ("api_base", "expected"),
    [
        (None, None),
        ("", None),
        ("http://localhost:11434", "http://localhost:11434"),
        ("http://localhost:8000/v1", "http://localhost:8000"),
        ("https://user:secret@gpu.internal:8443/v1?key=x", "https://gpu.internal:8443"),
        ("http://[::1]:8000/v1", "http://[::1]:8000"),
        ("not a url", None),
    ],
)
def test_endpoint_host_keeps_scheme_host_and_port_only(
    api_base: str | None, expected: str | None
) -> None:
    assert endpoint_host(api_base) == expected


def test_local_providers() -> None:
    assert provider("ollama_chat/qwen3:8b") == "ollama_chat"
    assert provider("gpt-4o") == ""
    assert is_local_model("ollama_chat/qwen3:8b")
    assert is_local_model("hosted_vllm/Qwen/Qwen3-8B")
    assert not is_local_model("anthropic/claude-sonnet-5-5")
    assert not is_local_model("openai/gpt-4o")


def _ollama(handler_status: int = 200) -> httpx.Client:
    tags = {
        "models": [
            {
                "name": "qwen3:8b",
                "model": "qwen3:8b",
                "digest": "500a1f067a9f",
                "details": {
                    "format": "gguf",
                    "parameter_size": "8.2B",
                    "quantization_level": "Q4_K_M",
                },
            },
            {"name": "llama3.1:latest", "model": "llama3.1:latest", "digest": "46e0c10c039e"},
        ]
    }

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/tags"
        return httpx.Response(handler_status, json=tags)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_describe_ollama_model_reports_digest_and_quantization() -> None:
    details = describe_local_model("ollama_chat/qwen3:8b", None, client=_ollama())
    assert details == {
        "name": "qwen3:8b",
        "digest": "500a1f067a9f",
        "quantization_level": "Q4_K_M",
        "parameter_size": "8.2B",
        "format": "gguf",
    }


def test_describe_ollama_model_matches_the_implicit_latest_tag() -> None:
    details = describe_local_model("ollama/llama3.1", "http://localhost:11434", client=_ollama())
    assert details is not None
    assert details["digest"] == "46e0c10c039e"


def test_describe_is_none_when_unknown_unreachable_or_not_ollama() -> None:
    assert describe_local_model("ollama_chat/missing", None, client=_ollama()) is None
    assert describe_local_model("ollama_chat/qwen3:8b", None, client=_ollama(500)) is None
    assert describe_local_model("anthropic/claude-sonnet-5-5", None, client=_ollama()) is None


SMOKE = ROOT / "tests" / "fixtures" / "smoke.jsonl"


def _run_eval_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, settings: Settings
) -> tuple[dict[str, Any], str]:
    monkeypatch.setattr(eval_cli, "get_settings", lambda: settings)
    monkeypatch.setattr("parlance.pipeline.factory.LiteLLMChatModel", lambda **_: FakeChatModel())
    monkeypatch.setattr(eval_cli, "describe_local_model", lambda *_: {"digest": "500a1f067a9f"})
    args = ["eval", "--set", str(SMOKE), "--modes", "plain", "--glossary-csv", str(GLOSSARY_CSV)]
    result = CliRunner().invoke(cli.app, [*args, "--out", str(tmp_path), "--limit", "1"])
    assert result.exit_code == 0, result.output
    [run_dir] = tmp_path.iterdir()
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    return manifest, (run_dir / "summary.md").read_text(encoding="utf-8")


def test_manifest_of_a_local_run_records_the_endpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings(
        llm_model="ollama_chat/qwen3:8b", llm_api_base="http://user:pw@localhost:11434/"
    )
    manifest, summary = _run_eval_cli(tmp_path, monkeypatch, settings)
    assert manifest["llm_endpoint"] == "http://localhost:11434"
    assert manifest["llm_model_details"] == {"digest": "500a1f067a9f"}
    assert "at `http://localhost:11434`" in summary
    assert "pw@" not in json.dumps(manifest)


def test_manifest_of_a_cloud_run_has_no_endpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    manifest, summary = _run_eval_cli(tmp_path, monkeypatch, _settings())
    assert manifest["llm_endpoint"] is None
    assert " at `" not in summary


def test_model_endpoint_defaults_for_ollama_only() -> None:
    assert model_endpoint("ollama_chat/qwen3:8b", None) == "http://localhost:11434"
    assert model_endpoint("ollama_chat/qwen3:8b", "http://gpu:11434/") == "http://gpu:11434"
    assert model_endpoint("hosted_vllm/Qwen/Qwen3-8B", "http://localhost:8000/v1") == (
        "http://localhost:8000"
    )
    assert model_endpoint("anthropic/claude-sonnet-5-5", None) is None


def test_ollama_variant_without_a_base_records_the_default_endpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _settings()
    monkeypatch.setattr(eval_cli, "get_settings", lambda: settings)
    monkeypatch.setattr("parlance.pipeline.factory.LiteLLMChatModel", lambda **_: FakeChatModel())
    monkeypatch.setattr(eval_cli, "describe_local_model", lambda *_: None)
    args = ["eval", "--set", str(SMOKE), "--modes", "plain", "--models", "ollama_chat/qwen3:8b"]
    args += ["--glossary-csv", str(GLOSSARY_CSV), "--out", str(tmp_path), "--limit", "1"]
    result = CliRunner().invoke(cli.app, args)
    assert result.exit_code == 0, result.output
    [run_dir] = tmp_path.iterdir()
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["llm_endpoint"] is None
    assert manifest["llm_models"]["ollama_chat/qwen3:8b"]["endpoint"] == "http://localhost:11434"
    assert manifest["llm_models"]["anthropic/claude-sonnet-5-5"]["endpoint"] is None


def test_completion_params_reach_litellm_for_the_named_model_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _capture_completion(monkeypatch)
    local = "ollama_chat/qwen3:8b"
    settings = _settings(llm_models=[local], llm_completion_params={local: {"think": False}})
    pipeline = build_pipeline(settings, glossary_csv=GLOSSARY_CSV)

    for model in (local, None):  # None = the default (cloud) model
        pipeline.translate(
            TranslationRequest(
                text="insured", source_lang="en", target_lang="th", mode=Mode.PLAIN, model=model
            )
        )

    local_call, cloud_call = calls
    assert local_call["model"] == local
    assert local_call["think"] is False
    assert cloud_call["model"] == "anthropic/claude-sonnet-5-5"
    assert "think" not in cloud_call


@pytest.mark.parametrize("key", ["temperature", "api_base", "messages", "model", "drop_params"])
def test_completion_params_refuse_keys_parlance_sets(key: str) -> None:
    with pytest.raises(ValueError, match=key):
        _settings(llm_completion_params={"ollama_chat/qwen3:8b": {key: 1}})


def test_manifest_records_completion_params_per_model(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    local = "ollama_chat/qwen3:8b"
    settings = _settings(llm_model=local, llm_completion_params={local: {"think": False}})
    manifest, _ = _run_eval_cli(tmp_path, monkeypatch, settings)
    assert manifest["llm_models"][local]["completion_params"] == {"think": False}
