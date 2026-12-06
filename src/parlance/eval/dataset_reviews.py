"""Who reviewed each public test set version (shown with every result).

Kept apart from `runs` and `report` so both can read it (runs imports report).
"""

from typing import Literal

ReviewLevel = Literal[
    "synthetic", "pending", "unreviewed", "llm-reviewed", "native-reviewed", "unknown"
]

# Who reviewed each public test set version. The manifest records only the item
# counts per review status, which do not say whether a person or an LLM reviewed,
# so a version missing here is shown as "reviewer type not recorded". An entry here
# wins over the item counts, so a set published unreviewed is not called "native
# review pending". Each entry matches the `review` in the dataset's sources.json
# (`tests/unit/test_public_dataset.py` checks it).
DATASET_REVIEWS: dict[str, tuple[ReviewLevel, str]] = {
    "oic-insurance-acts@0.2": (
        "llm-reviewed",
        "LLM-reviewed, not native-reviewed: every item was checked by two ChatGPT "
        "sessions, not by a native speaker (data/public/v0.2/README.md). Treat references "
        "and expected terms as LLM-checked.",
    ),
    "oic-insurance-acts@0.3": (
        "llm-reviewed",
        "LLM-reviewed, not native-reviewed: references are v0.2's (checked by two ChatGPT "
        "sessions); glossary v2 was reviewed by the dataset owner; expected terms were "
        "labelled by rule and checked by Claude (data/public/v0.3/README.md). Treat "
        "references and expected terms as LLM-checked.",
    ),
    "jlt-insurance-acts@0.1": (
        "unreviewed",
        "Unreviewed: references are the Ministry of Justice's published (unofficial) English "
        "translations of Japanese insurance law, not checked by a native speaker or an LLM; "
        "expected terms were labelled automatically from a draft glossary "
        "(data/public/ja-v0.1/README.md).",
    ),
    "fleurs-vi-en@0.1": (
        "unreviewed",
        "Unreviewed: references are FLoRes-101's professional human translations "
        "(general-domain Wikinews/Wikivoyage/Wikijunior sentences, English original), not "
        "checked by a native speaker or an LLM; expected terms were labelled automatically "
        "from a draft glossary (data/public/vi-v0.1/README.md).",
    ),
    "fleurs-th-en@0.1": (
        "unreviewed",
        "Unreviewed: references are FLoRes-101's professional human translations "
        "(general-domain Wikinews/Wikivoyage/Wikijunior sentences, English original), not "
        "checked by a native speaker or an LLM; expected terms were labelled automatically "
        "from a draft glossary (data/public/th-fleurs-v0.1/README.md).",
    ),
}
