"""HTTP API. Same request/result models and pipeline as the CLI.

Run: ``uv run uvicorn parlance.api.app:app --reload``
"""

import logging
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException

from parlance import __version__
from parlance.config import get_settings
from parlance.models import TranslationRequest, TranslationResult
from parlance.pipeline.factory import build_pipeline
from parlance.pipeline.runner import ModelCallError, PipelineConfigError, TranslationPipeline
from parlance.profiles import available_languages

logger = logging.getLogger(__name__)

app = FastAPI(
    title="Parlance",
    version=__version__,
    description="Context-aware translation for regulated industries.",
)


@lru_cache
def get_pipeline() -> TranslationPipeline:
    """One pipeline per process; Google is enabled only when a key is configured."""
    settings = get_settings()
    return build_pipeline(settings, with_google=bool(settings.google_translate_api_key))


PipelineDep = Annotated[TranslationPipeline, Depends(get_pipeline)]


@app.get("/health")
def health() -> dict[str, object]:
    """Liveness plus the languages this deployment can handle."""
    return {"status": "ok", "version": __version__, "languages": available_languages()}


@app.post("/translate", response_model=TranslationResult)
def translate(request: TranslationRequest, pipeline: PipelineDep) -> TranslationResult:
    """Translate text and report model, latency, tokens, cost and terminology hits.

    Sync on purpose: FastAPI runs it in a worker thread, and the LLM client is sync.
    """
    try:
        return pipeline.translate(request)
    except PipelineConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ModelCallError as exc:
        # Provider error text can echo request details; keep it in server logs only.
        logger.error("Model call failed: %s", exc)
        cause = type(exc.__cause__).__name__ if exc.__cause__ else "unknown"
        raise HTTPException(
            status_code=502, detail=f"Translation back-end failed ({cause})"
        ) from exc
    except ValueError as exc:  # unknown language, bad register, empty text
        raise HTTPException(status_code=422, detail=str(exc)) from exc
