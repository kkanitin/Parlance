"""Fakes and a builder for scorer tests (PAR-195): offline and torch-free."""

import json
from collections.abc import Sequence

from parlance.config import (
    DEFAULT_MQM_SEVERITY_WEIGHTS,
    DEFAULT_SCORING_WEIGHTS,
    DEFAULT_TERMINOLOGY_WEIGHTS,
    PACKAGED_PROMPTS,
)
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.refine.critic import MqmCritic
from parlance.scoring.metrics import ChrfMetric, Metrics
from parlance.scoring.scorer import Scorer
from parlance.tracing import Tracer
from tests.fakes import ScriptedChatModel


class FakeMetric:
    """A COMET stand-in: every segment scores ``score``."""

    def __init__(self, score: float = 80.0, *, needs_reference: bool) -> None:
        self.score = score
        self.needs_reference = needs_reference
        self.model_name = "fake/comet" if needs_reference else "fake/comet-qe"
        self.name = f"{'comet' if needs_reference else 'comet-qe'}:{self.model_name}"

    def segments(
        self,
        sources: Sequence[str],
        hypotheses: Sequence[str],
        references: Sequence[str] | None,
    ) -> list[float]:
        return [self.score for _ in hypotheses]

    def document(
        self,
        sources: Sequence[str],
        hypotheses: Sequence[str],
        references: Sequence[str] | None,
    ) -> float:
        return self.score


def clean_critique(user: str) -> str:
    """A critic answer with no error for every numbered pair in the prompt."""
    count = user.count("TRANSLATION:")
    return json.dumps({"segments": [{"n": n, "errors": []} for n in range(1, count + 1)]})


def fake_metrics(score: float = 80.0) -> Metrics:
    return Metrics(
        chrf=ChrfMetric(),
        comet=FakeMetric(score, needs_reference=True),
        comet_qe=FakeMetric(score, needs_reference=False),
    )


def build_scorer(
    critic_reply: str | None = None,
    *,
    metrics: Metrics | None = None,
    glossary: InMemoryGlossaryRepository | None = None,
    tracer: Tracer | None = None,
    critic_model: ScriptedChatModel | None = None,
) -> Scorer:
    """A scorer on fakes: a scripted critique.v2 critic (clean by default), fake COMET."""
    chat = critic_model or ScriptedChatModel(
        critic_reply if critic_reply is not None else clean_critique, name="fake/critic"
    )
    return Scorer(
        glossary=glossary or InMemoryGlossaryRepository(),
        critic=MqmCritic(chat, PACKAGED_PROMPTS, "v2"),
        metrics=metrics or fake_metrics(),
        weights=DEFAULT_SCORING_WEIGHTS,
        severity_weights=DEFAULT_MQM_SEVERITY_WEIGHTS,
        terminology_weights=DEFAULT_TERMINOLOGY_WEIGHTS,
        critical_cap=0.0,
        tracer=tracer,
    )
