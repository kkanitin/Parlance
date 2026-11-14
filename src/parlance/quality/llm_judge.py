"""LLM judge: a chat model rates each translation 0-100 with a short reason (PAR-65).

All pairs of one translation go in one call, numbered like the translation prompt
(`parlance/prompts/judge.v<n>.md`). A line the judge leaves out or garbles gives that pair no
score rather than a guessed one.
"""

import re
from collections.abc import Sequence
from importlib.resources.abc import Traversable

from parlance.models import Usage
from parlance.pipeline.prompt_builder import PromptTemplate
from parlance.profiles import LanguageProfile
from parlance.quality.estimator import QualityEstimate, SegmentQuality
from parlance.translators.base import ChatModel

_JUDGEMENT = re.compile(r"^\s*\[(\d+)\]\s*(\d{1,3}(?:\.\d+)?)\s*(?:\|\s*(.*))?$")
MISSING_JUDGEMENT_WARNING = "quality estimate missing for {count} segment(s)"


def format_pairs(pairs: Sequence[tuple[str, str]]) -> str:
    """Number pairs 1..n; newlines inside a text are flattened."""
    return "\n".join(
        f"[{n}] SOURCE: {' '.join(source.split())}\n    TRANSLATION: {' '.join(target.split())}"
        for n, (source, target) in enumerate(pairs, 1)
    )


def parse_judgements(output: str, expected: int) -> list[SegmentQuality | None]:
    """Read "[n] score | reason" lines; scores outside 0-100 or missing lines give None."""
    found: dict[int, SegmentQuality] = {}
    for line in output.strip().splitlines():
        match = _JUDGEMENT.match(line)
        if not match:
            continue
        number, score = int(match.group(1)), float(match.group(2))
        if 1 <= number <= expected and 0 <= score <= 100 and number not in found:
            found[number] = SegmentQuality(score=score / 100, reason=(match.group(3) or "").strip())
    return [found.get(n) for n in range(1, expected + 1)]


class LLMJudgeEstimator:
    """`QualityEstimator` backed by a chat model and a versioned judge prompt."""

    def __init__(self, chat: ChatModel, prompts_dir: Traversable, version: str = "v1") -> None:
        self._chat = chat
        self._template = PromptTemplate(prompts_dir / f"judge.{version}.md")
        self.name = f"llm-judge:{chat.name}"

    @property
    def template_id(self) -> str:
        return self._template.template_id

    def estimate(
        self,
        pairs: Sequence[tuple[str, str]],
        source: LanguageProfile,
        target: LanguageProfile,
        source_locale: str,
        target_locale: str,
    ) -> QualityEstimate:
        if not pairs:
            return QualityEstimate(
                scores=[], model=self._chat.name, usage=Usage(), template_id=self.template_id
            )
        names = {
            "source_name": source.name,
            "target_name": target.name,
            "source_locale": source_locale,
            "target_locale": target_locale,
        }
        system = self._template.render("system", **names)
        user = self._template.render("user", pairs=format_pairs(pairs), **names).strip()
        completion = self._chat.complete(system, user)
        scores = parse_judgements(completion.text, len(pairs))
        missing = sum(score is None for score in scores)
        return QualityEstimate(
            scores=scores,
            model=completion.model,
            usage=completion.usage,
            template_id=self.template_id,
            warnings=[MISSING_JUDGEMENT_WARNING.format(count=missing)] if missing else [],
        )
