"""Run a test set through several modes and score the outputs."""

import random
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field

from parlance.eval.dataset import EvalItem
from parlance.models import GlossaryTerm, Mode, TermReport, TranslationRequest, TranslationResult
from parlance.pipeline.modes import Variant, as_variant
from parlance.pipeline.term_checker import check_terms
from parlance.profiles import get_profile
from parlance.tracing import NoopTracer, Tracer

Translate = Callable[[TranslationRequest], TranslationResult]

LEAKAGE_RULE = (
    "Translation memory entries whose normalized source text occurs in the item's source, "
    "or whose normalized target text occurs in the item's reference, are never retrieved."
)


class ItemResult(BaseModel):
    """One (item, mode) outcome: written as one line of results.jsonl."""

    item_id: str
    mode: str  # the variant label: a mode name or a custom set such as "llm[glossary+memory]"
    features: list[str] = Field(default_factory=list)  # context features the variant switches on
    pair: str
    doc_id: str
    origin: Literal["public", "synthetic"]
    source: str
    reference: str
    hypothesis: str | None
    expected_terms: TermReport  # scored against the labelled expected_terms
    result: TranslationResult | None
    memory_matches: int = 0  # translation memory examples put in the prompt
    memory_scores: list[float] = Field(default_factory=list)
    error: str | None = None
    comet: float | None = None
    rate_limit_retries: int = 0  # times the call was retried after a rate limit (PAR-54)


RATE_LIMIT_STATUS = 429


@dataclass(frozen=True)
class RateLimitBackoff:
    """How an eval run waits out provider rate limits (PAR-54).

    A rate-limited call is retried up to ``max_retries`` times. Before retry n
    (0-based) it waits a random time up to ``min(max_seconds, base_seconds * 2**n)``
    ("full jitter"), so concurrent workers don't retry in step. Other errors
    are never retried here; the model client's own ``num_retries`` still applies.
    """

    max_retries: int = 6
    base_seconds: float = 2.0
    max_seconds: float = 60.0

    def delay(self, retry: int) -> float:
        """Seconds to wait before retry number ``retry`` (0-based)."""
        ceiling = min(self.max_seconds, self.base_seconds * 2**retry)
        return random.uniform(0.0, ceiling)  # noqa: S311 - backoff jitter; not security


DEFAULT_BACKOFF = RateLimitBackoff()


def is_rate_limit(exc: BaseException) -> bool:
    """True when ``exc`` or an exception it wraps carries HTTP status 429.

    LiteLLM's ``RateLimitError`` and ``GoogleTranslateError`` both set
    ``status_code``; the pipeline wraps them in ``ModelCallError``.
    """
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        if getattr(current, "status_code", None) == RATE_LIMIT_STATUS:
            return True
        seen.add(id(current))
        current = current.__cause__ or current.__context__
    return False


def eval_request(item: EvalItem, variant: Variant) -> TranslationRequest:
    """The request an eval run sends for ``item`` in ``variant``, with the leakage guard."""
    return TranslationRequest(
        text=item.source,
        source_lang=item.source_lang,
        target_lang=item.target_lang,
        source_locale=item.source_locale,
        target_locale=item.target_locale,
        domain=None if variant.no_domain else item.domain,  # scoring keeps item.domain
        register_id=item.register_id,
        context_before=item.context_before or None,
        mode=variant.mode or Mode.GLOSSARY,
        features=variant.feature_names,
        model=variant.model,
        memory_exclude=[item.source, item.reference],  # see LEAKAGE_RULE
    )


@dataclass(frozen=True)
class _Call:
    """What every (item, variant) of a run shares."""

    translate: Translate
    by_id: dict[str, GlossaryTerm]
    backoff: RateLimitBackoff
    sleep: Callable[[float], None]
    tracer: Tracer
    run_id: str | None


def _trace_attributes(
    call: _Call, item: EvalItem, variant: Variant
) -> AbstractContextManager[None]:
    """Tag the item's trace so one run can be filtered (session = run id) in the tracer."""
    metadata = {"item_id": item.id, "variant": variant.label}
    if call.run_id is not None:
        metadata["run_id"] = call.run_id
    return call.tracer.trace_attributes(session_id=call.run_id, tags=["eval"], metadata=metadata)


def _evaluate(item: EvalItem, variant: Variant, call: _Call) -> ItemResult:
    """Translate and score one (item, variant). A failing call is recorded, not raised;
    a rate-limited one is retried with backoff first."""
    request = eval_request(item, variant)
    expected = [call.by_id[tid] for tid in item.expected_terms if tid in call.by_id]
    retries = 0
    while True:
        try:
            with _trace_attributes(call, item, variant):  # inside the worker thread
                result = call.translate(request)
            hypothesis: str | None = result.text
            error = None
        except Exception as exc:  # keep going; the summary reports error counts
            if is_rate_limit(exc) and retries < call.backoff.max_retries:
                call.sleep(call.backoff.delay(retries))
                retries += 1
                continue
            result, hypothesis, error = None, None, f"{type(exc).__name__}: {exc}"
        break
    report = (
        check_terms(
            expected,
            hypothesis,
            get_profile(item.target_lang),
            glossary=[  # the item's direction and domain, as the pipeline looks it up
                t
                for t in call.by_id.values()
                if (t.source_lang, t.target_lang, t.domain)
                == (item.source_lang, item.target_lang, item.domain)
            ],
        )
        if hypothesis is not None
        else TermReport(missed=[t.term_id for t in expected])
    )
    return ItemResult(
        item_id=item.id,
        mode=variant.label,
        features=variant.features.enabled,
        pair=item.pair_label,
        doc_id=item.doc_id,
        origin=item.origin,
        source=item.source,
        reference=item.reference,
        hypothesis=hypothesis,
        expected_terms=report,
        result=result,
        memory_matches=len(result.memory) if result else 0,
        memory_scores=[m.score for m in result.memory] if result else [],
        error=error,
        rate_limit_retries=retries,
    )


def run_eval(
    items: list[EvalItem],
    variants: Sequence[Mode | Variant],
    translate: Translate,
    glossary: list[GlossaryTerm],
    on_progress: Callable[[ItemResult], None] | None = None,
    *,
    concurrency: int = 1,
    backoff: RateLimitBackoff = DEFAULT_BACKOFF,
    sleep: Callable[[float], None] = time.sleep,
    tracer: Tracer | None = None,
    run_id: str | None = None,
) -> list[ItemResult]:
    """Translate every item with every variant. A failing item is recorded, not fatal.

    Results come back variant by variant, items in test set order, whatever
    ``concurrency`` is. With ``concurrency`` > 1, up to that many ``translate``
    calls run at once on worker threads (``translate`` must be thread-safe);
    ``on_progress`` is still called on the calling thread, one result at a time,
    in the order calls finish. Rate-limited calls are retried per ``backoff``
    and counted in ``ItemResult.rate_limit_retries``. With a ``tracer``, every
    item's trace carries ``run_id`` (as its session), the item id and the variant.

    The leakage guard (``memory_exclude``) is set on every request, so it applies
    to every variant that uses translation memory, named or custom.
    """
    if concurrency < 1:
        raise ValueError(f"concurrency must be at least 1, got {concurrency}")
    by_id = {t.term_id: t for t in glossary}
    call = _Call(translate, by_id, backoff, sleep, tracer or NoopTracer(), run_id)
    jobs = [(item, variant) for variant in map(as_variant, variants) for item in items]
    if concurrency == 1:
        results: list[ItemResult] = []
        for item, variant in jobs:
            outcome = _evaluate(item, variant, call)
            results.append(outcome)
            if on_progress:
                on_progress(outcome)
        return results

    slots: list[ItemResult | None] = [None] * len(jobs)
    pool = ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="parlance-eval")
    try:
        futures = {
            pool.submit(_evaluate, item, variant, call): index
            for index, (item, variant) in enumerate(jobs)
        }
        for future in as_completed(futures):
            outcome = future.result()
            slots[futures[future]] = outcome
            if on_progress:
                on_progress(outcome)
    except BaseException:
        # Ctrl-C or a failing callback: drop queued calls instead of finishing the run.
        pool.shutdown(wait=False, cancel_futures=True)
        raise
    pool.shutdown()
    return [outcome for outcome in slots if outcome is not None]
