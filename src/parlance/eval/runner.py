"""Run a test set through several modes and score the outputs."""

from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Literal

from pydantic import BaseModel, Field

from parlance.eval.dataset import EvalItem
from parlance.models import GlossaryTerm, Mode, TermReport, TranslationRequest, TranslationResult
from parlance.pipeline.modes import Variant, as_variant
from parlance.pipeline.term_checker import check_terms
from parlance.profiles import get_profile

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


def eval_request(item: EvalItem, variant: Variant) -> TranslationRequest:
    """The request an eval run sends for ``item`` in ``variant``, with the leakage guard."""
    return TranslationRequest(
        text=item.source,
        source_lang=item.source_lang,
        target_lang=item.target_lang,
        source_locale=item.source_locale,
        target_locale=item.target_locale,
        domain=item.domain,
        register_id=item.register_id,
        context_before=item.context_before or None,
        mode=variant.mode or Mode.GLOSSARY,
        features=variant.feature_names,
        model=variant.model,
        memory_exclude=[item.source, item.reference],  # see LEAKAGE_RULE
    )


def _evaluate(
    item: EvalItem, variant: Variant, translate: Translate, by_id: dict[str, GlossaryTerm]
) -> ItemResult:
    """Translate and score one (item, variant). A failing call is recorded, not raised."""
    request = eval_request(item, variant)
    expected = [by_id[tid] for tid in item.expected_terms if tid in by_id]
    try:
        result = translate(request)
        hypothesis: str | None = result.text
        error = None
    except Exception as exc:  # keep going; the summary reports error counts
        result, hypothesis, error = None, None, f"{type(exc).__name__}: {exc}"
    report = (
        check_terms(expected, hypothesis, get_profile(item.target_lang))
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
    )


def run_eval(
    items: list[EvalItem],
    variants: Sequence[Mode | Variant],
    translate: Translate,
    glossary: list[GlossaryTerm],
    on_progress: Callable[[ItemResult], None] | None = None,
    *,
    concurrency: int = 1,
) -> list[ItemResult]:
    """Translate every item with every variant. A failing item is recorded, not fatal.

    Results come back variant by variant, items in test set order, whatever
    ``concurrency`` is. With ``concurrency`` > 1, up to that many ``translate``
    calls run at once on worker threads (``translate`` must be thread-safe);
    ``on_progress`` is still called on the calling thread, one result at a time,
    in the order calls finish.

    The leakage guard (``memory_exclude``) is set on every request, so it applies
    to every variant that uses translation memory, named or custom.
    """
    if concurrency < 1:
        raise ValueError(f"concurrency must be at least 1, got {concurrency}")
    by_id = {t.term_id: t for t in glossary}
    jobs = [(item, variant) for variant in map(as_variant, variants) for item in items]
    if concurrency == 1:
        results: list[ItemResult] = []
        for item, variant in jobs:
            outcome = _evaluate(item, variant, translate, by_id)
            results.append(outcome)
            if on_progress:
                on_progress(outcome)
        return results

    slots: list[ItemResult | None] = [None] * len(jobs)
    pool = ThreadPoolExecutor(max_workers=concurrency, thread_name_prefix="parlance-eval")
    try:
        futures = {
            pool.submit(_evaluate, item, variant, translate, by_id): index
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
