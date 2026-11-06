"""Test doubles: deterministic, offline."""

import re
from collections.abc import Callable

from parlance.models import Usage
from parlance.translators.base import ChatCompletion, SegmentTranslation

_LINE = re.compile(r"^\[(\d+)\] (.*)$", re.MULTILINE)


class FakeChatModel:
    """Answers each numbered segment with ``reply(segment_text)``; records prompts."""

    name = "fake/echo"

    def __init__(self, reply: Callable[[str], str] = str.upper, keep_numbers: bool = True) -> None:
        self._reply = reply
        self._keep_numbers = keep_numbers
        self.prompts: list[tuple[str, str]] = []

    def complete(self, system: str, user: str) -> ChatCompletion:
        self.prompts.append((system, user))
        lines = [(n, self._reply(text)) for n, text in _LINE.findall(user)]
        if self._keep_numbers:
            text = "\n".join(f"[{n}] {t}" for n, t in lines)
        else:
            text = " ".join(t for _, t in lines)
        return ChatCompletion(
            text=text,
            model=self.name,
            usage=Usage(input_tokens=10, output_tokens=5, cost_usd=0.001),
        )


class FakeSegmentTranslator:
    name = "fake/mt"

    def translate(
        self, segments: list[str], source_lang: str, target_lang: str
    ) -> SegmentTranslation:
        return SegmentTranslation(texts=[s[::-1] for s in segments], model=self.name, usage=Usage())
