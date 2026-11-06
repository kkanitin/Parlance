"""Which pipeline features each translation mode switches on."""

from dataclasses import dataclass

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


FEATURES: dict[Mode, ModeFeatures] = {
    Mode.PLAIN: ModeFeatures(engine="llm"),
    Mode.GLOSSARY: ModeFeatures(engine="llm", glossary=True),
    Mode.FULL: ModeFeatures(
        engine="llm", domain=True, glossary=True, register=True, context=True, memory=True
    ),
    Mode.GOOGLE: ModeFeatures(engine="machine"),
}
