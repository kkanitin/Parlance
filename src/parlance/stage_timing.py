"""Wall-clock time per pipeline stage and model calls of one translation (PAR-229).

`TranslationPipeline.translate` starts a `StageClock` for the call; every stage span the
pipeline opens adds its time to the clock's stage (`STAGE_OF_SPAN`), and every
`generation` span counts one model call. The clock lives in a context variable, so
concurrent translations on eval worker threads never share one.

Timing is always on and never depends on a tracer: with `NoopTracer` the numbers are
the same. They are the run's official speed numbers; traces are for debugging.
"""

import time
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from parlance.models import StageName, Timings

# Every span the pipeline opens inside `translate`, and the stage its time counts toward.
STAGE_OF_SPAN: dict[str, StageName] = {
    "segment": "retrieve",
    "glossary_lookup": "retrieve",
    "translation_memory_retrieval": "retrieve",
    "build_prompt": "retrieve",
    "model_call": "translate",
    "post_check": "check",
    "critique": "critique",
    "refine": "refine",
    "naturalize": "naturalize",
    "naturalize_meaning": "naturalize",
    "naturalize_guard": "check",
    "quality_estimate": "quality",
}


class StageClock:
    """Milliseconds per stage and model calls of one translation."""

    def __init__(self) -> None:
        self._started = time.perf_counter()
        self._stages: dict[StageName, float] = {}
        self._calls = 0

    def add(self, stage: StageName, milliseconds: float, *, model_call: bool) -> None:
        self._stages[stage] = self._stages.get(stage, 0.0) + milliseconds
        if model_call:
            self._calls += 1

    def timings(self) -> Timings:
        """The stages so far, and the time since the clock started as the total."""
        total = (time.perf_counter() - self._started) * 1000
        return Timings(
            total_ms=round(total, 3),
            stages_ms={stage: round(ms, 3) for stage, ms in sorted(self._stages.items())},
            model_calls=self._calls,
        )


_CLOCK: ContextVar[StageClock | None] = ContextVar("parlance_stage_clock", default=None)


@contextmanager
def clocked() -> Iterator[StageClock]:
    """Start a clock for the translation run inside this block (on this thread)."""
    clock = StageClock()
    token = _CLOCK.set(clock)
    try:
        yield clock
    finally:
        _CLOCK.reset(token)


@contextmanager
def timed(span_name: str, *, model_call: bool) -> Iterator[None]:
    """Add the block's time to the running clock's stage for ``span_name``, if any."""
    clock = _CLOCK.get()
    started = time.perf_counter()
    try:
        yield
    finally:
        if clock is not None:
            elapsed = (time.perf_counter() - started) * 1000
            clock.add(STAGE_OF_SPAN[span_name], elapsed, model_call=model_call)
