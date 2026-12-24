"""Which pipeline features each translation mode switches on."""

from collections.abc import Iterable
from dataclasses import asdict, dataclass, fields, replace

from parlance.errors import RequestError
from parlance.models import Mode, TranslationRequest


class UnknownModeError(RequestError):
    """A mode, feature set or `<mode>@<model>` label that cannot be resolved."""


@dataclass(frozen=True)
class ModeFeatures:
    """Feature flags for one mode. Term *checking* runs in every mode."""

    engine: str  # "llm" or "machine"
    machine: str | None = None  # the machine translator of a "machine" engine: google, deepl
    domain: bool = False
    glossary: bool = False
    register: bool = False
    context: bool = False
    memory: bool = False
    # Second pass (PAR-166): an MQM critic annotates the draft and the translator fixes
    # the flagged spans. Never in `full` (it would change every `full` baseline and
    # multiply its cost), so there is no `full-minus-refine`; ask for it by feature set.
    refine: bool = False
    # Naturalize pass (PAR-220): the target draft is rewritten to read as if written
    # natively for its genre, and each segment's rewrite is kept only if the L1 gates and
    # L2 term adherence still pass and a check that sees the source finds no change in
    # meaning (PAR-237). Like `refine`, never in `full`; ask by feature set.
    naturalize: bool = False
    # The target language's translationese pack (PAR-219, `profiles/translationese`) in the
    # naturalize prompt: its patterns and a native excerpt for the request's genre, or
    # without one for its domain. Needs `naturalize`;
    # a language with no pack gets the general categories only, as without this flag.
    language_pack: bool = False
    # A genre's native conventions (PAR-235, `pipeline/genre_conventions`): the set phrases and
    # excerpts of the target pack's entry for the request's genre, in the translate prompt
    # (`genre_conventions`) or in the naturalize prompt, where the set phrases replace the
    # general list (`genre_rewrite`, needs `naturalize`). With no genre or no entry for it the
    # prompts are as without the flag. Never in `full`.
    genre_conventions: bool = False
    genre_rewrite: bool = False
    # Locale formatting by rule (PAR-236, `pipeline/locale_formatting`): the output gets the
    # digits and list-item ending of the target pack's entry for the request's genre, before
    # the checks. No model call and no prompt section, so it needs no other feature; with no
    # genre, or no formatting for it, the text is unchanged. In no mode's own flags, but on by
    # default for a request that names a genre (`GENRE_DEFAULTS`).
    locale_formatting: bool = False
    # Document-level context (PAR-155). None is in `full` (it would change every `full`
    # baseline, and the window makes an eval run one item at a time per document); the
    # `document` mode is `full` + `summary` + `window` (ADR 0013). Each uses
    # `translate.v2`, which puts the stable per-document part first; `stable_prefix`
    # alone switches to v2 with no new section, to measure the reorder by itself.
    stable_prefix: bool = False
    summary: bool = False  # the document's brief (`TranslationRequest.document_summary`)
    defined_terms: bool = False  # the document's defined terms, one rendering each
    window: bool = False  # neighbouring source and the model's own previous output

    @property
    def document_template(self) -> bool:
        """True when the prompt uses `translate.v2` (any document-context feature)."""
        return self.stable_prefix or self.summary or self.defined_terms or self.window

    @property
    def enabled(self) -> list[str]:
        """Names of the switched-on context features, in field order."""
        return [name for name in FEATURE_NAMES if getattr(self, name)]


# Every context feature flag (all boolean fields), in declaration order.
FEATURE_NAMES: tuple[str, ...] = tuple(
    f.name for f in fields(ModeFeatures) if f.type in (bool, "bool")
)

LEAVE_ONE_OUT_PREFIX = "full-minus-"

_FULL = ModeFeatures(
    engine="llm", domain=True, glossary=True, register=True, context=True, memory=True
)
# ADR 0013 (PAR-178): what PAR-177 measured to help on ordered documents. Not a `full`
# variant for ablation: it has no `full-minus-*` modes of its own.
_DOCUMENT = ModeFeatures(**{**asdict(_FULL), "summary": True, "window": True})


# What a request that names a genre gets on top of its named LLM mode (ADR 0016, PAR-239).
# Added per request in `resolve`, not to `FEATURES`: with no genre a mode is as it always was,
# and an explicit feature set or a machine translator is never changed.
GENRE_DEFAULTS: tuple[str, ...] = ("locale_formatting",)


def leave_one_out(feature: str) -> Mode:
    """The ablation mode that is `full` without ``feature``."""
    return Mode(LEAVE_ONE_OUT_PREFIX + feature)


def _leave_one_out_features() -> dict[Mode, ModeFeatures]:
    # Derived from `full`: a feature added to `full` gets its variant here, and
    # `Mode(...)` fails loudly at import time until the enum member exists.
    return {
        leave_one_out(name): ModeFeatures(**{**asdict(_FULL), name: False})
        for name in _FULL.enabled
    }


FEATURES: dict[Mode, ModeFeatures] = {
    Mode.PLAIN: ModeFeatures(engine="llm"),
    Mode.GLOSSARY: ModeFeatures(engine="llm", glossary=True),
    Mode.FULL: _FULL,
    Mode.DOCUMENT: _DOCUMENT,
    Mode.GOOGLE: ModeFeatures(engine="machine", machine="google"),
    Mode.DEEPL: ModeFeatures(engine="machine", machine="deepl"),
    **_leave_one_out_features(),
}

LEAVE_ONE_OUT_MODES: list[Mode] = [leave_one_out(name) for name in _FULL.enabled]
# What `parlance eval --ablation` runs: the glossary baseline, `full` and every
# leave-one-out variant (each feature's contribution is `full` minus its variant).
ABLATION_MODES: list[Mode] = [Mode.GLOSSARY, Mode.FULL, *LEAVE_ONE_OUT_MODES]


MODEL_SEPARATOR = "@"
# A variant translated with no domain (PAR-107): ``full-no-domain``, ``full-no-domain@<model>``.
NO_DOMAIN_SUFFIX = "-no-domain"


@dataclass(frozen=True)
class Variant:
    """One thing an eval run compares: a named mode or a custom feature set, on a model.

    ``label`` identifies it everywhere downstream (results, summary, manifest).
    With no ``model`` the configured default model runs and the label is the
    mode or feature-set label alone; with one, the label is ``<base>@<model>``,
    e.g. ``full@ollama_chat/qwen3:8b``.

    With ``no_domain`` every request is sent with no domain (no glossary or memory
    lookup, neutral register wording) while scoring still uses the item's own domain;
    the label then ends in ``-no-domain`` before any model, e.g. ``full-no-domain``.
    """

    label: str
    features: ModeFeatures
    mode: Mode | None = None  # None for a custom feature set
    model: str | None = None  # None = the configured default model
    no_domain: bool = False

    @property
    def feature_names(self) -> list[str] | None:
        """What `TranslationRequest.features` must hold to run this variant."""
        return None if self.mode is not None else self.features.enabled

    @property
    def base_label(self) -> str:
        """The label without the model: a mode name or a custom feature-set label."""
        return split_label(self.label)[0]


def split_label(label: str) -> tuple[str, str | None]:
    """``("full", "ollama_chat/qwen3:8b")`` from ``full@ollama_chat/qwen3:8b``.

    Splits on the first ``@`` only: model names may contain ``/`` and ``:``.
    """
    base, separator, model = label.partition(MODEL_SEPARATOR)
    return base, (model if separator else None)


def join_label(base: str, model: str | None) -> str:
    """Inverse of `split_label`."""
    return base if model is None else f"{base}{MODEL_SEPARATOR}{model}"


def with_model(variant: Variant, model: str | None) -> Variant:
    """``variant`` run on ``model`` (None keeps the default model).

    Raises UnknownModeError for an empty model name or one that would make the label ambiguous.
    """
    if model is None:
        return variant
    model = model.strip()
    if not model:
        raise UnknownModeError("empty model name after '@'")
    if variant.features.engine != "llm":
        raise UnknownModeError(f"`{variant.label}` does not use an LLM, so it cannot take a model")
    return Variant(
        label=join_label(variant.base_label, model),
        features=variant.features,
        mode=variant.mode,
        model=model,
        no_domain=variant.no_domain,
    )


def without_domain(variant: Variant) -> Variant:
    """``variant`` translated with no domain: ``full@m`` → ``full-no-domain@m``.

    Raises UnknownModeError for a machine-translation mode, which uses no domain anyway.
    """
    if variant.features.engine != "llm":
        raise UnknownModeError(f"`{variant.label}` does not use a domain")
    if variant.no_domain:
        return variant
    base, model = split_label(variant.label)
    return Variant(
        label=join_label(base + NO_DOMAIN_SUFFIX, model),
        features=variant.features,
        mode=variant.mode,
        model=model,
        no_domain=True,
    )


def with_domain_label(label: str) -> str | None:
    """The with-domain label of a no-domain variant label; None for any other label."""
    base, model = split_label(label)
    if not base.endswith(NO_DOMAIN_SUFFIX):
        return None
    return join_label(base.removesuffix(NO_DOMAIN_SUFFIX), model)


def parse_features(names: Iterable[str]) -> ModeFeatures:
    """An LLM feature set from names such as ``["glossary", "memory"]``.

    Raises UnknownModeError naming any unknown feature, when no feature is given (an
    empty set would silently mean `plain`; ask for that mode by name instead), or for
    `language_pack` or `genre_rewrite` without `naturalize`.
    """
    wanted = {name.strip() for name in names if name.strip()}
    if not wanted:
        raise UnknownModeError(
            f"no features given; choose from {list(FEATURE_NAMES)} (or use mode `plain`)"
        )
    unknown = sorted(wanted - set(FEATURE_NAMES))
    if unknown:
        raise UnknownModeError(f"unknown feature(s) {unknown}; choose from {list(FEATURE_NAMES)}")
    for name in ("language_pack", "genre_rewrite"):
        if name in wanted and "naturalize" not in wanted:
            # Alone it would change nothing but the label.
            raise UnknownModeError(f"feature `{name}` needs `naturalize`")
    flags: dict[str, bool] = dict.fromkeys(wanted, True)
    return ModeFeatures("llm", None, **flags)


def custom_label(features: ModeFeatures) -> str:
    """Stable label for a custom set, in field order: ``llm[glossary+memory]``."""
    return f"{features.engine}[{'+'.join(features.enabled)}]"


def machines_for(variants: Iterable[Variant]) -> set[str]:
    """The machine translators (google, deepl) the ``variants`` need."""
    return {v.features.machine for v in variants if v.features.machine is not None}


def mode_variant(mode: Mode) -> Variant:
    return Variant(label=mode.value, features=FEATURES[mode], mode=mode)


def feature_variant(names: Iterable[str]) -> Variant:
    features = parse_features(names)
    return Variant(label=custom_label(features), features=features)


def as_variant(value: Mode | Variant) -> Variant:
    return value if isinstance(value, Variant) else mode_variant(value)


def parse_mode_variant(text: str) -> Variant:
    """A named mode, optionally on a model: ``full`` or ``full@ollama_chat/qwen3:8b``.

    Raises UnknownModeError for an unknown mode or an empty model.
    """
    base, model = split_label(text.strip())
    try:
        mode = Mode(base.strip())
    except ValueError as exc:
        raise UnknownModeError(
            f"unknown mode {base.strip()!r}; choose from {[m.value for m in Mode]}"
        ) from exc
    return with_model(mode_variant(mode), model)


def resolve(request: TranslationRequest) -> Variant:
    """The variant a request asks for: its ``features`` if given, else its ``mode``,
    on its ``model`` if given. The only place a request becomes a variant.

    A named LLM mode also gets `GENRE_DEFAULTS` when the request names a genre, unless it says
    ``genre_defaults=False``; its label stays the mode's name.
    """
    if request.features is not None:
        base = feature_variant(request.features)
    else:
        base = mode_variant(request.mode)
        if request.genre is not None and request.genre_defaults and base.features.engine == "llm":
            flags = asdict(base.features) | dict.fromkeys(GENRE_DEFAULTS, True)
            base = replace(base, features=ModeFeatures(**flags))
    return with_model(base, request.model)


def document_context_notes(request: TranslationRequest, features: ModeFeatures) -> list[str]:
    """What a dry run says about document-context features the request gives nothing for.

    The pipeline keeps no document state: the caller computes the summary (a model call)
    and the defined terms, and supplies the window, so a preview can only point at gaps.
    """
    notes: list[str] = []
    if features.summary and not (request.document_summary or "").strip():
        notes.append("summary: none given (made by a model call, so not in a dry run)")
    if features.defined_terms and not request.defined_terms:
        notes.append("defined terms: none given")
    if features.window and not (request.preceding_source or request.following_source):
        notes.append("window: no neighbouring text given")
    return notes
