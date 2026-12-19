"""Score a stored eval run with the translation scorecard (PAR-201, PAR-188).

An eval run measures chrF and term accuracy; the PAR-188 scorecard (L1 gates, L2
terminology, L3 metric, L4 MQM, overall) is what quality tuning (PAR-198) compares runs
on. `score_run` sends every (item, variant) output of a run through the existing
`Scorer` **unchanged**: the item's source, the output and the reference, in the item's
languages and domain, scored against the glossary the run used. L2 counts the item's
labelled `expected_terms` (PAR-225), the terms eval's term accuracy is scored on, not the
glossary terms the scorer would match in the source. Nothing here changes the
scoring method, its weights or a translation.

Only scores are written, never text: `scorecards.jsonl` holds one `ItemScores` row per
(item, variant) and `scorecard.json` the scoring configuration and one `ScoreSummary` per
(variant, direction). Both directions are always reported apart.

Run-level numbers are plain means over the scored items (each item is one scorecard
document), so two runs on the same items can be paired item by item (`eval-compare`):

- **L1**: items with at least one failed gate, and failures per gate;
- **L2**: mean glossary adherence over items with a glossary term; consistency from the
  eval manifest (terms rendered one way ÷ repeated terms, per direction);
- **L3**, **L4 MQM**, **overall**: means over the items where the layer ran;
- **MQM error rates**: major and minor errors per 500 English-side words (the source of
  en→th, the reference of th→en, so the denominator is the same for every run).

**Judge repeats (PAR-202).** The L4 critic is an LLM, so its MQM score varies between
calls. With ``repeats`` N, each item is scored N times (N critic calls; the gates, terms
and metric are deterministic and computed once, through `CachedMetrics`) and the row
holds the **mean** of the N scorecards' MQM score, overall score, MQM error counts and
translationese count, over the repeats where the critic ran, with their spread (low,
high, standard deviation); when the critic ran on none, overall is the mean over all
of them. Each repeat's overall score is the scorer's own; averaging them is the only
rule added here.

**Failed scoring.** A repeat whose scoring raises (a rate limit past its retries, or any
other error) is left out of the mean and counted in ``failed_repeats``; an item none of
whose repeats was scored is written unscored with the error's type as its reason. One
failure never loses the critic calls already paid for the rest of the run.

ADR 0014's "one critic call per request" holds for `POST /score`; an evaluation pays N
calls per item.
"""

import hashlib
import json
import statistics
import threading
import time
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from parlance.eval.dataset import EvalItem
from parlance.eval.runner import DEFAULT_BACKOFF, ItemResult, RateLimitBackoff
from parlance.glossary.repository import GlossaryRepository
from parlance.models import GlossaryTerm, LangPair, MqmSeverity
from parlance.profiles import get_profile
from parlance.scoring.metrics import Metrics, QualityMetric
from parlance.scoring.models import GATE_NAMES, DocumentScorecard, ScoringRequest
from parlance.scoring.mqm import target_words
from parlance.scoring.scorer import Scorer
from parlance.tracing import NoopTracer, Tracer
from parlance.translators.base import is_rate_limit

SCORECARDS_NAME = "scorecards.jsonl"
SCORECARD_NAME = "scorecard.json"
WORDS_PER_RATE = 500  # MQM error rates are per ~500 English-side words (PAR-198)
SEVERITIES: tuple[MqmSeverity, ...] = ("minor", "major", "critical")
NOT_SCORED = "not translated (error or unsupported)"
SCORING_FAILED = "scoring failed"
# The scorer's method, recorded in scorecard.json as `scoring_method_version`: runs scored
# with different versions do not compare (`gate.SCORING_FIELDS`). Bump it whenever a change
# to the scorer changes a layer score or overall for the same translations, and add a line:
# 1: before the field existed, so before PAR-224 and PAR-225 (`UNVERSIONED_SCORING_METHOD`).
# 2: the L1 facts gate reads an era after the year and a CE gloss as one date (PAR-224); L2
#    scores the item's labelled expected terms, with `renders_shorter` (PAR-225).
# 3: L2 finds a segment's labels against the whole glossary, so a label inside a longer
#    glossary term is not expected there, and leaves out a label found in no segment; the
#    L1 facts gate reads an all-caps "BE" before a word as the verb, not an era (PR #45).
SCORING_METHOD_VERSION = 3
UNVERSIONED_SCORING_METHOD = 1  # what a scorecard.json without the field reads as


class Spread(BaseModel):
    """How much a score moved between judge repeats (PAR-202)."""

    low: float
    high: float
    stdev: float


class ItemScores(BaseModel):
    """The scorecard of one (item, variant), without any text."""

    item_id: str
    variant: str
    pair: str
    doc_id: str
    source_words: int
    english_words: int
    failed_gates: list[str] = Field(default_factory=list)
    capped: bool = False
    terminology: float | None = None  # glossary adherence; None with no glossary term
    metric: float | None = None
    metric_name: str | None = None
    mqm: float | None = None
    overall: float | None = None
    mqm_errors: dict[str, float] = Field(default_factory=dict)  # by severity
    translationese: float | None = None
    cost_usd: float | None = None
    repeats: int = 1  # judge runs averaged into this row (PAR-202)
    mqm_spread: Spread | None = None
    overall_spread: Spread | None = None
    scored: bool = True
    reason: str | None = None  # why the item has no scorecard
    failed_repeats: int = 0  # repeats whose scoring raised, left out of the mean


class ScoreSummary(BaseModel):
    """The scorecard of one variant in one direction, over its scored items."""

    variant: str
    pair: str
    items: int
    scored: int
    l1_failed_items: int
    gate_failures: dict[str, int]
    terminology_adherence: float | None
    terminology_items: int
    terminology_consistency: float | None
    metric: float | None
    metric_name: str | None
    mqm: float | None
    mqm_items: int
    mqm_major_per_500_words: float | None
    mqm_minor_per_500_words: float | None
    english_words: int
    overall: float | None
    cost_usd: float | None
    # Judge repeats (PAR-202): the mean over items of the per-item standard deviation
    # between repeats; None with one repeat.
    mqm_repeat_stdev: float | None = None
    overall_repeat_stdev: float | None = None


def english_words(item: EvalItem) -> int:
    """Words of the item's English side (source of en→x, reference of x→en); 0 without."""
    if item.source_lang == "en":
        return target_words(item.source, get_profile("en"))
    if item.target_lang == "en":
        return target_words(item.reference, get_profile("en"))
    return 0


def scoring_request(result: ItemResult, item: EvalItem) -> ScoringRequest:
    """What the scorer is asked: the run's output for ``item``, with its reference and its
    term labels (an empty list stays empty: labelled, no term)."""
    return ScoringRequest(
        source_text=item.source,
        translation_text=result.hypothesis or "",
        reference_text=item.reference,
        source_lang=item.source_lang,
        target_lang=item.target_lang,
        source_locale=item.source_locale,
        target_locale=item.target_locale,
        domain=item.domain,
        expected_terms=list(item.expected_terms),
    )


class CachedMetric:
    """A metric that computes each (sources, hypotheses, references) once (judge repeats)."""

    def __init__(self, metric: QualityMetric) -> None:
        self._metric = metric
        self.name = metric.name
        self.needs_reference = metric.needs_reference
        self._segments: dict[object, list[float]] = {}
        self._documents: dict[object, float] = {}
        self._lock = threading.Lock()

    @staticmethod
    def _key(
        sources: Sequence[str], hypotheses: Sequence[str], references: Sequence[str] | None
    ) -> object:
        return (
            tuple(sources),
            tuple(hypotheses),
            None if references is None else tuple(references),
        )

    def segments(
        self,
        sources: Sequence[str],
        hypotheses: Sequence[str],
        references: Sequence[str] | None,
    ) -> list[float]:
        key = self._key(sources, hypotheses, references)
        with self._lock:
            if key not in self._segments:
                self._segments[key] = self._metric.segments(sources, hypotheses, references)
            return list(self._segments[key])

    def document(
        self,
        sources: Sequence[str],
        hypotheses: Sequence[str],
        references: Sequence[str] | None,
    ) -> float:
        key = self._key(sources, hypotheses, references)
        with self._lock:
            if key not in self._documents:
                self._documents[key] = self._metric.document(sources, hypotheses, references)
            return self._documents[key]


def cached_metrics(metrics: Metrics) -> Metrics:
    """``metrics`` with every metric wrapped in `CachedMetric`."""

    def wrap(metric: QualityMetric | None) -> QualityMetric | None:
        return None if metric is None else CachedMetric(metric)

    return Metrics(
        chrf=CachedMetric(metrics.chrf),
        comet=wrap(metrics.comet),
        comet_qe=wrap(metrics.comet_qe),
        comet_reason=metrics.comet_reason,
    )


def spread(values: Sequence[float]) -> Spread | None:
    """Low, high and standard deviation of two or more values; None for fewer."""
    if len(values) < 2:
        return None
    return Spread(low=min(values), high=max(values), stdev=statistics.stdev(values))


def averaged(rows: Sequence[ItemScores]) -> ItemScores:
    """One row from the rows of N judge repeats of the same item (see the module docstring)."""
    first = rows[0]
    judged = [r for r in rows if r.mqm is not None]
    mqm = [r.mqm for r in judged if r.mqm is not None]
    # A repeat without the critic reweights overall to terminology and metric only, so it
    # never mixes with judged repeats.
    overall = [r.overall for r in judged or rows if r.overall is not None]
    translationese = [r.translationese for r in judged if r.translationese is not None]
    costs = [r.cost_usd for r in rows if r.cost_usd is not None]
    return first.model_copy(
        update={
            "mqm": statistics.fmean(mqm) if mqm else None,
            "overall": statistics.fmean(overall) if overall else None,
            "mqm_errors": {
                severity: statistics.fmean(r.mqm_errors.get(severity, 0.0) for r in judged)
                for severity in SEVERITIES
            }
            if judged
            else {},
            "translationese": statistics.fmean(translationese) if translationese else None,
            "cost_usd": sum(costs) if costs else None,
            "repeats": len(rows),
            "mqm_spread": spread(mqm),
            "overall_spread": spread(overall),
        }
    )


def item_scores(result: ItemResult, item: EvalItem, card: DocumentScorecard) -> ItemScores:
    """The text-free row of one scorecard."""
    mqm_errors = Counter(error.severity for error in card.errors if error.layer == "mqm")
    return ItemScores(
        item_id=result.item_id,
        variant=result.mode,
        pair=result.pair,
        doc_id=result.doc_id,
        source_words=card.source_words,
        english_words=english_words(item),
        failed_gates=[gate.gate for gate in card.gates if gate.passed is False],
        capped=card.capped,
        terminology=card.terminology_adherence.score,
        metric=card.metric.score,
        metric_name=card.metric_name,
        mqm=card.mqm.score,
        overall=card.overall.score,
        mqm_errors={severity: float(mqm_errors[severity]) for severity in SEVERITIES}
        if card.mqm.score is not None
        else {},
        translationese=None if card.translationese_count is None else card.translationese_count,
        cost_usd=card.usage.cost_usd,
    )


def unscored(result: ItemResult, item: EvalItem, reason: str = NOT_SCORED) -> ItemScores:
    return ItemScores(
        item_id=result.item_id,
        variant=result.mode,
        pair=result.pair,
        doc_id=result.doc_id,
        source_words=0,
        english_words=english_words(item),
        scored=False,
        reason=reason,
    )


def failure_reason(exc: BaseException) -> str:
    """Why scoring failed, without the error's message: it can quote the text scored."""
    status = getattr(exc, "status_code", None) or getattr(exc.__cause__, "status_code", None)
    return f"{SCORING_FAILED}: {type(exc).__name__}" + (f" (HTTP {status})" if status else "")


def score_with_retries(
    scorer: Scorer,
    request: ScoringRequest,
    backoff: RateLimitBackoff = DEFAULT_BACKOFF,
    sleep: Callable[[float], None] = time.sleep,
) -> DocumentScorecard:
    """`Scorer.score`, retrying a rate-limited critic call with eval's backoff."""
    retries = 0
    while True:
        try:
            return scorer.score(request)
        except Exception as exc:
            if not is_rate_limit(exc) or retries >= backoff.max_retries:
                raise
            sleep(backoff.delay(retries))
            retries += 1


def score_run(
    results: Sequence[ItemResult],
    items: Mapping[str, EvalItem],
    scorer: Scorer,
    *,
    concurrency: int = 1,
    repeats: int = 1,
    backoff: RateLimitBackoff = DEFAULT_BACKOFF,
    sleep: Callable[[float], None] = time.sleep,
    on_progress: Callable[[ItemScores], None] | None = None,
    tracer: Tracer | None = None,
    run_id: str | None = None,
) -> list[ItemScores]:
    """One `ItemScores` per result, in the run's order; untranslated items are unscored.

    With ``repeats`` > 1 each item is scored that many times and the rows averaged
    (`averaged`); give the scorer `cached_metrics` so the metric runs once per item.
    With a ``tracer`` (the scorer's), each item's `score` spans carry the run id, item id
    and variant, set inside the worker thread as `run_eval` does.
    """
    tracing = tracer or NoopTracer()
    if repeats < 1:
        raise ValueError(f"repeats must be at least 1, got {repeats}")

    def one(result: ItemResult) -> ItemScores:
        item = items[result.item_id]
        if result.hypothesis is None:
            row = unscored(result, item)
        else:
            request = scoring_request(result, item)
            rows: list[ItemScores] = []
            failures: list[Exception] = []
            metadata = {"item_id": item.id, "variant": result.mode}
            if run_id is not None:
                metadata["run_id"] = run_id
            for _ in range(repeats):
                try:
                    with tracing.trace_attributes(
                        session_id=run_id, tags=["eval-score"], metadata=metadata
                    ):
                        card = score_with_retries(scorer, request, backoff, sleep)
                except Exception as exc:  # kept per repeat: the run's other calls are paid
                    failures.append(exc)
                else:
                    rows.append(item_scores(result, item, card))
            if rows:
                row = averaged(rows).model_copy(update={"failed_repeats": len(failures)})
            else:
                row = unscored(result, item, failure_reason(failures[-1])).model_copy(
                    update={"failed_repeats": len(failures)}
                )
        if on_progress is not None:
            on_progress(row)
        return row

    if concurrency <= 1:
        return [one(result) for result in results]
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        return list(pool.map(one, results))


def _mean(values: Iterable[float | None]) -> tuple[float | None, int]:
    present = [v for v in values if v is not None]
    return (sum(present) / len(present) if present else None), len(present)


def _consistency(rows: Sequence[Mapping[str, Any]], variant: str, pair: str) -> float | None:
    """Terms rendered one way ÷ repeated terms over the documents of (variant, pair), in
    percent, from the eval manifest's `consistency` rows; None when no term repeats."""
    matching = [r for r in rows if r.get("variant") == variant and r.get("pair") == pair]
    terms = sum(int(r.get("terms", 0)) for r in matching)
    return 100 * sum(int(r.get("one_way", 0)) for r in matching) / terms if terms else None


def summarize_scores(
    scores: Sequence[ItemScores], consistency: Sequence[Mapping[str, Any]] = ()
) -> list[ScoreSummary]:
    """One summary per (variant, direction), sorted by direction then variant."""
    groups: dict[tuple[str, str], list[ItemScores]] = defaultdict(list)
    for row in scores:
        groups[(row.pair, row.variant)].append(row)
    summaries = []
    for (pair, variant), group in sorted(groups.items()):
        scored = [r for r in group if r.scored]
        with_mqm = [r for r in scored if r.mqm is not None]
        words = sum(r.english_words for r in with_mqm)
        terminology, terminology_items = _mean(r.terminology for r in scored)
        mqm, mqm_items = _mean(r.mqm for r in scored)
        costs = [r.cost_usd for r in scored if r.cost_usd is not None]

        def rate(severity: str, rows: list[ItemScores] = with_mqm, words: int = words) -> float:
            return WORDS_PER_RATE * sum(r.mqm_errors.get(severity, 0.0) for r in rows) / words

        names = sorted({r.metric_name for r in scored if r.metric_name})
        summaries.append(
            ScoreSummary(
                variant=variant,
                pair=pair,
                items=len(group),
                scored=len(scored),
                l1_failed_items=sum(bool(r.failed_gates) for r in scored),
                gate_failures={
                    gate: sum(gate in r.failed_gates for r in scored) for gate in GATE_NAMES
                },
                terminology_adherence=terminology,
                terminology_items=terminology_items,
                terminology_consistency=_consistency(consistency, variant, pair),
                metric=_mean(r.metric for r in scored)[0],
                metric_name=", ".join(names) or None,
                mqm=mqm,
                mqm_items=mqm_items,
                mqm_major_per_500_words=rate("major") if words else None,
                mqm_minor_per_500_words=rate("minor") if words else None,
                english_words=words,
                overall=_mean(r.overall for r in scored)[0],
                cost_usd=sum(costs) if costs else None,
                mqm_repeat_stdev=_mean(
                    r.mqm_spread.stdev if r.mqm_spread else None for r in scored
                )[0],
                overall_repeat_stdev=_mean(
                    r.overall_spread.stdev if r.overall_spread else None for r in scored
                )[0],
            )
        )
    return summaries


def run_glossary(repository: GlossaryRepository, items: Iterable[EvalItem]) -> list[GlossaryTerm]:
    """Every term an item's pair, locales and domain can use: the glossary an eval run loads,
    and what `eval-score` hashes to check it scores against the same one."""
    glossary: dict[str, GlossaryTerm] = {}
    for item in items:
        source, target = get_profile(item.source_lang), get_profile(item.target_lang)
        pair = LangPair(
            source_lang=source.code,
            target_lang=target.code,
            source_locale=item.source_locale or source.default_locale,
            target_locale=item.target_locale or target.default_locale,
        )
        glossary.update({t.term_id: t for t in repository.terms_for(pair, item.domain)})
    return list(glossary.values())


def glossary_sha256(terms: Iterable[GlossaryTerm]) -> str:
    """A content hash of the glossary terms a run used, whatever their source (PAR-201)."""
    rows = sorted(json.dumps(t.model_dump(), sort_keys=True, ensure_ascii=False) for t in terms)
    return hashlib.sha256("\n".join(rows).encode("utf-8")).hexdigest()


def write_scorecards(
    run_dir: Path,
    scores: Sequence[ItemScores],
    summaries: Sequence[ScoreSummary],
    config: Mapping[str, Any],
) -> None:
    """Write `scorecards.jsonl` and `scorecard.json` into ``run_dir``."""
    (run_dir / SCORECARDS_NAME).write_text(
        "".join(row.model_dump_json() + "\n" for row in scores), encoding="utf-8", newline="\n"
    )
    record = {**config, "summary": [s.model_dump() for s in summaries]}
    (run_dir / SCORECARD_NAME).write_text(
        json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )


def load_scores(run_dir: Path) -> list[ItemScores]:
    """The `scorecards.jsonl` of a run scored with `eval-score`."""
    path = run_dir / SCORECARDS_NAME
    return [
        ItemScores.model_validate_json(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def load_scorecard(run_dir: Path) -> dict[str, Any]:
    """The `scorecard.json` of a run scored with `eval-score`."""
    loaded: dict[str, Any] = json.loads((run_dir / SCORECARD_NAME).read_text(encoding="utf-8"))
    return loaded
