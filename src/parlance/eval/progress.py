"""Progress lines for `parlance eval` (PAR-95).

One line per (item, variant) on stderr: position in the whole run, the item's
outcome, errors so far and an estimated finish time. A long local-model run
(about 2 hours for the v0.2 comparison) otherwise gives no sign of how far it
is. The estimate assumes the remaining calls take as long as the calls so
far; a run that switches from a fast to a slow model will finish later.
"""

from collections.abc import Callable
from datetime import UTC, datetime

from parlance.eval.runner import ItemResult


def _utc_now() -> datetime:
    return datetime.now(UTC)


class ProgressReporter:
    """Formats one progress line per finished (item, variant)."""

    def __init__(self, total: int, clock: Callable[[], datetime] = _utc_now) -> None:
        self._total = total
        self._clock = clock
        self._started = clock()
        self._done = 0
        self._errors = 0

    def finish_estimate(self) -> datetime | None:
        """When the run should end at the average pace so far; None before the first
        item and after the last."""
        if self._done == 0 or self._done >= self._total:
            return None
        now = self._clock()
        per_item = (now - self._started) / self._done
        return now + per_item * (self._total - self._done)

    def line(self, result: ItemResult) -> str:
        """Record ``result`` and return its progress line."""
        self._done += 1
        self._errors += result.error is not None
        terms = result.expected_terms
        expected = len(terms.hit) + len(terms.missed)
        status = "ERR" if result.error else f"{len(terms.hit)}/{expected} terms"
        percent = round(100 * self._done / self._total) if self._total else 100
        line = (
            f"[{self._done}/{self._total} {percent:>3}%] {result.mode:<21} "
            f"{result.item_id:<10} {status}  errors {self._errors}"
        )
        finish = self.finish_estimate()
        if finish is not None:
            line += f"  ETA {finish.astimezone().strftime('%H:%M')}"
        return line
