"""One answer per identical prompt (`eval --share-answers`, PAR-239)."""

from concurrent.futures import ThreadPoolExecutor
from itertools import count
from typing import Any

import pytest

from parlance.config import Settings
from parlance.pipeline import factory
from parlance.pipeline.shared_answers import SharedAnswers
from parlance.translators.base import ChatCompletion
from tests.fakes import ScriptedChatModel


def _numbered() -> ScriptedChatModel:
    """A model whose answer to the same prompt is never the same twice."""
    numbers = count(1)
    return ScriptedChatModel(lambda _: f"answer {next(numbers)}")


def test_an_identical_prompt_gets_the_first_answer_and_its_usage() -> None:
    inner = _numbered()
    chat = SharedAnswers(inner)
    first, again = chat.complete("system", "user"), chat.complete("system", "user")
    assert first == again
    assert again.usage.cost_usd == pytest.approx(0.003)
    assert len(inner.prompts) == 1
    assert (chat.calls, chat.shared) == (1, 1)
    assert chat.name == inner.name


def test_a_prompt_that_differs_in_either_message_is_its_own_call() -> None:
    chat = SharedAnswers(_numbered())
    texts = [chat.complete(s, u).text for s, u in (("a", "b"), ("a", "c"), ("d", "b"))]
    assert texts == ["answer 1", "answer 2", "answer 3"]


def test_calls_in_flight_at_once_share_one_answer() -> None:
    inner = _numbered()
    chat = SharedAnswers(inner)
    with ThreadPoolExecutor(8) as pool:
        texts = {f.result().text for f in [pool.submit(chat.complete, "s", "u") for _ in range(32)]}
    assert texts == {"answer 1"}
    assert len(inner.prompts) == 1


def test_a_failed_call_is_asked_again() -> None:
    class FailsOnce:
        name = "fake/fails-once"
        failed = False

        def complete(self, system: str, user: str) -> ChatCompletion:
            if not self.failed:
                self.failed = True
                raise RuntimeError("429")
            return ScriptedChatModel("ok").complete(system, user)

    chat = SharedAnswers(FailsOnce())
    with pytest.raises(RuntimeError):
        chat.complete("s", "u")
    assert chat.complete("s", "u").text == "ok"


@pytest.mark.parametrize("share", [True, False])
def test_the_pipeline_shares_answers_only_when_asked(
    share: bool, monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    glossary = tmp_path / "glossary.csv"
    glossary.write_text(
        "term_id,source_lang,target_lang,domain,source_term,target_term,forbidden_variants,notes\n"
        "premium,en,th,insurance,premium,เบี้ยประกันภัย,,\n",
        encoding="utf-8",
    )
    pipeline = factory.build_pipeline(
        Settings(_env_file=None),
        glossary_csv=glossary,
        share_answers=share,
    )
    assert isinstance(pipeline.chat_model_for(None), SharedAnswers) is share
    assert isinstance(pipeline._meaning_chat, SharedAnswers) is share
