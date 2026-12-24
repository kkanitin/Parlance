"""Run a test set through several modes and score the outputs."""

import random
import threading
import time
from collections.abc import Callable, Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field

from parlance.eval.dataset import EvalItem
from parlance.eval.document_state import (
    EvalDocuments,
    charged_items,
    document_key,
    needs_documents,
)
from parlance.glossary.term_checker import check_terms
from parlance.models import (
    GlossaryTerm,
    Mode,
    TermReport,
    TranslationRequest,
    TranslationResult,
    Usage,
)
from parlance.pipeline.modes import Variant, as_variant
from parlance.profiles import get_profile
from parlance.tracing import NoopTracer, SpanHandle, Tracer
from parlance.translators.base import UnsupportedDirectionError, is_rate_limit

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
    # Speed (PAR-229), wall-clock milliseconds; None/0 in results written before.
    # elapsed_ms: the attempt that counted, end to end, plus the document context calls the
    # item made on any attempt (the rate-limited attempts, backoff waits and any wait for
    # another item's context call not). retry_ms: those attempts and waits.
    elapsed_ms: float | None = None
    retry_ms: float = 0.0
    # The document summary / defined-terms calls this item made itself (time; a cache hit
    # or a wait for another item's call is 0) and the calls it is charged: the ones that
    # made its document's context on the first item of its document per variant, as for
    # their cost, and on any item the failed requests it sent (they are not cached).
    document_context_ms: float = 0.0
    document_context_calls: int = 0
    # The variant's machine translator does not offer this direction (PAR-203): not
    # translated, and counted apart from errors.
    unsupported: bool = False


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
        genre_defaults=False,  # a variant runs exactly the features the manifest lists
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
    documents: EvalDocuments | None = None
    charged: frozenset[tuple[str, str]] = frozenset()
    genre: str | None = None


def _trace_attributes(
    call: _Call, item: EvalItem, variant: Variant
) -> AbstractContextManager[None]:
    """Tag the item's trace so one run can be filtered (session = run id) in the tracer."""
    metadata = {"item_id": item.id, "variant": variant.label}
    if call.run_id is not None:
        metadata["run_id"] = call.run_id
    return call.tracer.trace_attributes(session_id=call.run_id, tags=["eval"], metadata=metadata)


@dataclass(frozen=True)
class _DocumentCharge:
    """What an item carries of its document's context step: cost, warnings, model calls."""

    usage: Usage = field(default_factory=Usage)
    warnings: tuple[str, ...] = ()
    calls: int = 0

    def __add__(self, other: "_DocumentCharge") -> "_DocumentCharge":
        return _DocumentCharge(
            self.usage + other.usage, self.warnings + other.warnings, self.calls + other.calls
        )


@dataclass(frozen=True)
class _DocumentStep:
    """One attempt's document context step, as the item sees it.

    ``charge`` is what the item carries when the attempt counts: the calls that made its
    document's context on the charged item (whoever made them, PAR-176), and on any item
    the requests it made itself whose answer was not kept (a failed call is not cached, so
    each item that needs it sends it again). ``unkept`` is only the latter: what a
    rate-limited attempt still carries. ``ms`` is the item's own time in those calls;
    ``wait_ms`` the rest of the step (waiting for another item's call, a cache hit).
    """

    charge: _DocumentCharge = field(default_factory=_DocumentCharge)
    unkept: _DocumentCharge = field(default_factory=_DocumentCharge)
    ms: float = 0.0
    wait_ms: float = 0.0


class _DocumentSpans:
    """A `document` span per (variant, document, direction) and an `item` span per item
    under it, so a run's trace reads document -> item -> translate -> stages (PAR-216).

    Detached spans (`Tracer.start_span`): a document's items finish on several worker
    threads, and its span ends when the last one does. Tracers that keep one trace per
    translation (Langfuse) ignore them.
    """

    def __init__(self, tracer: Tracer, run_id: str | None, jobs: list[tuple[EvalItem, Variant]]):
        self._tracer = tracer
        self._run_id = run_id
        self._left: dict[tuple[str, ...], int] = {}
        for item, variant in jobs:
            key = self._key(item, variant)
            self._left[key] = self._left.get(key, 0) + 1
        self._open: dict[tuple[str, ...], SpanHandle] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _key(item: EvalItem, variant: Variant) -> tuple[str, ...]:
        return (variant.label, *document_key(item))

    def _document(self, item: EvalItem, variant: Variant) -> SpanHandle:
        key = self._key(item, variant)
        with self._lock:
            if key not in self._open:
                self._open[key] = self._tracer.start_span(
                    "document",
                    run_id=self._run_id,
                    variant=variant.label,
                    doc_id=item.doc_id,
                    direction=item.pair_label,
                    items=self._left[key],
                )
            return self._open[key]

    def _done(self, item: EvalItem, variant: Variant) -> None:
        key = self._key(item, variant)
        with self._lock:
            self._left[key] -= 1
            handle = self._open.pop(key, None) if self._left[key] == 0 else None
        if handle is not None:
            handle.end()

    @contextmanager
    def item(self, item: EvalItem, variant: Variant) -> Iterator[SpanHandle]:
        """Spans opened in the block nest under the item's span."""
        span = self._tracer.start_span(
            "item",
            parent=self._document(item, variant),
            run_id=self._run_id,
            item_id=item.id,
            variant=variant.label,
            doc_id=item.doc_id,
            direction=item.pair_label,
        )
        try:
            with self._tracer.within(span):
                yield span
        finally:
            span.end()
            self._done(item, variant)

    def end_all(self) -> None:
        """End the documents an interrupted run left open."""
        with self._lock:
            handles, self._open = list(self._open.values()), {}
        for handle in handles:
            handle.end()


def _with_document(
    item: EvalItem, variant: Variant, call: _Call, request: TranslationRequest
) -> tuple[TranslationRequest, _DocumentStep]:
    """``request`` with its document's summary and defined terms, and what the step cost
    this item (see `_DocumentStep`)."""
    features = variant.features
    if call.documents is None or not (features.summary or features.defined_terms):
        return request, _DocumentStep()
    started = time.perf_counter()
    context = call.documents.context(item, request, variant.model or "default")
    step_ms = _since(started)
    request = request.model_copy(update=context.request_fields())
    steps = [s for s in (context.summary, context.defined_terms) if s is not None]
    own = [s for s in steps if not s.cached]
    unkept = _DocumentCharge(
        sum((s.usage for s in own if not s.reusable), Usage()),
        calls=sum(s.calls for s in own if not s.reusable),
    )
    if (item.id, variant.label) in call.charged:
        charge = _DocumentCharge(
            context.call_usage, tuple(context.warnings), sum(s.calls for s in steps)
        )
    else:
        charge = unkept
    ms = round(sum(s.elapsed_ms for s in own), 3)
    return request, _DocumentStep(charge, unkept, ms, max(0.0, round(step_ms - ms, 3)))


def _evaluate(
    item: EvalItem, variant: Variant, call: _Call, window: dict[str, object] | None = None
) -> ItemResult:
    """Translate and score one (item, variant). A failing call is recorded, not raised;
    a rate-limited one is retried with backoff first. ``window`` holds the neighbouring
    text of the `window` feature.

    The item's time leaves out rate-limited attempts and backoff waits (``retry_ms``) and
    any wait for another item's document context call (it depends on ``concurrency``), but
    keeps the document context calls the item made itself, on any attempt.
    """
    base = eval_request(item, variant).model_copy(update={"genre": call.genre, **(window or {})})
    expected = [call.by_id[tid] for tid in item.expected_terms if tid in call.by_id]
    retries = 0
    unsupported = False
    retry_ms = 0.0
    document_ms = 0.0  # the item's own document context calls, every attempt
    carried = _DocumentCharge()  # requests of rate-limited attempts nobody else carries
    step = _DocumentStep()
    while True:
        started = time.perf_counter()
        step = _DocumentStep()
        try:
            with _trace_attributes(call, item, variant):  # inside the worker thread
                request, step = _with_document(item, variant, call, base)
                result = call.translate(request)
                charge = carried + step.charge
                if charge.usage != Usage() or charge.warnings:
                    result = result.model_copy(
                        update={
                            "usage": result.usage + charge.usage,
                            "warnings": [*result.warnings, *charge.warnings],
                        }
                    )
            hypothesis: str | None = result.text
            error = None
        except Exception as exc:  # keep going; the summary reports error counts
            if is_rate_limit(exc) and retries < call.backoff.max_retries:
                call.sleep(call.backoff.delay(retries))
                # The failed attempt and its wait, less the context calls it made: those
                # are the item's (the next attempt finds them in the cache).
                retry_ms += _since(started) - step.ms
                document_ms += step.ms
                carried = carried + step.unkept
                retries += 1
                continue
            result, hypothesis, error = None, None, f"{type(exc).__name__}: {exc}"
            unsupported = isinstance(exc, UnsupportedDirectionError)
        break
    document_ms += step.ms
    attempt_ms = _since(started) - step.wait_ms
    elapsed_ms = round(attempt_ms + document_ms - step.ms, 3)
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
        unsupported=unsupported,
        elapsed_ms=elapsed_ms,
        retry_ms=round(retry_ms, 3),
        document_context_ms=round(document_ms, 3),
        document_context_calls=carried.calls + step.charge.calls,
    )


def _since(started: float) -> float:
    """Milliseconds since ``started`` (a `time.perf_counter` value), to the microsecond."""
    return round((time.perf_counter() - started) * 1000, 3)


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
    documents: EvalDocuments | None = None,
    genre: str | None = None,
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
    to every variant that uses translation memory, named or custom, and to the native
    excerpts of a translationese pack. ``genre`` is what every request says the text is
    (`TranslationRequest.genre`).

    Document-context variants (PAR-176) need ``documents``
    (`parlance.eval.document_state`). With `window`, the items of one (variant, document,
    direction) form a chain translated in order, because each one's previous targets are
    the model's outputs for the items before it; chains run in parallel, so the work in
    flight is at most the number of chains. Their ``on_progress`` calls come when a whole
    chain is done. Results stay the same whatever ``concurrency`` is.
    """
    if concurrency < 1:
        raise ValueError(f"concurrency must be at least 1, got {concurrency}")
    resolved = list(map(as_variant, variants))
    if documents is None and any(needs_documents(v) for v in resolved):
        raise ValueError("document-context variants need `documents` (EvalDocuments)")
    by_id = {t.term_id: t for t in glossary}
    call = _Call(
        translate,
        by_id,
        backoff,
        sleep,
        tracer or NoopTracer(),
        run_id,
        documents,
        frozenset(charged_items(items, resolved)),
        genre,
    )
    jobs = [(item, variant) for variant in resolved for item in items]
    chains = _chains(jobs)
    slots: list[ItemResult | None] = [None] * len(jobs)
    spans = _DocumentSpans(call.tracer, run_id, jobs)

    def run_chain(chain: list[int]) -> list[tuple[int, ItemResult]]:
        previous: dict[str, str | None] = {}
        done: list[tuple[int, ItemResult]] = []
        for index in chain:
            item, variant = jobs[index]
            window = (
                documents.window(item, previous)
                if documents is not None and variant.features.window
                else None
            )
            with spans.item(item, variant) as span:
                outcome = _evaluate(item, variant, call, window)
                span.update(
                    failed=outcome.error is not None,
                    rate_limit_retries=outcome.rate_limit_retries,
                    elapsed_ms=outcome.elapsed_ms,
                )
            previous[item.id] = outcome.hypothesis
            done.append((index, outcome))
        return done

    try:
        _run_chains(chains, run_chain, slots, on_progress, concurrency)
    finally:
        spans.end_all()
    return [outcome for outcome in slots if outcome is not None]


def _run_chains(
    chains: list[list[int]],
    run_chain: Callable[[list[int]], list[tuple[int, ItemResult]]],
    slots: list[ItemResult | None],
    on_progress: Callable[[ItemResult], None] | None,
    concurrency: int,
) -> None:
    """Fill ``slots`` by running every chain, on ``concurrency`` threads when above 1."""
    if concurrency == 1:
        for chain in chains:
            for index, outcome in run_chain(chain):
                slots[index] = outcome
                if on_progress:
                    on_progress(outcome)
        return

    pool = ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="parlance-eval")
    try:
        futures = [pool.submit(run_chain, chain) for chain in chains]
        for future in as_completed(futures):
            for index, outcome in future.result():
                slots[index] = outcome
                if on_progress:
                    on_progress(outcome)
    except BaseException:
        # Ctrl-C or a failing callback: drop queued calls instead of finishing the run.
        pool.shutdown(wait=False, cancel_futures=True)
        raise
    pool.shutdown()


def _chains(jobs: list[tuple[EvalItem, Variant]]) -> list[list[int]]:
    """Job indices grouped into what must run in order: one chain per (variant, document,
    direction) for `window` variants, one job per chain otherwise; in first-job order."""
    chains: dict[object, list[int]] = {}
    for index, (item, variant) in enumerate(jobs):
        key = (variant.label, *document_key(item)) if variant.features.window else index
        chains.setdefault(key, []).append(index)
    return sorted(chains.values(), key=lambda chain: chain[0])
