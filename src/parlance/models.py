"""Core domain models shared by every pipeline stage.

These are deliberately language-agnostic: nothing here knows about Thai or
English. Language-specific behaviour lives in `parlance.profiles`.
"""

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    computed_field,
    model_validator,
)

from parlance.domains import DEFAULT_DOMAIN, normalize_domain
from parlance.profiles.facts import Fact, FactKind
from parlance.profiles.translationese import GENRE_KEY

# A language code or locale in a request (`th`, `th-TH`, `ja-JP-u-ca-japanese`): letters,
# digits and hyphens only, so no request value can carry a quote, separator or line
# break into a header or file name (PAR-139). Empty passes, so the profile lookup still
# gives its clearer "No profile for ''" message. The API checks it before any work.
LanguageTag = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9-]*$", max_length=64)]

# A request's domain: blank or null means no domain (`parlance.domains`).
RequestDomain = Annotated[str | None, BeforeValidator(normalize_domain)]
# The document's genre: a key such as `legislation`; blank or null means not said. A value
# that cannot be a key ("Statute law") is refused: it would match no entry.
RequestGenre = Annotated[
    Annotated[str, StringConstraints(pattern=f"^(?:{GENRE_KEY.pattern})$", max_length=64)] | None,
    BeforeValidator(normalize_domain),
]
GENRE_DESCRIPTION = (
    "What kind of text the document is, as a key of the target language's genre "
    "conventions, e.g. `legislation` or `general_prose` (`profiles/translationese`): "
    "lowercase letters, digits and underscores. Used with the `language_pack` feature, "
    "to choose the native excerpt and to say in the naturalize prompts what the text is; with "
    "`genre_conventions` and `genre_rewrite`, for the genre's set phrases and native excerpts "
    "in the translate and the naturalize prompt; and "
    "with `locale_formatting`, for the genre's digits and list-item ending, which is on by "
    "default for a named LLM mode (`genre_defaults`). A genre the "
    "language has no entry for gets its general patterns, no excerpt and no formatting. "
    "`warnings` says when it has no effect or no entry."
)
DOMAIN_DESCRIPTION = (
    "Domain whose glossary, translation memory and register wording apply, e.g. "
    f"`{DEFAULT_DOMAIN}` (the default when omitted, and the best-supported domain). "
    "`null` or an empty string means no domain: general text, translated with no glossary "
    "or memory and neutral register wording. Any other name selects that domain's data "
    "and works even when it has none."
)


# The fact check's report (PAR-156). The comparison itself is `parlance.fact_check`; the
# report lives here because `TranslationResult` and `SegmentSignals` carry it.
IssueKind = Literal["missing", "extra", "currency", "calendar"]


class FactMention(BaseModel):
    """A fact as written on one side."""

    kind: FactKind
    text: str
    currency: str | None = None
    # Its language-neutral values ("n:100000", "y:1992"), so a segment's issue can be
    # matched with the whole document's (`parlance.quality.confidence`).
    values: list[str] = Field(default_factory=list)

    @classmethod
    def of(cls, fact: Fact) -> "FactMention":
        return cls(
            kind=fact.kind,
            text=fact.text,
            currency=fact.currency,
            values=sorted(f"{name}:{value}" for name, value in fact.keys),
        )


class FactIssue(BaseModel):
    """Something a reviewer must check: the fact concerned and why."""

    kind: IssueKind
    # The source fact for missing and currency issues, the translation's for extra and
    # calendar issues.
    fact: FactMention
    message: str


class FactReport(BaseModel):
    """Facts of one source and its translation, and what does not agree."""

    source_facts: list[FactMention] = Field(default_factory=list)
    target_facts: list[FactMention] = Field(default_factory=list)
    issues: list[FactIssue] = Field(default_factory=list)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def ok(self) -> bool:
        return not self.issues

    def reasons(self) -> list[str]:
        """One line per issue, for a needs-review flag."""
        return [issue.message for issue in self.issues]


class Mode(StrEnum):
    """Translation modes compared in evaluation."""

    PLAIN = "plain"  # bare LLM call, no context
    GLOSSARY = "glossary"  # + glossary terms injected into the prompt
    FULL = "full"  # + register, document context, translation-memory examples
    GOOGLE = "google"  # Google Cloud Translation baseline (no LLM)
    DEEPL = "deepl"  # DeepL API baseline (no LLM, PAR-203)
    # Leave-one-out ablations: `full` with exactly one feature switched off. Their
    # feature sets are derived from `full` in `pipeline/modes.py`, never hand-copied.
    FULL_MINUS_DOMAIN = "full-minus-domain"
    FULL_MINUS_GLOSSARY = "full-minus-glossary"
    FULL_MINUS_REGISTER = "full-minus-register"
    FULL_MINUS_CONTEXT = "full-minus-context"
    FULL_MINUS_MEMORY = "full-minus-memory"
    # `full` plus the document summary and the window of neighbouring text (ADR 0013): the
    # default for whole-document translation, where PAR-177 measured them.
    DOCUMENT = "document"


class LangPair(BaseModel, frozen=True):
    """A directed language pair with locales, e.g. en-GB -> th-TH.

    Glossary and translation memory are keyed by (LangPair, domain).
    """

    source_lang: str
    target_lang: str
    source_locale: str
    target_locale: str

    def __str__(self) -> str:
        return f"{self.source_locale}->{self.target_locale}"


class Segment(BaseModel):
    """One translatable unit (usually a sentence) plus where it came from."""

    index: int
    text: str
    block_index: int = 0  # which source block (paragraph/heading/cell) it belongs to
    block_kind: str = "paragraph"  # heading | clause | paragraph | table_cell
    block_path: list[str] = Field(default_factory=list)  # e.g. ["Section 4", "Clause 4.2"]


class GlossaryTerm(BaseModel):
    """One approved, one-directional terminology entry."""

    term_id: str
    source_lang: str
    target_lang: str
    source_locale: str | None = None  # None = applies to every locale of the language
    target_locale: str | None = None
    domain: str
    source_term: str
    target_term: str
    forbidden_variants: list[str] = Field(default_factory=list)
    notes: str = ""


DefinedTermOrigin = Literal["glossary", "proposed"]


class DefinedTerm(BaseModel):
    """A term the document defines and the one rendering it gets throughout (PAR-172).

    ``origin`` is "glossary" when the approved glossary gives the rendering (it always
    wins) and "proposed" when the translator model proposed it for this document.
    """

    source_term: str
    target_term: str
    origin: DefinedTermOrigin


class GlossaryHit(BaseModel):
    """A glossary term found in source text."""

    term: GlossaryTerm
    start: int
    end: int
    fuzzy_score: float = 100.0  # 100 = exact (normalized) match


ReviewAction = Literal["approved", "corrected"]


class ReviewProvenance(BaseModel, frozen=True):
    """Who reviewed a translation memory entry, when, and what the machine had said."""

    reviewer: str = Field(min_length=1)
    reviewed_at: datetime
    action: ReviewAction  # approved as-is, or corrected by the reviewer
    machine_output: str | None = None  # the translation the reviewer saw, when known
    request_id: str | None = None  # the translate run/request the segment came from


class TranslationMemoryEntry(BaseModel):
    """One approved, one-directional segment translation stored in the memory.

    ``origin="reviewed"`` entries come only from an explicit approve/correct action
    (`translation_memory.review`) and always carry ``review`` provenance; other
    origins never do.
    """

    source_lang: str
    target_lang: str
    source_locale: str
    target_locale: str
    domain: str
    source_text: str
    target_text: str
    origin: Literal["public", "synthetic", "reviewed"]
    review: ReviewProvenance | None = None

    @model_validator(mode="after")
    def _provenance_matches_origin(self) -> Self:
        if self.origin == "reviewed" and self.review is None:
            raise ValueError("a reviewed entry needs review provenance (reviewer, time, action)")
        if self.origin != "reviewed" and self.review is not None:
            raise ValueError(f"review provenance is only for reviewed entries, not {self.origin!r}")
        return self


class TranslationMemoryMatch(BaseModel):
    """A previously approved translation similar to the current segment."""

    source_text: str
    target_text: str
    score: float  # 0..1, higher is more similar


# `locale` (number, date and address formats, punctuation and spacing conventions of the
# target locale) exists from critique.v2 on (PAR-194); `refine.critic` keeps v1 to its four.
MqmCategory = Literal["accuracy", "terminology", "fluency", "style", "locale"]
MqmSeverity = Literal["minor", "major", "critical"]
# A subtype of a fluency or style error (critique.v2): translationese, wording that copies
# the source's structure instead of reading as written in the target language.
MqmSubtype = Literal["translationese"]


# Which segments the refine pass reviews (PAR-166): every one, or only those the
# needs-review flag marks on the draft.
RefineScope = Literal["all", "needs_review"]


class MqmError(BaseModel):
    """One error an MQM critic found in a segment's draft translation (PAR-164)."""

    model_config = ConfigDict(extra="ignore")

    span: str  # verbatim from the segment's draft (whitespace flattened as sent)
    category: MqmCategory
    severity: MqmSeverity
    explanation: str = ""
    # Left out of dumps when None, so annotations from critique.v1 serialise as before.
    subtype: MqmSubtype | None = Field(default=None, exclude_if=lambda value: value is None)


class TermReport(BaseModel):
    """Post-check outcome: which required glossary terms made it into the output."""

    hit: list[str] = Field(default_factory=list)  # term_ids rendered with the approved target
    missed: list[str] = Field(default_factory=list)  # term_ids whose target term is absent
    # term_ids where a banned variant appears in the output
    forbidden_used: list[str] = Field(default_factory=list)

    @property
    def accuracy(self) -> float | None:
        """Share of checked terms that were hit; None when nothing was checked."""
        total = len(self.hit) + len(self.missed)
        return None if total == 0 else len(self.hit) / total


class SegmentSignals(BaseModel):
    """Risk signals for one source segment, collected without an extra model call (PAR-64).

    They say why a segment might be wrong; `parlance.quality.confidence` turns them into a
    confidence score and a needs-review flag.
    """

    index: int
    source: str
    # The segment's own translation; None when the model broke the `[n]` numbering, so no
    # translation can be tied to this segment.
    translation: str | None = None
    # Glossary terms found in this segment's source, checked on its translation; None
    # without a translation. The document-level `TranslationResult.terms` stays the record.
    terms: TermReport | None = None
    # Numbers, amounts, IDs and dates of this segment's source checked on its translation
    # (PAR-160); None without a translation and in results written before.
    facts: FactReport | None = None
    # Best translation memory match for this segment and how many were found (before the
    # prompt's deduplicated top-n); 0.0 and 0 when nothing passed the minimum score.
    # None when the memory feature is off.
    memory_best_score: float | None = None
    memory_matches: int | None = None
    warnings: list[str] = Field(default_factory=list)  # e.g. numbering lost, transcription
    # Reference-free quality estimate (PAR-65), 0..1 with the judge's reason; None when
    # the estimate is off or gave nothing for this segment.
    quality_score: float | None = None
    quality_reason: str | None = None
    # The decision (PAR-66, `parlance.quality.confidence`): None in results written before.
    confidence: float | None = None
    needs_review: bool | None = None
    reasons: list[str] = Field(default_factory=list)  # why it needs review; empty if not
    # Refine pass (PAR-166): the critic's annotations of this segment's draft (None when it
    # was not critiqued, or the critic's answer was unusable; [] = no error found), and
    # the draft its translation replaced (None when it was not refined).
    critique: list[MqmError] | None = None
    draft: str | None = None


class ReviewSummary(BaseModel):
    """Document-level count of segments that need a human (PAR-66)."""

    flagged: int
    total: int
    threshold: float  # confidence below this needs review


class TranslationRequest(BaseModel):
    """Input to the pipeline (CLI, API and eval all build one of these)."""

    # `register` is the external (JSON/JSONL) name; the Python attribute is
    # `register_id` because BaseModel already has a `register` attribute.
    model_config = ConfigDict(populate_by_name=True, serialize_by_alias=True)

    text: str
    source_lang: LanguageTag
    target_lang: LanguageTag
    source_locale: LanguageTag | None = None  # defaults to the language profile's locale
    target_locale: LanguageTag | None = None
    domain: RequestDomain = Field(default=DEFAULT_DOMAIN, description=DOMAIN_DESCRIPTION)
    genre: RequestGenre = Field(default=None, description=GENRE_DESCRIPTION)
    genre_defaults: bool = Field(
        default=True,
        description="With a `genre` and a named LLM `mode`, also use the features that are on by "
        "default for a genre (`locale_formatting`; ADR 0016). False runs the mode exactly as it "
        "is defined. An explicit `features` list is always used exactly.",
    )
    register_id: str | None = Field(default=None, alias="register")  # target profile register
    context_before: str | None = None  # preceding document text, used in `full` mode
    mode: Mode = Mode.GLOSSARY
    # A custom LLM feature set, e.g. ["glossary", "memory"]; overrides `mode` when given.
    # Names are validated by the pipeline (unknown names raise ValueError).
    features: list[str] | None = None
    # LiteLLM model string to use instead of the configured default, e.g.
    # "ollama_chat/qwen3:8b". The pipeline only runs models it was built with.
    model: str | None = None
    # Translation memory entries whose source text occurs in one of these texts, or
    # whose target text does, are never retrieved. The eval harness passes the
    # item's source and reference so a test segment cannot be its own example. A native
    # excerpt of a translationese pack that repeats one of them is not shown either.
    memory_exclude: list[str] = Field(default_factory=list)
    # Segments with a confidence below this need review; None = the configured default.
    review_threshold: float | None = Field(default=None, ge=0.0, le=1.0)
    # With the `refine` feature: review every segment, or only those the needs-review flag
    # marks on the draft; None = the configured default (PARLANCE_REFINE_SCOPE).
    refine_scope: RefineScope | None = None
    # Document-level context (PAR-155), supplied by the caller (document translation, the
    # eval); the pipeline keeps no document state. Each is used only with its feature.
    # `summary`: the document's brief (`document_context.summary`).
    document_summary: str | None = None
    # `defined_terms`: the document's defined terms, one rendering each; also checked in
    # the output (`TranslationResult.defined_terms`).
    defined_terms: list[DefinedTerm] | None = None
    # `window`: neighbouring blocks or items, nearest last for `preceding_*` and nearest
    # first for `following_source`. `preceding_target` is the model's own earlier output,
    # never a reference. With `window` on they replace `context_before`.
    preceding_source: list[str] | None = None
    following_source: list[str] | None = None
    preceding_target: list[str] | None = None


# Where a cost comes from: the provider's price (LiteLLM's table, Google's list
# price), rates configured for models without one, or nothing ("not priced").
Pricing = Literal["provider", "configured", "not priced"]


class Usage(BaseModel):
    """Token/cost accounting for one or more model calls."""

    input_tokens: int = 0  # all input tokens, including cache reads and writes
    output_tokens: int = 0
    # Prompt caching (PAR-50): input tokens served from the provider's cache (billed at
    # about 0.1x) and written to it (about 1.25x). 0 when the provider reports none.
    cache_read_input_tokens: int = 0
    cache_creation_input_tokens: int = 0
    cost_usd: float | None = None  # None when the provider price is unknown
    pricing: Pricing | None = None  # None for results written before pricing was recorded

    @property
    def uncached_input_tokens(self) -> int:
        """Input tokens neither read from nor written to the cache (full price)."""
        return max(
            self.input_tokens - self.cache_read_input_tokens - self.cache_creation_input_tokens,
            0,
        )

    def __add__(self, other: "Usage") -> "Usage":
        # `Usage()` means "no call" (a total's start, a refine step with nothing to send);
        # adding it changes nothing, so it must not drop the other side's pricing.
        if other == _NO_USAGE:
            return self.model_copy()
        if self == _NO_USAGE:
            return other.model_copy()
        cost = (
            None
            if self.cost_usd is None and other.cost_usd is None
            else (self.cost_usd or 0.0) + (other.cost_usd or 0.0)
        )
        return Usage(
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            cache_read_input_tokens=self.cache_read_input_tokens + other.cache_read_input_tokens,
            cache_creation_input_tokens=(
                self.cache_creation_input_tokens + other.cache_creation_input_tokens
            ),
            cost_usd=cost,
            pricing=self.pricing if self.pricing == other.pricing else None,
        )


_NO_USAGE = Usage()


class RefineReport(BaseModel):
    """What the refine pass did (PAR-166); set whenever the `refine` feature was on."""

    scope: RefineScope
    min_severity: MqmSeverity  # annotations below this were not sent to refine
    critic: str  # e.g. "mqm-critic:anthropic/claude-opus-5-5 critique.v1@b5a6a267"
    refine_template: str
    draft: str  # the translation before refine
    critiqued: int = 0  # segments sent to the critic
    refined: int = 0  # segments whose draft was replaced
    # Draft segments that needed review before refine (PAR-168): known only with the
    # `needs_review` scope, which decides the draft first; None otherwise.
    draft_flagged: int | None = None
    # Each step's own cost; both are already included in `TranslationResult.usage`.
    critique_usage: Usage = Field(default_factory=Usage)
    refine_usage: Usage = Field(default_factory=Usage)


class NaturalizeSegment(BaseModel):
    """One rewritten segment's guard decision (PAR-220): ids only, never text."""

    index: int  # the segment's position in the translation
    accepted: bool
    # Why the rewrite was rejected, sorted (`naturalize.guard`): a gate name
    # (`scoring.models.GATE_NAMES`) that fails on the rewrite with evidence the draft did
    # not have (`negation` also for a negation added or dropped against the draft),
    # `length`, `terms`, `forbidden`, `guard_error`, or `document:<gate>` /
    # `document:terms` when the kept rewrites together made the whole text worse.
    # Empty when accepted.
    reasons: list[str] = Field(default_factory=list)


class NaturalizeReport(BaseModel):
    """What the naturalize pass did (PAR-220); set whenever the `naturalize` feature was on."""

    template: str  # e.g. "naturalize.v2@1a2b3c4d"
    # The target language's translationese pack in the prompt (PAR-219, `language_pack`):
    # its id (`th.v1@1a2b3c4d`) and review status; None when none was used (feature off, or
    # the language has no pack). `genre`: the pack's genre entry used (PAR-234); None when the
    # request named none or the pack has no entry for it. `native_example`: a native excerpt
    # for the genre, or without one for the domain, was shown.
    pack: str | None = None
    pack_status: Literal["unreviewed", "self-reviewed", "reviewed"] | None = None
    genre: str | None = None
    native_example: bool = False
    draft: str  # the translation before the rewrite (after refine, if that was on)
    sent: int = 0  # segments sent to the rewrite
    rewritten: int = 0  # segments the model returned changed (the guard's input)
    accepted: int = 0  # rewrites the guard kept
    rejected: int = 0  # rewrites the guard refused; those segments keep the draft
    # Rejected rewrites per reason (a segment with two reasons counts in both).
    rejection_reasons: dict[str, int] = Field(default_factory=dict)
    segments: list[NaturalizeSegment] = Field(default_factory=list)  # one per rewritten segment
    # The rewrite call's cost; already included in `TranslationResult.usage`.
    usage: Usage = Field(default_factory=Usage)
    # The meaning check (PAR-237) on the rewrites the guard accepted: its template id (None
    # when it did not run: no checker, or nothing accepted), the segments it checked, and
    # its call's cost (already included in `TranslationResult.usage`).
    meaning_check: str | None = None
    meaning_checked: int = 0
    meaning_usage: Usage = Field(default_factory=Usage)
    # The translation as it would be without that check (PAR-239): every rewrite the guard
    # accepted, so an eval can measure what the check changes. Never the output. None when
    # the check did not run; the text is then the same with and without it.
    unchecked: str | None = None


class LocaleFormattingReport(BaseModel):
    """What the locale formatting rule did (PAR-236); set when the target language's pack has
    formatting for the request's genre and the `locale_formatting` feature was on.

    The counts add up every answer the rule read: the draft, refined segments and rewrites,
    kept or not.
    """

    genre: str  # the genre entry used
    pack: str  # its pack's id, e.g. "th.v2@1a2b3c4d"
    pack_status: Literal["unreviewed", "self-reviewed", "reviewed"]
    digits_changed: int = 0  # digit characters written in the genre's digits
    list_ends_changed: int = 0  # ";" at the end of an item replaced or dropped


class GenreConventionsReport(BaseModel):
    """The genre entry the prompts were shown (PAR-235, `genre_conventions` and
    `genre_rewrite`): counts and ids, no text."""

    genre: str  # the genre entry used
    pack: str  # its pack's id, e.g. "th.v3@1a2b3c4d"
    pack_status: Literal["unreviewed", "self-reviewed", "reviewed"]
    set_phrases: int = 0
    native_examples: int = 0  # excerpts shown; one that repeats the text is left out
    in_translate_prompt: bool = False
    in_rewrite_prompt: bool = False


# Pipeline stages a translation's time is split into (PAR-229, `stage_timing.py`):
# retrieve = segment, glossary lookup, memory retrieval and prompt build; translate = the
# draft model call; critique and refine = the refine pass's calls; naturalize = the
# naturalize rewrite call (PAR-220); quality = the quality estimate; check = the
# post-checks (terms, facts, output, and the naturalize guard).
StageName = Literal["retrieve", "translate", "critique", "refine", "naturalize", "quality", "check"]


class Timings(BaseModel):
    """Wall-clock time of one translation (PAR-229): numbers only, never text.

    ``total_ms`` is the whole `translate` call. The stages add up to slightly less: the
    time between stages (deciding flags, assembling text) is in no stage. A stage that
    did not run is absent. ``model_calls`` counts every model request made, draft,
    critique, refine, naturalize and quality estimate, failed ones included.
    """

    total_ms: float
    stages_ms: dict[StageName, float] = Field(default_factory=dict)
    model_calls: int = 0


class TranslationResult(BaseModel):
    """Pipeline output with everything needed to compare modes."""

    model_config = ConfigDict(
        populate_by_name=True, serialize_by_alias=True, protected_namespaces=()
    )

    text: str
    mode: str  # the mode name, or a custom feature set's label such as "llm[glossary+memory]"
    features: list[str] = Field(default_factory=list)  # context features switched on
    lang_pair: str
    domain: str | None  # None: translated with no domain
    register_id: str | None = Field(alias="register")
    model: str
    prompt_version: str | None
    latency_ms: int
    usage: Usage
    segments: int
    terms: TermReport
    # Glossary terms found in the source (what `terms` checked; in the prompt only with `glossary`).
    matched_terms: list[GlossaryTerm] = Field(default_factory=list)
    memory: list[TranslationMemoryMatch] = Field(default_factory=list)  # examples in the prompt
    warnings: list[str] = Field(default_factory=list)
    # The fact check of the whole source against the whole output (PAR-160); None in
    # results written before. A segment's missing or extra fact flags it only if this
    # has the same issue, as for glossary terms.
    facts: FactReport | None = None
    # Per-segment risk signals (PAR-64); empty in results written before they existed.
    segment_signals: list[SegmentSignals] = Field(default_factory=list)
    # The quality estimate's own cost (already included in `usage`) and what produced it,
    # e.g. "llm-judge:anthropic/claude-haiku-5-5 judge.v1@1a2b3c4d"; None when it is off.
    quality_usage: Usage | None = None
    quality_estimator: str | None = None
    review: ReviewSummary | None = None  # segments needing review; None in older results
    refine: RefineReport | None = None  # None when the `refine` feature was off
    naturalize: NaturalizeReport | None = None  # None when the `naturalize` feature was off
    # None when the `locale_formatting` feature was off or had no entry to format by.
    locale_formatting: LocaleFormattingReport | None = None
    # None when neither genre flag was on or the genre has no entry (PAR-235).
    genre_conventions: GenreConventionsReport | None = None
    # With `defined_terms` (PAR-173): the request's defined terms found in this source,
    # checked in the output as glossary terms are. Kept apart from `terms`, so term
    # accuracy and the needs-review flag do not change between variants. None when off.
    defined_terms: TermReport | None = None
    # Wall-clock time per stage and model calls (PAR-229); None in results written before.
    timings: Timings | None = None


class ReviewDecision(BaseModel):
    """A reviewer's verdict on one translated segment (CLI and API input).

    ``approve`` keeps the machine output as the translation (``target_text`` may be
    left out when ``machine_output`` is given); ``correct`` replaces it with
    ``target_text``.
    """

    action: Literal["approve", "correct"]
    source_text: str
    target_text: str | None = None
    machine_output: str | None = None
    source_lang: LanguageTag
    target_lang: LanguageTag
    source_locale: LanguageTag | None = None  # defaults to the language profile's locale
    target_locale: LanguageTag | None = None
    domain: RequestDomain = Field(
        default=DEFAULT_DOMAIN,
        description="Domain the approved pair is saved under in translation memory; "
        f"`{DEFAULT_DOMAIN}` when omitted. Required: `null` or an empty string is rejected.",
    )
    reviewer: str
    request_id: str | None = None  # the translate run or request the segment came from


class ReviewOutcome(BaseModel):
    """What happened to one review decision, in input order."""

    index: int  # position in the submitted list (CLI batch mode adds the file line)
    status: Literal["written", "updated", "rejected"]
    reason: str | None = None  # why it was rejected
    action: ReviewAction | None = None  # approved | corrected, when not rejected
