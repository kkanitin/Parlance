"""Which pipeline features each translation mode switches on."""

from dataclasses import asdict, dataclass, fields

from parlance.models import Mode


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
