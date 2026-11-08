"""Back-ends and request handling shared by the JSON endpoints and the UI (ADR 0009).

A UI route calls the same dependency and function as its JSON endpoint, so the
two cannot drift: tests that override `get_pipeline` cover both.
"""

import logging
from functools import lru_cache
from typing import Annotated

from fastapi import Depends, HTTPException

from parlance.config import get_settings
from parlance.models import TranslationRequest, TranslationResult
from parlance.pipeline.factory import build_pipeline, build_writable_memory
from parlance.pipeline.runner import ModelCallError, PipelineConfigError, TranslationPipeline
from parlance.translation_memory.repository import WritableTranslationMemoryRepository

logger = logging.getLogger(__name__)


@lru_cache
def get_pipeline() -> TranslationPipeline:
    """One pipeline per process; Google is enabled only when a key is configured."""
    settings = get_settings()
    return build_pipeline(settings, with_google=bool(settings.google_translate_api_key))


PipelineDep = Annotated[TranslationPipeline, Depends(get_pipeline)]


@lru_cache
def get_review_memory() -> WritableTranslationMemoryRepository:
    """The Postgres translation memory that `POST /review` writes to (and translate reads)."""
    return build_writable_memory(get_settings())


ReviewMemoryDep = Annotated[WritableTranslationMemoryRepository, Depends(get_review_memory)]


def translate_or_http_error(
    pipeline: TranslationPipeline, request: TranslationRequest
) -> TranslationResult:
    """Translate, mapping pipeline errors to HTTP errors (503, 502, 422).

    Error details never contain request text or raw provider messages.
    """
    try:
        return pipeline.translate(request)
    except PipelineConfigError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ModelCallError as exc:
        # Provider error text can echo the request (customer text): log and return only
        # the error type, as the tracer does.
        cause = type(exc.__cause__).__name__ if exc.__cause__ else "unknown"
        logger.error("Model call failed: %s", cause)
        raise HTTPException(
            status_code=502, detail=f"Translation back-end failed ({cause})"
        ) from exc
    except ValueError as exc:  # unknown language, bad register, empty text
        raise HTTPException(status_code=422, detail=str(exc)) from exc
