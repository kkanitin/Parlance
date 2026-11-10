"""Write-back of reviewed translations: the one path from a review to the memory.

Both the CLI (`parlance review`) and the API (`POST /review`) call
`write_reviews`, so they validate and store decisions the same way. Only an
explicit approve or correct decision is written; nothing is written automatically.

Only the reviewed direction is stored (unlike `parlance memory import`, which
adds the reverse): a reverse entry would be keyed on the target text, so after a
correction the old reverse entry could never be found and replaced.
"""

from collections.abc import Callable, Sequence
from datetime import UTC, datetime

from parlance.models import (
    ReviewAction,
    ReviewDecision,
    ReviewOutcome,
    ReviewProvenance,
    TranslationMemoryEntry,
)
from parlance.profiles import get_profile
from parlance.translation_memory.repository import WritableTranslationMemoryRepository

Clock = Callable[[], datetime]


class ReviewRejectedError(ValueError):
    """A review decision that cannot be written; the message says why."""


def _clean(value: str | None) -> str:
    return "" if value is None else " ".join(value.split())


def utc_now() -> datetime:
    """The default review clock."""
    return datetime.now(UTC)


def review_entry(decision: ReviewDecision, reviewed_at: datetime) -> TranslationMemoryEntry:
    """Validate a decision and build the reviewed entry it writes.

    Texts are whitespace-collapsed like imported memory, so the same segment
    reviewed twice with different spacing replaces one entry.
    """
    source_text = _clean(decision.source_text)
    machine_output = _clean(decision.machine_output) or None
    target_text = _clean(decision.target_text)
    reviewer = _clean(decision.reviewer)
    if not source_text:
        raise ReviewRejectedError("source text is empty")
    if not reviewer:
        raise ReviewRejectedError("reviewer is empty")
    action: ReviewAction
    if decision.action == "approve":
        action = "approved"
        if not target_text:
            target_text = machine_output or ""
        if not target_text:
            raise ReviewRejectedError("approve needs the target text or the machine output")
        if machine_output and target_text != machine_output:
            raise ReviewRejectedError(
                "approve keeps the machine output, but the target text differs; use correct"
            )
    else:
        action = "corrected"
        if not target_text:
            raise ReviewRejectedError("correct needs the corrected target text")
        if machine_output and target_text == machine_output:
            raise ReviewRejectedError("the correction equals the machine output; use approve")
    try:
        source = get_profile(decision.source_lang)
        target = get_profile(decision.target_lang)
    except ValueError as exc:
        raise ReviewRejectedError(str(exc)) from exc
    if source.code == target.code:
        raise ReviewRejectedError("source and target language are the same")
    domain = _clean(decision.domain or "")
    if not domain:
        raise ReviewRejectedError(
            "no domain: choose a domain to save this pair to translation memory"
        )
    return TranslationMemoryEntry(
        source_lang=source.code,
        target_lang=target.code,
        source_locale=_clean(decision.source_locale) or source.default_locale,
        target_locale=_clean(decision.target_locale) or target.default_locale,
        domain=domain,
        source_text=source_text,
        target_text=target_text,
        origin="reviewed",
        review=ReviewProvenance(
            reviewer=reviewer,
            reviewed_at=reviewed_at,
            action=action,
            machine_output=machine_output,
            request_id=_clean(decision.request_id) or None,
        ),
    )


def write_reviews(
    memory: WritableTranslationMemoryRepository,
    decisions: Sequence[ReviewDecision],
    *,
    clock: Clock = utc_now,
) -> list[ReviewOutcome]:
    """Validate every decision, write the valid ones in one call, report each one.

    A rejected decision does not stop the others. Later decisions for the same
    segment win, so the memory ends with the last one.
    """
    reviewed_at = clock()
    outcomes: list[ReviewOutcome | None] = []
    valid: list[tuple[int, TranslationMemoryEntry]] = []
    for index, decision in enumerate(decisions):
        try:
            entry = review_entry(decision, reviewed_at)
        except ReviewRejectedError as exc:
            outcomes.append(ReviewOutcome(index=index, status="rejected", reason=str(exc)))
            continue
        valid.append((index, entry))
        outcomes.append(None)
    statuses = memory.save_reviewed([entry for _, entry in valid])
    for (index, entry), status in zip(valid, statuses, strict=True):
        action = entry.review.action if entry.review else None
        outcomes[index] = ReviewOutcome(index=index, status=status, action=action)
    return [outcome for outcome in outcomes if outcome is not None]
