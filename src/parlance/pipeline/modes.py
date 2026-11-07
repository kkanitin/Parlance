"""Which pipeline features each translation mode switches on."""

from collections.abc import Iterable
from dataclasses import asdict, dataclass, fields

from parlance.models import Mode, TranslationRequest


@dataclass(frozen=True)
class ModeFeatures:
    """Feature flags for one mode. Term *checking* runs in every mode."""

    engine: str  # "llm" or "machine"
    domain: bool = False
    glossary: bool = False
    register: bool = False
    context: bool = False
    memory: bool = False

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
    Mode.GOOGLE: ModeFeatures(engine="machine"),
    **_leave_one_out_features(),
}

LEAVE_ONE_OUT_MODES: list[Mode] = [leave_one_out(name) for name in _FULL.enabled]
# What `parlance eval --ablation` runs: the glossary baseline, `full` and every
# leave-one-out variant (each feature's contribution is `full` minus its variant).
ABLATION_MODES: list[Mode] = [Mode.GLOSSARY, Mode.FULL, *LEAVE_ONE_OUT_MODES]


@dataclass(frozen=True)
class Variant:
    """One thing an eval run compares: a named mode or a custom feature set.

    ``label`` identifies it everywhere downstream (results, summary, manifest).
    """

    label: str
    features: ModeFeatures
    mode: Mode | None = None  # None for a custom feature set

    @property
    def feature_names(self) -> list[str] | None:
        """What `TranslationRequest.features` must hold to run this variant."""
        return None if self.mode is not None else self.features.enabled


def parse_features(names: Iterable[str]) -> ModeFeatures:
    """An LLM feature set from names such as ``["glossary", "memory"]``.

    Raises ValueError naming any unknown feature, or when no feature is given (an
    empty set would silently mean `plain`; ask for that mode by name instead).
    """
    wanted = {name.strip() for name in names if name.strip()}
    if not wanted:
        raise ValueError(
            f"no features given; choose from {list(FEATURE_NAMES)} (or use mode `plain`)"
        )
    unknown = sorted(wanted - set(FEATURE_NAMES))
    if unknown:
        raise ValueError(f"unknown feature(s) {unknown}; choose from {list(FEATURE_NAMES)}")
    return ModeFeatures(engine="llm", **{name: True for name in wanted})


def custom_label(features: ModeFeatures) -> str:
    """Stable label for a custom set, in field order: ``llm[glossary+memory]``."""
    return f"{features.engine}[{'+'.join(features.enabled)}]"


def mode_variant(mode: Mode) -> Variant:
    return Variant(label=mode.value, features=FEATURES[mode], mode=mode)


def feature_variant(names: Iterable[str]) -> Variant:
    features = parse_features(names)
    return Variant(label=custom_label(features), features=features)


def as_variant(value: Mode | Variant) -> Variant:
    return value if isinstance(value, Variant) else mode_variant(value)


def resolve(request: TranslationRequest) -> Variant:
    """The variant a request asks for: its ``features`` if given, else its ``mode``."""
    if request.features is not None:
        return feature_variant(request.features)
    return mode_variant(request.mode)
