"""The scorecard data model shared by every scorer, the storage and the API (PAR-189).

Fields marked *response only* carry customer text (a span, an explanation, a value from
the text). They are returned to the caller and never stored: `scoring/storage.py` writes
scores, gate results and error metadata only.
"""

from typing import Annotated, Literal, Self, get_args

from pydantic import BaseModel, BeforeValidator, Field, model_validator

from parlance.domains import DEFAULT_DOMAIN, normalize_domain
from parlance.models import DOMAIN_DESCRIPTION, LanguageTag, MqmSeverity, Usage

GateName = Literal["facts", "negation", "identifiers", "omission", "format"]
GATE_NAMES: tuple[GateName, ...] = get_args(GateName)
# The weighted layers of the overall score (keys of `Settings.scoring_weights`).
LayerName = Literal["mqm", "terminology", "metric"]
LAYER_NAMES: tuple[LayerName, ...] = get_args(LayerName)
ErrorLayer = Literal["gate", "mqm"]

Score = Annotated[float, Field(ge=0.0, le=100.0)]
# The database stores a domain in a String(64) column.
ScoringDomain = Annotated[
    Annotated[str, Field(max_length=64)] | None, BeforeValidator(normalize_domain)
]


class InlineTerm(BaseModel):
    """A glossary entry sent with a scoring request (source term -> approved target term)."""

    source_term: str = Field(min_length=1)
    target_term: str = Field(min_length=1)
    forbidden_variants: list[str] = Field(default_factory=list)


class ScoringRequest(BaseModel):
    """A translation to score: source, translation and, optionally, a reference."""

    source_text: str = Field(min_length=1)
    translation_text: str = Field(min_length=1)
    reference_text: str | None = Field(
        default=None, description="A human reference translation; enables COMET and chrF."
    )
    source_lang: LanguageTag
    target_lang: LanguageTag
    source_locale: LanguageTag | None = None
    target_locale: LanguageTag | None = None
    domain: ScoringDomain = Field(default=DEFAULT_DOMAIN, description=DOMAIN_DESCRIPTION)
    glossary: list[InlineTerm] | None = Field(
        default=None,
        description="Glossary for this request; replaces the stored glossary of the domain.",
    )
    expected_terms: list[str] | None = Field(
        default=None,
        description=(
            "Term ids of the stored glossary that the source is labelled with (an eval item's "
            "labels). When given, L2 counts these terms and does not match the glossary "
            "against the source; an empty list means no term. Not with an inline glossary."
        ),
    )

    @model_validator(mode="after")
    def _labels_name_stored_terms(self) -> Self:
        if self.expected_terms is not None and self.glossary is not None:
            raise ValueError("expected_terms names stored glossary terms: not with a glossary")
        return self


class LayerScore(BaseModel):
    """One layer's score (0-100), or ``None`` with the reason it did not run (never 0)."""

    score: Score | None = None
    reason: str | None = None

    @model_validator(mode="after")
    def _score_or_reason(self) -> Self:
        if (self.score is None) == (self.reason is None):
            raise ValueError("a layer has a score or, when it did not run, a reason")
        return self

    @classmethod
    def of(cls, score: float) -> "LayerScore":
        return cls(score=score)

    @classmethod
    def missing(cls, reason: str) -> "LayerScore":
        return cls(reason=reason)


class GateEvidence(BaseModel):
    """Why a gate failed: what kind of problem, in which segment."""

    kind: str  # e.g. "missing", "extra", "calendar", "negation", "placeholder"
    segment_index: int | None = None  # scoring unit; None = the document as a whole
    text: str | None = None  # response only: the value or span concerned


class GateResult(BaseModel):
    """An L1 hard gate: pass, fail (critical) or not run (``passed`` None, with a reason)."""

    gate: GateName
    passed: bool | None
    reason: str | None = None
    severity: Literal["critical"] = "critical"
    evidence: list[GateEvidence] = Field(default_factory=list)

    @model_validator(mode="after")
    def _not_run_has_reason(self) -> Self:
        if self.passed is None and self.reason is None:
            raise ValueError("a gate that did not run needs a reason")
        return self


class ScoredError(BaseModel):
    """One error on the scorecard: a failed gate's evidence or an MQM annotation."""

    segment_index: int | None
    layer: ErrorLayer
    category: str  # a gate name, or an MQM category
    subtype: str | None = None  # e.g. "translationese"
    severity: MqmSeverity
    span: str | None = None  # response only
    explanation: str | None = None  # response only


class SegmentScore(BaseModel):
    """The scorecard of one scoring unit (an aligned group of source segments)."""

    index: int
    source_indices: list[int]  # source sentences (segmentation.segment order)
    target_indices: list[int]  # translation sentences aligned to them
    reference_indices: list[int] = Field(default_factory=list)
    source_words: int
    gates: list[GateResult] = Field(default_factory=list)
    terminology: LayerScore
    metric: LayerScore
    mqm: LayerScore
    translationese_count: int | None = None  # None when the MQM layer did not run
    errors: list[ScoredError] = Field(default_factory=list)
    overall: LayerScore


class DocumentScorecard(BaseModel):
    """The scorecard of a whole translation, with its segments."""

    source_lang: str
    target_lang: str
    domain: str | None
    has_reference: bool
    source_words: int
    segments: list[SegmentScore]
    gates: list[GateResult]
    terminology: LayerScore
    terminology_adherence: LayerScore
    terminology_consistency: LayerScore
    metric: LayerScore  # the metric the overall score uses: COMET/COMET-QE, else chrF
    metric_name: str | None = None
    chrf: LayerScore
    comet: LayerScore  # COMET with a reference, COMET-QE without
    comet_model: str | None = None
    mqm: LayerScore
    translationese_count: int | None = None
    dropped_annotations: int = 0
    critic_model: str | None = None
    critique_template: str | None = None
    errors: list[ScoredError] = Field(default_factory=list)
    overall: LayerScore
    capped: bool = False  # a critical gate failed, so overall is `critical_cap`
    weights: dict[str, float]
    critical_cap: float
    usage: Usage = Field(default_factory=Usage)
    warnings: list[str] = Field(default_factory=list)

    def gate(self, name: GateName) -> GateResult | None:
        """The document-level result of gate ``name``, if it is on the scorecard."""
        return next((gate for gate in self.gates if gate.gate == name), None)


class ScoreResponse(BaseModel):
    """`POST /score`: the stored scorecard's id and the full scorecard."""

    id: int
    scorecard: DocumentScorecard
