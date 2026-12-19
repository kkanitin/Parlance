"""The scorer (PAR-195): a scoring request in, a scorecard out. Measures only.

`Scorer.score` aligns the translation (and a reference) to the source, runs the L1 gates,
L2 terminology, L3 metric and L4 MQM critic on each scoring unit, then aggregates
(`scoring/aggregate.py`). Back-ends are injected through the constructor: the glossary,
the critic (None: no MQM layer), the metrics and a tracer. It never changes a prompt,
model, weight or translation.

Errors: an unknown language is `UnknownLanguageError` (a `RequestError`, HTTP 422); a
rate-limited critic call is raised as `ModelCallError` so a caller can retry; any other
critic failure leaves MQM None with a warning.
"""

import time
from collections import Counter
from collections.abc import Mapping, Sequence

from parlance.glossary.repository import GlossaryRepository
from parlance.models import LangPair
from parlance.pipeline.runner import ModelCallError
from parlance.profiles import LanguageProfile, get_profile
from parlance.refine.critic import MqmCritic
from parlance.scoring.aggregate import document_overall, segment_overall
from parlance.scoring.alignment import Alignment, ScoringUnit, align, scoring_units
from parlance.scoring.gates import GateInput, GateRun, run_gates
from parlance.scoring.metrics import Metrics, MetricScores, score_metrics
from parlance.scoring.models import (
    DocumentScorecard,
    GateResult,
    ScoredError,
    ScoringRequest,
    SegmentScore,
)
from parlance.scoring.mqm import (
    CRITIQUE_CALL_FAILED,
    NO_CRITIC,
    MqmScores,
    not_run,
    score_mqm,
    target_words,
)
from parlance.scoring.terminology import INLINE_DOMAIN, inline_repository, score_terminology
from parlance.tracing import NoopTracer, Tracer
from parlance.translators.base import is_rate_limit

CRITIQUE_CALL_FAILED_WARNING = "critique call failed ({error}); no MQM score"


class Scorer:
    """Scores translations with fixed weights; one instance serves many requests."""

    def __init__(
        self,
        *,
        glossary: GlossaryRepository,
        critic: MqmCritic | None,
        metrics: Metrics,
        weights: Mapping[str, float],
        severity_weights: Mapping[str, float],
        terminology_weights: Mapping[str, float],
        critical_cap: float,
        tracer: Tracer | None = None,
    ) -> None:
        self._glossary = glossary
        self._critic = critic
        self._metrics = metrics
        self._weights = dict(weights)
        self._severity_weights = dict(severity_weights)
        self._terminology_weights = dict(terminology_weights)
        self._cap = critical_cap
        self._tracer = tracer or NoopTracer()

    def score(self, request: ScoringRequest) -> DocumentScorecard:
        """The scorecard of ``request``'s translation (see the module docstring)."""
        with self._tracer.span("score") as span:
            source = get_profile(request.source_lang)  # UnknownLanguageError: a 422
            target = get_profile(request.target_lang)
            pair = LangPair(
                source_lang=source.code,
                target_lang=target.code,
                source_locale=request.source_locale or source.default_locale,
                target_locale=request.target_locale or target.default_locale,
            )
            alignment = align(request.source_text, request.translation_text, source, target)
            reference = (
                align(request.source_text, request.reference_text, source, target)
                if request.reference_text is not None
                else None
            )
            units = scoring_units(alignment, reference)
            data = GateInput(
                source_text=request.source_text,
                target_text=request.translation_text,
                source_profile=source,
                target_profile=target,
                alignment=alignment,
                units=units,
            )
            gates = run_gates(data)
            sources = [data.unit_source(unit) for unit in units]
            translations = [data.unit_target(unit) for unit in units]
            card = self._scorecard(
                request=request,
                pair=pair,
                source=source,
                target=target,
                alignment=alignment,
                reference=reference,
                units=units,
                gates=gates,
                sources=sources,
                translations=translations,
            )
            span.update(
                source_lang=source.code,
                target_lang=target.code,
                segments=len(units),
                gates_failed=[g.gate for g in card.gates if g.passed is False],
                capped=card.capped,
                warnings=list(card.warnings),
            )
            return card

    def _scorecard(
        self,
        *,
        request: ScoringRequest,
        pair: LangPair,
        source: LanguageProfile,
        target: LanguageProfile,
        alignment: Alignment,
        reference: Alignment | None,
        units: Sequence[ScoringUnit],
        gates: GateRun,
        sources: Sequence[str],
        translations: Sequence[str],
    ) -> DocumentScorecard:
        inline = request.glossary is not None
        glossary = (
            inline_repository(request.glossary or [], source, target) if inline else self._glossary
        )
        terminology = score_terminology(
            source_text=request.source_text,
            target_text=request.translation_text,
            units=[
                ([alignment.source[i].text for i in unit.source_indices], text)
                for unit, text in zip(units, translations, strict=True)
            ],
            pair=pair,
            domain=INLINE_DOMAIN if inline else request.domain,
            glossary=glossary,
            source=source,
            target=target,
            weights=self._terminology_weights,
            labels=request.expected_terms,
        )
        references = (
            [
                target.sentence_separator.join(
                    reference.target[j].text for j in unit.reference_indices
                )
                for unit in units
            ]
            if reference is not None
            else None
        )
        metrics = score_metrics(self._metrics, sources, translations, references)
        mqm = self._mqm(pair, source, target, sources, translations)

        source_words = [target_words(text, source) for text in sources]
        segments: list[SegmentScore] = []
        errors: list[ScoredError] = []
        for number, unit in enumerate(units):
            unit_gates = gates.units[number]
            layers = {
                "mqm": mqm.units[number],
                "terminology": terminology.units[number],
                "metric": metrics.units[number],
            }
            overall, _capped = segment_overall(layers, unit_gates, self._weights, self._cap)
            unit_errors = _gate_errors(unit_gates) + [
                e for e in mqm.errors if e.segment_index == number
            ]
            errors.extend(unit_errors)
            segments.append(
                SegmentScore(
                    index=number,
                    source_indices=list(unit.source_indices),
                    target_indices=list(unit.target_indices),
                    reference_indices=list(unit.reference_indices),
                    source_words=source_words[number],
                    gates=unit_gates,
                    terminology=terminology.units[number],
                    metric=metrics.units[number],
                    mqm=mqm.units[number],
                    translationese_count=mqm.translationese_units[number],
                    errors=unit_errors,
                    overall=overall,
                )
            )
        errors.extend(_gate_errors(gates.document, document_only=True))
        overall, capped = document_overall(
            [(s.overall, s.source_words) for s in segments], gates.document, self._cap
        )
        return DocumentScorecard(
            source_lang=source.code,
            target_lang=target.code,
            domain=request.domain,
            has_reference=reference is not None,
            source_words=sum(source_words),
            segments=segments,
            gates=gates.document,
            terminology=terminology.document,
            terminology_adherence=terminology.adherence,
            terminology_consistency=terminology.consistency,
            metric=metrics.document,
            metric_name=metrics.name,
            chrf=metrics.chrf,
            comet=metrics.comet,
            comet_model=metrics.comet_model,
            mqm=mqm.document,
            translationese_count=mqm.translationese,
            dropped_annotations=mqm.dropped,
            critic_model=mqm.critic_model,
            critique_template=mqm.template_id,
            errors=errors,
            overall=overall,
            capped=capped,
            weights=self._weights,
            critical_cap=self._cap,
            usage=mqm.usage,
            warnings=_warnings(terminology.warnings, metrics, mqm),
        )

    def _mqm(
        self,
        pair: LangPair,
        source: LanguageProfile,
        target: LanguageProfile,
        sources: Sequence[str],
        translations: Sequence[str],
    ) -> MqmScores:
        """Critique the units that have a translation, in one call."""
        if self._critic is None:
            return not_run(len(translations), NO_CRITIC)
        sent = [number for number, text in enumerate(translations) if text.strip()]
        pairs = [(sources[number], translations[number]) for number in sent]
        # The judge's critique, not the refine feature's (`stage` for OpenTelemetry, PAR-216).
        with self._tracer.span(
            "critique", kind="generation", stage="judge", segments=len(pairs)
        ) as span:
            span.record_content(input=[{"source": s, "translation": t} for s, t in pairs])
            started = time.perf_counter()
            try:
                critique = self._critic.critique(
                    pairs, source, target, pair.source_locale, pair.target_locale
                )
            except Exception as exc:  # provider SDKs raise many types
                if is_rate_limit(exc):
                    raise ModelCallError(f"{type(exc).__name__}: {exc}") from exc
                span.update(error=type(exc).__name__)
                return not_run(
                    len(translations),
                    CRITIQUE_CALL_FAILED.format(error=type(exc).__name__),
                    [CRITIQUE_CALL_FAILED_WARNING.format(error=type(exc).__name__)],
                )
            finally:
                span.update(latency_ms=round((time.perf_counter() - started) * 1000))
            found = [error for segment in critique.errors for error in segment]
            span.record_content(output=[[e.model_dump() for e in s] for s in critique.errors])
            span.record_usage(critique.model, critique.usage)
            span.update(
                parsed=critique.parsed,
                annotations=len(found),
                annotations_by_category=dict(Counter(e.category for e in found)),
                annotations_by_severity=dict(Counter(e.severity for e in found)),
                translationese=sum(e.subtype == "translationese" for e in found),
                dropped=critique.dropped,
            )
        return score_mqm(critique, sent, translations, target, self._severity_weights)


def _gate_errors(gates: Sequence[GateResult], *, document_only: bool = False) -> list[ScoredError]:
    """A failed gate's evidence as critical errors (``document_only``: no segment index)."""
    return [
        ScoredError(
            segment_index=evidence.segment_index,
            layer="gate",
            category=gate.gate,
            subtype=evidence.kind[:32],
            severity="critical",
            span=evidence.text,
        )
        for gate in gates
        if gate.passed is False
        for evidence in gate.evidence
        if not document_only or evidence.segment_index is None
    ]


def _warnings(terminology: Sequence[str], metrics: MetricScores, mqm: MqmScores) -> list[str]:
    return list(dict.fromkeys([*terminology, *metrics.warnings, *mqm.warnings]))
