"""Application settings loaded from environment / `.env` (see `.env.example`)."""

from functools import lru_cache
from importlib.resources import files
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Any, Literal

from pydantic import (
    AliasChoices,
    Field,
    SecretStr,
    ValidationInfo,
    field_validator,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL

# The repository root in a checkout (editable install). Only checkout tooling uses it
# (tests, dataset and docs commands); an installed wheel has no repository around it.
PROJECT_ROOT = Path(__file__).resolve().parents[2]
# Prompt templates shipped inside the package (PAR-145).
PACKAGED_PROMPTS: Traversable = files("parlance") / "prompts"

# `litellm.completion` arguments `LiteLLMChatModel` sets itself; `llm_completion_params`
# may not override them (the call would fail with a duplicate keyword argument).
RESERVED_COMPLETION_PARAMS = frozenset(
    {"model", "messages", "temperature", "timeout", "num_retries", "api_base", "drop_params"}
)

# Translation scoring defaults (PAR-189, ADR 0014). Fixed, never tuned.
# Reviewed against reviewer ratings and kept (PAR-210, 2026-12-19): no alternative ranked
# the 15 reviewer-graded en->th segments clearly better (rho 0.61 for these weights; none
# gained >= 0.15 with an interval above 0). See
# docs/results/2026-12-19-weight-review-oic-v0.3/README.md.
DEFAULT_SCORING_WEIGHTS = {"mqm": 0.5, "terminology": 0.3, "metric": 0.2}
DEFAULT_MQM_SEVERITY_WEIGHTS = {"minor": 1.0, "major": 5.0, "critical": 25.0}
DEFAULT_TERMINOLOGY_WEIGHTS = {"adherence": 0.7, "consistency": 0.3}
WEIGHT_KEYS = {
    "scoring_weights": frozenset(DEFAULT_SCORING_WEIGHTS),
    "mqm_severity_weights": frozenset(DEFAULT_MQM_SEVERITY_WEIGHTS),
    "scoring_terminology_weights": frozenset(DEFAULT_TERMINOLOGY_WEIGHTS),
}


class Settings(BaseSettings):
    """All runtime configuration. Env vars are prefixed with ``PARLANCE_``."""

    model_config = SettingsConfigDict(env_prefix="PARLANCE_", env_file=".env", extra="ignore")

    # Secrets are `SecretStr` (PAR-141): they show as '**********' in repr(), str() and
    # model_dump(). Read one with `.get_secret_value()` only where it is used.
    # The URL is secret too: it carries the database password.
    database_url: SecretStr = SecretStr(
        "postgresql+psycopg://parlance:parlance@localhost:5432/parlance"
    )
    # Or give the parts (docker-compose.yml does): when `database_host` is set, they build
    # `database_url` and replace it, with the password URL-escaped.
    database_host: str | None = None
    database_port: int = 5432
    database_user: str = "parlance"
    database_password: SecretStr = SecretStr("parlance")
    database_name: str = "parlance"
    # Seconds libpq waits per address for a connection (PAR-149). Unset, an unreachable
    # database blocked a request for minutes; libpq treats anything below 2 as 2.
    database_connect_timeout_seconds: int = Field(default=3, ge=2)

    @model_validator(mode="after")
    def _database_url_from_parts(self) -> "Settings":
        if self.database_host:
            url = URL.create(
                "postgresql+psycopg",
                username=self.database_user,
                password=self.database_password.get_secret_value(),
                host=self.database_host,
                port=self.database_port,
                database=self.database_name,
            )
            self.database_url = SecretStr(url.render_as_string(hide_password=False))
        return self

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

    google_translate_api_key: SecretStr | None = None  # blank = unset
    # DeepL API baseline (PAR-203). A key ending in ":fx" uses the free endpoint. The price
    # is DeepL API Pro's per-character usage price (the monthly base fee is left out);
    # check https://www.deepl.com/pro-api before quoting costs.
    deepl_api_key: SecretStr | None = None  # blank = unset
    deepl_model_type: Literal["latency_optimized", "quality_optimized"] = "quality_optimized"
    deepl_usd_per_million_characters: float = Field(default=25.0, ge=0)

    # Translation memory. "hashing" is a torch-free character-trigram embedder (a
    # fuzzy-match stand-in); "bge-m3" gives semantic vectors and needs the `embed` extra.
    embedder: Literal["hashing", "bge-m3"] = "hashing"
    memory_min_score: float = Field(default=0.5, ge=0.0, le=1.0)  # drop weaker matches
    memory_limit: int = Field(default=3, ge=0)  # examples per prompt (0 disables retrieval)

    # Translation methods that can be turned off (PAR-246). Off = hidden in the UI, 404 from
    # its routes and refused by its CLI command; text translation is always on.
    document_translation_enabled: bool = False
    media_translation_enabled: bool = False  # audio and video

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

    # Reference-free quality estimate per segment (PAR-65): an LLM judge rates each
    # translation in one extra call. Off by default (no call, no cost). judge_model None =
    # llm_model; a different model avoids a model grading its own output.
    quality_estimate: bool = False
    judge_model: str | None = None
    # MQM critic for the optional refine pass (PAR-154): annotates the draft's errors.
    # A different model from the default `llm_model`, so by default the translator does not
    # critique its own draft (setting both to one model, or a `@model` variant, still can).
    critic_model: str = "anthropic/claude-opus-5-5"
    # The naturalize meaning check (PAR-237): the model that checks each accepted rewrite
    # against its source. None = the request's own translator model. Opus by default: on
    # PAR-221's rewrites it caught every meaning change read by hand with fewer false flags
    # than Sonnet (docs/results/2026-12-20-naturalize-meaning-check-oic-v0.3/).
    naturalize_meaning_model: str | None = "anthropic/claude-opus-5-5"
    # Which segments a `refine` request reviews when it names none: "all", or
    # "needs_review" (those the needs-review flag marks on the draft; without the quality
    # estimate nearly every segment is flagged, so that refines nearly everything).
    refine_scope: Literal["all", "needs_review"] = "all"  # `models.RefineScope`
    # Annotations below this severity are not sent to refine ("major" skips minor ones).
    refine_min_severity: Literal["minor", "major", "critical"] = "minor"  # `models.MqmSeverity`
    # With the `window` feature (PAR-173): how many neighbouring blocks or items before and
    # after are shown, and how many of the model's own previous translations.
    window_size: int = Field(default=2, ge=1)
    # The document-ordered translate template (PAR-208): "v2", or "v3" (v2 plus the tuning
    # round 3 rules). Used by `stable_prefix` and every document-context feature.
    document_template_version: Literal["v2", "v3"] = "v2"
    # PAR-175: mark each system message as a prompt-cache breakpoint (Anthropic models
    # only). translate.v2's stable document prefix is 617-665 tokens on the public test
    # sets, over the 512-token minimum; translate.v1's is far under it and never caches.
    # On since PAR-177 measured 19-34% lower cost per segment with no quality change.
    prompt_cache: bool = True
    # A segment whose confidence is below this needs review (PAR-66); a request may
    # name its own. Hard rules (missed term, forbidden variant...) always flag.
    review_threshold: float = Field(default=0.7, ge=0.0, le=1.0)

    # Translation scoring (PAR-188, ADR 0014). Fixed defaults: nothing here is tuned. The
    # overall score weighs the layers that ran (a missing layer's weight is spread over the
    # others in proportion); any failed critical gate caps it at `scoring_critical_cap`.
    scoring_weights: dict[str, float] = Field(default_factory=lambda: dict(DEFAULT_SCORING_WEIGHTS))
    scoring_critical_cap: float = Field(default=0.0, ge=0.0, le=100.0)
    # MQM penalty points per annotation severity (MQM = 100 - penalty x 100 / target words).
    mqm_severity_weights: dict[str, float] = Field(
        default_factory=lambda: dict(DEFAULT_MQM_SEVERITY_WEIGHTS)
    )
    # The terminology layer: glossary adherence and consistency across the document.
    scoring_terminology_weights: dict[str, float] = Field(
        default_factory=lambda: dict(DEFAULT_TERMINOLOGY_WEIGHTS)
    )
    # The metric layer (PAR-193): COMET with a reference, COMET-QE without one, when the
    # `comet` extra is installed and this is on (it downloads and runs the models, on CPU).
    # Not CometKiwi: non-commercial licence (PAR-65). chrF needs neither.
    scoring_comet: bool = True
    scoring_comet_model: str = "Unbabel/wmt22-comet-da"
    scoring_comet_qe_model: str = "Unbabel/wmt20-comet-qe-da"

    @field_validator("scoring_weights", "mqm_severity_weights", "scoring_terminology_weights")
    @classmethod
    def _fixed_weight_keys(cls, value: dict[str, float], info: ValidationInfo) -> dict[str, float]:
        expected = WEIGHT_KEYS[info.field_name or ""]
        if set(value) != expected:
            raise ValueError(f"{info.field_name} needs exactly the keys {sorted(expected)}")
        if any(weight < 0 for weight in value.values()) or sum(value.values()) <= 0:
            raise ValueError(f"{info.field_name}: weights must be >= 0 with a positive sum")
        return value

    # Langfuse tracing (`uv sync --extra langfuse`). Unprefixed, as the Langfuse SDK names
    # them; read from the environment or `.env`. Tracing is on only when both keys are set.
    langfuse_public_key: str | None = Field(
        default=None, validation_alias="LANGFUSE_PUBLIC_KEY", repr=False
    )
    langfuse_secret_key: SecretStr | None = Field(
        default=None, validation_alias="LANGFUSE_SECRET_KEY"
    )
    # Langfuse server, e.g. a self-hosted one; None = Langfuse Cloud (EU).
    langfuse_host: str | None = Field(
        default=None, validation_alias=AliasChoices("LANGFUSE_HOST", "LANGFUSE_BASE_URL")
    )

    # Off by default: traces carry metadata only (counts, tokens, cost). True also sends
    # source text, prompts, outputs and provider error messages (personal and health data)
    # to Langfuse. OpenTelemetry tracing never sends text, whatever this says.
    trace_content: bool = False

    # OpenTelemetry tracing to an OTLP/HTTP backend such as Jaeger (PAR-216, `uv sync
    # --extra otel`). The standard unprefixed variables, read from the environment or
    # `.env`; tracing is on only when an endpoint is set and OTEL_SDK_DISABLED is not true.
    # The base endpoint gets `/v1/traces` appended, the traces endpoint is used as is.
    otel_exporter_otlp_endpoint: str | None = Field(
        default=None, validation_alias="OTEL_EXPORTER_OTLP_ENDPOINT"
    )
    otel_exporter_otlp_traces_endpoint: str | None = Field(
        default=None, validation_alias="OTEL_EXPORTER_OTLP_TRACES_ENDPOINT"
    )
    otel_service_name: str = Field(default="parlance", validation_alias="OTEL_SERVICE_NAME")
    otel_sdk_disabled: bool = Field(default=False, validation_alias="OTEL_SDK_DISABLED")

    @property
    def otel_traces_endpoint(self) -> str | None:
        """Where OpenTelemetry spans go; None when OpenTelemetry tracing is off."""
        if self.otel_sdk_disabled:
            return None
        if self.otel_exporter_otlp_traces_endpoint:
            return self.otel_exporter_otlp_traces_endpoint
        if self.otel_exporter_otlp_endpoint:
            return self.otel_exporter_otlp_endpoint.rstrip("/") + "/v1/traces"
        return None

    # Before validation, so a blank secret becomes None rather than an empty SecretStr
    # (`.env.example` ships PARLANCE_GOOGLE_TRANSLATE_API_KEY= empty).
    @field_validator(
        "google_translate_api_key",
        "deepl_api_key",
        "langfuse_public_key",
        "langfuse_secret_key",
        "langfuse_host",
        "otel_exporter_otlp_endpoint",
        "otel_exporter_otlp_traces_endpoint",
        "naturalize_meaning_model",
        mode="before",
    )
    @classmethod
    def _blank_is_unset(cls, value: object) -> object:
        return value.strip() or None if isinstance(value, str) else value

    # Speech-to-text for audio/video (`uv sync --extra audio`, PAR-90). Model per source
    # language, overriding the profile's default, e.g.
    # PARLANCE_SPEECH_TO_TEXT_MODELS='{"th": "large-v3"}' (a faster-whisper name, Hugging
    # Face id or local CTranslate2 directory).
    speech_to_text_models: dict[str, str] = Field(default_factory=dict)
    speech_to_text_device: Literal["auto", "cpu", "cuda"] = "auto"
    # CTranslate2 compute type; "default" lets it pick (float16 on GPU, int8 on CPU).
    speech_to_text_compute_type: str = "default"
    # Set to keep models here (`parlance download-speech-models`) and never fetch them
    # at transcription time; unset = Hugging Face cache, fetched on first use.
    speech_to_text_models_dir: Path | None = None
    # Audio and video limits (`parlance translate-media`, the UI's audio and video page),
    # checked before anything is transcribed (PAR-152). 1 GB fits a long training video;
    # two hours of speech takes a long time to transcribe on a CPU.
    media_max_mb: float = Field(default=1024.0, gt=0)  # upload size limit
    media_max_minutes: float = Field(default=120.0, gt=0)  # recording length limit

    # Prompt templates. None = the ones packaged with Parlance (`parlance/prompts/`, read
    # with importlib.resources, so an installed wheel has them; PAR-145).
    prompts_dir: Path | None = None
    # Working directories, not package data: relative paths resolve against the current
    # directory (a checkout's root in development, /app in the Docker image).
    runs_dir: Path = Path("runs")
    # Committed eval runs (results write-ups); the eval results page lists these and runs_dir.
    results_dir: Path = Path("docs") / "results"

    @property
    def prompt_templates(self) -> Traversable:
        """Where the prompt templates are: `prompts_dir` if set, else the packaged ones."""
        return self.prompts_dir if self.prompts_dir is not None else PACKAGED_PROMPTS


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings (cached)."""
    return Settings()
