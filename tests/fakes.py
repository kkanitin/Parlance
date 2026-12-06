"""Test doubles: deterministic, offline."""

import re
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from parlance.models import Usage
from parlance.profiles import LanguageProfile
from parlance.sources.audio import TranscriptSegment
from parlance.sources.ocr import OcrLine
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


class ScriptedChatModel:
    """Answers every call with ``reply`` (or ``reply(user)``); records prompts.

    For prompts whose answer is not "[n] translation" per segment (MQM critique) or that
    a test scripts by hand (refine).
    """

    def __init__(self, reply: str | Callable[[str], str], name: str = "fake/scripted") -> None:
        self.name = name
        self._reply = reply
        self.prompts: list[tuple[str, str]] = []

    def complete(self, system: str, user: str) -> ChatCompletion:
        self.prompts.append((system, user))
        text = self._reply if isinstance(self._reply, str) else self._reply(user)
        return ChatCompletion(
            text=text,
            model=self.name,
            usage=Usage(input_tokens=30, output_tokens=12, cost_usd=0.003),
        )


class FakeSegmentTranslator:
    name = "fake/mt"

    def translate(
        self,
        segments: list[str],
        source_lang: str,
        target_lang: str,
        target_locale: str | None = None,
    ) -> SegmentTranslation:
        return SegmentTranslation(texts=[s[::-1] for s in segments], model=self.name, usage=Usage())


@dataclass
class FakeObservation:
    """One Langfuse observation as `FakeLangfuseClient` saw it."""

    name: str
    kwargs: dict[str, Any]
    parent: "FakeObservation | None" = None
    updates: list[dict[str, Any]] = field(default_factory=list)

    def update(self, **kwargs: Any) -> None:
        self.updates.append(kwargs)


class FakeLangfuseClient:
    """Records observations and their nesting (per thread, like OpenTelemetry context)."""

    def __init__(self) -> None:
        self.observations: list[FakeObservation] = []
        self.flushes = 0
        self._local = threading.local()
        self._lock = threading.Lock()

    def _stack(self, name: str) -> list[Any]:
        stack: list[Any] = self._local.__dict__.setdefault(name, [])
        return stack

    @contextmanager
    def start_as_current_observation(self, **kwargs: Any) -> Iterator[FakeObservation]:
        stack: list[FakeObservation] = self._stack("observations")
        parent = stack[-1] if stack else None
        # Like `propagate_attributes`: a trace started inside it gets its attributes.
        attributes = self._stack("attributes")
        if parent is None and attributes:
            kwargs = kwargs | {"trace_attributes": attributes[-1]}
        observation = FakeObservation(name=kwargs["name"], kwargs=kwargs, parent=parent)
        with self._lock:
            self.observations.append(observation)
        stack.append(observation)
        try:
            yield observation
        except Exception as exc:
            # Like OpenTelemetry: an exception leaving the span is recorded with its message.
            observation.updates.append({"exception": f"{type(exc).__name__}: {exc}"})
            raise
        finally:
            stack.pop()

    def flush(self) -> None:
        self.flushes += 1

    @contextmanager
    def propagate_attributes(self, **kwargs: Any) -> Iterator[None]:
        """Stands in for ``langfuse.propagate_attributes``."""
        stack = self._stack("attributes")
        stack.append(kwargs)
        try:
            yield
        finally:
            stack.pop()

    def traces(self) -> list[FakeObservation]:
        """Root observations, one per trace."""
        return [o for o in self.observations if o.parent is None]

    def children(self, parent: FakeObservation) -> list[FakeObservation]:
        return [o for o in self.observations if o.parent is parent]


class FakeOcrEngine:
    """Returns the same boxes for every image; records (image size, script) per call."""

    name = "fake/ocr"

    def __init__(self, lines: list[OcrLine]) -> None:
        self._lines = lines
        self.calls: list[tuple[int, str]] = []

    def read(self, image: bytes, script: str) -> list[OcrLine]:
        self.calls.append((len(image), script))
        return list(self._lines)


class FakeTranscriber:
    """Returns fixed segments for any audio file; records (file name, language) calls."""

    name = "fake/transcriber"

    def __init__(self, segments: list[TranscriptSegment]) -> None:
        self._segments = segments
        self.calls: list[tuple[str, str]] = []

    def transcribe(self, audio: Path, profile: LanguageProfile) -> list[TranscriptSegment]:
        if not audio.is_file():
            raise FileNotFoundError(audio)
        self.calls.append((audio.name, profile.code))
        return list(self._segments)


_JUDGED_PAIR = re.compile(r"^\[(\d+)\] SOURCE: (.*)\n\s+TRANSLATION: (.*)$", re.MULTILINE)


class FakeJudgeChatModel:
    """An LLM judge: answers "[n] score | reason" with ``score(source, translation)``."""

    name = "fake/judge"

    def __init__(self, score: Callable[[str, str], int] = lambda _s, _t: 90) -> None:
        self._score = score
        self.prompts: list[tuple[str, str]] = []

    def complete(self, system: str, user: str) -> ChatCompletion:
        self.prompts.append((system, user))
        lines = [
            f"[{n}] {self._score(source, translation)} | fake reason {n}"
            for n, source, translation in _JUDGED_PAIR.findall(user)
        ]
        return ChatCompletion(
            text="\n".join(lines),
            model=self.name,
            usage=Usage(input_tokens=20, output_tokens=4, cost_usd=0.0002),
        )
