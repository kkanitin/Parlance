"""Application settings loaded from environment / `.env` (see `.env.example`)."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """All runtime configuration. Env vars are prefixed with ``PARLANCE_``."""

    model_config = SettingsConfigDict(env_prefix="PARLANCE_", env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://parlance:parlance@localhost:5432/parlance"

    llm_model: str = "anthropic/claude-sonnet-5-5"
    llm_temperature: float = 0.0
    llm_timeout_seconds: float = 60.0
    llm_num_retries: int = 2
    llm_api_base: str | None = None

    google_translate_api_key: str | None = None

    # Translation memory. "hashing" is a torch-free character-trigram embedder (a
    # fuzzy-match stand-in); "bge-m3" gives semantic vectors and needs the `embed` extra.
    embedder: Literal["hashing", "bge-m3"] = "hashing"
    memory_min_score: float = Field(default=0.5, ge=0.0, le=1.0)  # drop weaker matches
    memory_limit: int = Field(default=3, ge=0)  # examples per prompt (0 disables retrieval)

    prompts_dir: Path = PROJECT_ROOT / "prompts"
    runs_dir: Path = PROJECT_ROOT / "runs"


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings (cached)."""
    return Settings()
