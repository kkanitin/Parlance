"""The deploy files keep their promises (PAR-116): pinned, torch-free, non-root image; the
app starts only after migrations; the local-model override sends nothing to a cloud model.

Offline: reads the files only. CI builds the image itself (`.github/workflows/ci.yml`).
"""

import re
from typing import Any

import yaml

from parlance.config import PROJECT_ROOT

DOCKERFILE = (PROJECT_ROOT / "Dockerfile").read_text(encoding="utf-8")
DIGEST = re.compile(r"@sha256:[0-9a-f]{64}\b")


def compose(name: str) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load((PROJECT_ROOT / name).read_text(encoding="utf-8"))
    return data


def instructions(keyword: str) -> list[str]:
    return [
        line.split(maxsplit=1)[1]
        for line in DOCKERFILE.splitlines()
        if line.upper().startswith(f"{keyword} ")
    ]


def test_base_images_are_pinned_by_digest() -> None:
    images = instructions("FROM")
    assert images
    for image in images:
        assert DIGEST.search(image), image


def test_image_installs_the_torch_free_core_only() -> None:
    syncs = [line for line in instructions("RUN") if "uv sync" in line]
    assert syncs
    for sync in syncs:
        assert "--frozen" in sync
        assert "--no-dev" in sync
        # The one optional extra is `otel` (PAR-216), light and off unless PARLANCE_OTEL is set.
        assert "--extra" not in sync.replace("${PARLANCE_OTEL:+--extra otel}", "")
        assert "--all-extras" not in sync
    assert 'ARG PARLANCE_OTEL=""' in DOCKERFILE


def test_image_runs_as_a_non_root_user() -> None:
    users = instructions("USER")
    assert users
    assert users[-1].strip() not in {"root", "0"}


def test_dockerignore_keeps_secrets_out_of_the_image() -> None:
    ignored = (PROJECT_ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert ".env" in ignored


def test_app_starts_after_migrations_and_has_a_healthcheck() -> None:
    services = compose("docker-compose.yml")["services"]
    app = services["app"]
    assert app["depends_on"]["migrate"]["condition"] == "service_completed_successfully"
    assert "/health" in " ".join(app["healthcheck"]["test"])
    assert services["migrate"]["command"] == ["alembic", "upgrade", "head"]
    # The app and the migration run the same image, so an upgrade migrates first.
    assert services["migrate"]["image"] == app["image"]


def test_compose_passes_the_database_as_parts_not_a_url() -> None:
    text = (PROJECT_ROOT / "docker-compose.yml").read_text(encoding="utf-8")
    assert not re.search(r"://[^\s/@]+:[^\s@]+@", text)  # no user:password@ in any URL
    services = compose("docker-compose.yml")["services"]
    for name in ("migrate", "app"):
        environment = services[name]["environment"]
        assert environment["PARLANCE_DATABASE_HOST"] == "postgres", name
        assert "PARLANCE_DATABASE_URL" not in environment, name


def test_the_app_container_never_takes_the_hosts_tracing_endpoint() -> None:
    # .env's OTEL endpoint is localhost for host commands; passed to the core image it
    # would stop the app at start-up (no otel extra) and restart it in a loop.
    environment = compose("docker-compose.yml")["services"]["app"]["environment"]
    assert environment["OTEL_EXPORTER_OTLP_ENDPOINT"] == (
        "${PARLANCE_DOCKER_OTLP_ENDPOINT:-${PARLANCE_OTEL:+http://jaeger:4318}}"
    )
    assert environment["OTEL_EXPORTER_OTLP_TRACES_ENDPOINT"] == ""


def test_app_is_published_on_loopback_by_default() -> None:
    services = compose("docker-compose.yml")["services"]
    for name in ("app", "postgres"):
        for port in services[name]["ports"]:
            assert port.startswith("${"), (name, port)
            assert ":-127.0.0.1}" in port, (name, port)


def test_local_model_override_keeps_text_in_the_network() -> None:
    override = compose("docker-compose.local-llm.yml")["services"]
    environment = override["app"]["environment"]
    assert environment["PARLANCE_LLM_MODEL"].startswith("ollama_chat/")
    assert environment["PARLANCE_LLM_API_BASE"] == "http://ollama:11434"
    for blank in (
        "PARLANCE_JUDGE_MODEL",
        "PARLANCE_NATURALIZE_MEANING_MODEL",
        "LANGFUSE_PUBLIC_KEY",
        "LANGFUSE_SECRET_KEY",
        "PARLANCE_GOOGLE_TRANSLATE_API_KEY",
        "ANTHROPIC_API_KEY",
        "OPENAI_API_KEY",
    ):
        assert environment[blank] == "", blank
    assert environment["PARLANCE_LLM_MODELS"] == "[]"
    assert environment["PARLANCE_LLM_API_BASES"] == "{}"
    assert "ports" not in override["ollama"]
    assert DIGEST.search(override["ollama"]["image"])
