"""L4 MQM score from the LLM judge's annotations (PAR-194).

The critic (`refine/critic.py: MqmCritic`, PAR-164, via LiteLLM) annotates errors with
`critique.v2`: categories accuracy, terminology, fluency, style and locale, severities
minor, major and critical, and a `translationese` subtype of fluency and style. Then,
per scoring unit and for the document:

    penalty = sum of the severity weights (`Settings.mqm_severity_weights`: 1 / 5 / 25)
    MQM     = max(0, 100 - penalty x 100 / target words)

Target words are the target profile's `tokenize` tokens with a letter or digit, never a
whitespace split (Thai and Japanese have no spaces). Translationese annotations count in
the penalty like any other error and are also counted on their own
(`translationese_count`, read by PAR-217). An unusable answer (`parsed=False`) gives
MQM None with `CRITIQUE_FAILED_WARNING`, never 100; dropped annotations are counted.
A unit with no translation is not sent to the critic: its MQM is None.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from parlance.models import MqmError, Usage
from parlance.profiles import LanguageProfile
from parlance.refine.critic import CRITIQUE_FAILED_WARNING, Critique
from parlance.scoring.models import LayerScore, ScoredError

NO_TRANSLATION = "no translation in this segment"
NO_WORDS = "no words in the translation"
CRITIQUE_FAILED = "the critic's answer was unusable"
CRITIQUE_CALL_FAILED = "the critic call failed: {error}"
NO_CRITIC = "no critic configured"


def target_words(text: str, profile: LanguageProfile) -> int:
    """Words of ``text``: the profile's tokens that have a letter or a digit."""
    return sum(1 for token in profile.tokenize(text) if any(c.isalnum() for c in token))


def penalty(errors: Sequence[MqmError], weights: Mapping[str, float]) -> float:
    """Sum of the severity weights of ``errors``."""
    return sum(weights[error.severity] for error in errors)


def mqm_score(points: float, words: int) -> float:
    """100 - normalised penalty, floored at 0 (``words`` > 0)."""
    return max(0.0, 100.0 - points * 100.0 / words)


@dataclass(frozen=True)
class MqmScores:
    """The MQM layer of a scorecard."""

    units: list[LayerScore]
    document: LayerScore
    translationese_units: list[int | None]
    translationese: int | None
    errors: list[ScoredError]
    dropped: int = 0
    usage: Usage = field(default_factory=Usage)
    warnings: list[str] = field(default_factory=list)
    critic_model: str | None = None
    template_id: str | None = None


def not_run(units: int, reason: str, warnings: Sequence[str] = ()) -> MqmScores:
    """The MQM layer when the critic did not run or its answer was unusable."""
    missing = LayerScore.missing(reason)
    return MqmScores(
        units=[missing] * units,
        document=missing,
        translationese_units=[None] * units,
        translationese=None,
        errors=[],
        warnings=list(warnings),
    )


def score_mqm(
    critique: Critique,
    sent: Sequence[int],
    translations: Sequence[str],
    target: LanguageProfile,
    weights: Mapping[str, float],
) -> MqmScores:
    """Score a critique of the units ``sent`` (indices into ``translations``).

    ``critique.errors[k]`` are the errors of unit ``sent[k]``; units not sent have no
    translation and get None.
    """
    units = len(translations)
    if not critique.parsed:
        scores = not_run(units, CRITIQUE_FAILED, [CRITIQUE_FAILED_WARNING])
        return _with_call(scores, critique)
    by_unit: dict[int, list[MqmError]] = dict(zip(sent, critique.errors, strict=True))
    unit_scores: list[LayerScore] = []
    translationese: list[int | None] = []
    errors: list[ScoredError] = []
    total_points, total_words = 0.0, 0
    for number, text in enumerate(translations):
        if number not in by_unit:
            unit_scores.append(LayerScore.missing(NO_TRANSLATION))
            translationese.append(None)
            continue
        found = by_unit[number]
        words = target_words(text, target)
        points = penalty(found, weights)
        total_points += points
        total_words += words
        unit_scores.append(
            LayerScore.of(mqm_score(points, words)) if words else LayerScore.missing(NO_WORDS)
        )
        translationese.append(sum(error.subtype == "translationese" for error in found))
        errors.extend(
            ScoredError(
                segment_index=number,
                layer="mqm",
                category=error.category,
                subtype=error.subtype,
                severity=error.severity,
                span=error.span,
                explanation=error.explanation or None,
            )
            for error in found
        )
    document = (
        LayerScore.of(mqm_score(total_points, total_words))
        if total_words
        else LayerScore.missing(NO_WORDS if by_unit else NO_TRANSLATION)
    )
    scores = MqmScores(
        units=unit_scores,
        document=document,
        translationese_units=translationese,
        translationese=sum(count for count in translationese if count is not None),
        errors=errors,
        warnings=list(critique.warnings),
    )
    return _with_call(scores, critique)


def _with_call(scores: MqmScores, critique: Critique) -> MqmScores:
    return MqmScores(
        units=scores.units,
        document=scores.document,
        translationese_units=scores.translationese_units,
        translationese=scores.translationese,
        errors=scores.errors,
        dropped=critique.dropped,
        usage=critique.usage,
        warnings=scores.warnings,
        critic_model=critique.model,
        template_id=critique.template_id,
    )
