"""Application settings loaded from environment / `.env` (see `.env.example`)."""

from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]

# `litellm.completion` arguments `LiteLLMChatModel` sets itself; `llm_completion_params`
# may not override them (the call would fail with a duplicate keyword argument).
RESERVED_COMPLETION_PARAMS = frozenset(
    {"model", "messages", "temperature", "timeout", "num_retries", "api_base", "drop_params"}
)


class Settings(BaseSettings):
    """All runtime configuration. Env vars are prefixed with ``PARLANCE_``."""

    model_config = SettingsConfigDict(env_prefix="PARLANCE_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://parlance:parlance@localhost:5432/parlance"

    llm_model: str = "anthropic/claude-sonnet-5-5"
    llm_temperature: float = 0.0
    llm_timeout_seconds: float = 60.0
    llm_num_retries: int = 2
    llm_api_base: str | None = None  # endpoint of `llm_model` only
    # More models a request (API) or variant (eval, `full@<model>`) may name, besides
    # `llm_model`. JSON in the environment: PARLANCE_LLM_MODELS='["ollama_chat/qwen3:8b"]'.
    llm_models: list[str] = Field(default_factory=list)
    # Endpoint per model, e.g. PARLANCE_LLM_API_BASES='{"hosted_vllm/Qwen/Qwen3-8B":
    # "http://localhost:8000/v1"}'. A model listed here may also be named by requests.
    llm_api_bases: dict[str, str] = Field(default_factory=dict)
    # USD per 1,000 tokens for models LiteLLM has no price for (local servers), e.g.
    # your GPU's hourly cost divided by its token throughput. Unset = "not priced".
    llm_usd_per_1k_input_tokens: float | None = Field(default=None, ge=0.0)
    llm_usd_per_1k_output_tokens: float | None = Field(default=None, ge=0.0)
    # Extra `litellm.completion` arguments per model, e.g. to turn off a local reasoning
    # model's thinking: PARLANCE_LLM_COMPLETION_PARAMS='{"ollama_chat/qwen3:8b":
    # {"think": false}}'. Only the named model gets them; recorded in eval manifests.
    llm_completion_params: dict[str, dict[str, Any]] = Field(default_factory=dict)

    @field_validator("llm_completion_params")
    @classmethod
    def _no_reserved_completion_params(
        cls, value: dict[str, dict[str, Any]]
    ) -> dict[str, dict[str, Any]]:
        for model, params in value.items():
            reserved = sorted(RESERVED_COMPLETION_PARAMS & params.keys())
            if reserved:
                raise ValueError(
                    f"llm_completion_params for {model!r} sets {', '.join(reserved)}, "
                    "which Parlance sets itself; use the matching PARLANCE_LLM_* setting"
                )
        return value

    def completion_params_for(self, model: str) -> dict[str, Any]:
        """Extra `litellm.completion` arguments for ``model`` (empty if none)."""
        return dict(self.llm_completion_params.get(model, {}))

    def api_base_for(self, model: str) -> str | None:
        """Endpoint for ``model``: its `llm_api_bases` entry, else `llm_api_base` when
        ``model`` is the default. Never the default's endpoint for another model, so a
        mixed run cannot send a cloud model to a local server or the reverse."""
        if model in self.llm_api_bases:
            return self.llm_api_bases[model]
        return self.llm_api_base if model == self.llm_model else None

    @property
    def configured_models(self) -> list[str]:
        """`llm_model` first, then every other model a request may name."""
        names = [self.llm_model, *self.llm_models, *self.llm_api_bases]
        return list(dict.fromkeys(names))

    google_translate_api_key: str | None = None

    # Translation memory. "hashing" is a torch-free character-trigram embedder (a
    # fuzzy-match stand-in); "bge-m3" gives semantic vectors and needs the `embed` extra.
    embedder: Literal["hashing", "bge-m3"] = "hashing"
    memory_min_score: float = Field(default=0.5, ge=0.0, le=1.0)  # drop weaker matches
    memory_limit: int = Field(default=3, ge=0)  # examples per prompt (0 disables retrieval)

    # Document translation (`parlance translate-document`, `POST /translate/document`).
    document_max_mb: float = Field(default=20.0, gt=0)  # upload size limit
    document_max_pages: int = Field(default=200, ge=1)  # PDF pages
    document_max_blocks: int = Field(default=5000, ge=1)  # paragraphs and cells to translate
    document_concurrency: int = Field(default=4, ge=1)  # blocks translated at once
    document_max_image_megapixels: float = Field(default=50.0, gt=0)  # image uploads

    # OCR for scanned PDF pages and images (`uv sync --extra ocr`); "off" refuses them.
    ocr: Literal["rapidocr", "off"] = "rapidocr"
    ocr_models_dir: Path | None = None  # model files for offline use; None = download
    ocr_dpi: int = Field(default=300, ge=72, le=600)  # scanned PDF pages are rendered at this

    # Langfuse tracing (`uv sync --extra langfuse`). Unprefixed, as the Langfuse SDK names
    # them; read from the environment or `.env`. Tracing is on only when both keys are set.
    langfuse_public_key: str | None = Field(
        default=None, validation_alias="LANGFUSE_PUBLIC_KEY", repr=False
    )
    langfuse_secret_key: str | None = Field(
        default=None, validation_alias="LANGFUSE_SECRET_KEY", repr=False
    )
    # Langfuse server, e.g. a self-hosted one; None = Langfuse Cloud (EU).
    langfuse_host: str | None = Field(
        default=None, validation_alias=AliasChoices("LANGFUSE_HOST", "LANGFUSE_BASE_URL")
    )

    # Off by default: traces carry metadata only (counts, tokens, cost). True also sends
    # source text, prompts, outputs and provider error messages (personal and health data).
    trace_content: bool = False

    @field_validator("langfuse_public_key", "langfuse_secret_key", "langfuse_host")
    @classmethod
    def _blank_is_unset(cls, value: str | None) -> str | None:
        return value.strip() or None if value is not None else None

    prompts_dir: Path = PROJECT_ROOT / "prompts"
    runs_dir: Path = PROJECT_ROOT / "runs"
    # Committed eval runs (results write-ups); the eval results page lists these and runs_dir.
    results_dir: Path = PROJECT_ROOT / "docs" / "results"


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings (cached)."""
    return Settings()
