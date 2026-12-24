"""One answer per identical prompt, for an eval run that compares passes (PAR-239).

Two drafts from the same prompt differ even at temperature 0, so variants that each make
their own draft are compared through that noise. With `eval --share-answers` the first call
with a prompt is made and every later one gets the same answer: variants that differ only in
what comes after the draft then start from one draft.
"""

import threading

from parlance.document_context.cache import OnceCache
from parlance.translators.base import ChatCompletion, ChatModel


class SharedAnswers:
    """A `ChatModel` that sends each distinct prompt to ``chat`` once.

    A shared answer keeps the usage of the call that made it, so each variant still shows
    what it would cost alone; the run's own bill is lower, and a shared call takes no time.
    ``calls`` and ``shared`` count both kinds. A call that raises is not kept, so a retry
    asks again.
    """

    def __init__(self, chat: ChatModel) -> None:
        self.name = chat.name
        self._chat = chat
        self._answers: OnceCache[ChatCompletion] = OnceCache()
        self._counting = threading.Lock()
        self.calls = 0
        self.shared = 0

    def complete(self, system: str, user: str) -> ChatCompletion:
        answer, shared = self._answers.get(
            (system, user), lambda: self._chat.complete(system, user), lambda _: True
        )
        with self._counting:
            self.shared += shared
            self.calls += not shared
        return answer
