"""Translation methods that can be turned off: documents, audio and video (PAR-246).

Each toggle is a boolean setting, off by default. While it is off, `ToggleMiddleware`
answers every request to the method's routes with a 404: the JSON endpoint, the UI page
and its job URLs. One place decides, so a new route under these paths is covered too, and
it answers before the body is read, so an upload is never spooled for a method that is
off. The UI hides the tab and the home card with the same settings (`ui/common.py`), and
the CLI commands check them with `cli_common.exit_if_off`.
"""

from collections.abc import Callable
from dataclasses import dataclass

from starlette.responses import Response
from starlette.types import ASGIApp, Receive, Scope, Send

from parlance.config import Settings, get_settings


@dataclass(frozen=True)
class Toggle:
    """One translation method that a setting turns on."""

    method: str  # as a sentence starts: "Document translation"
    setting: str  # the environment variable, for whoever runs the server
    enabled: Callable[[Settings], bool]
    paths: tuple[str, ...]  # each covers itself and everything below it

    def covers(self, path: str) -> bool:
        return any(path == prefix or path.startswith(prefix + "/") for prefix in self.paths)


TOGGLES = (
    Toggle(
        method="Document translation",
        setting="PARLANCE_DOCUMENT_TRANSLATION_ENABLED",
        enabled=lambda settings: settings.document_translation_enabled,
        paths=("/translate/document", "/ui/translate/document"),
    ),
    Toggle(
        method="Audio and video translation",
        setting="PARLANCE_MEDIA_TRANSLATION_ENABLED",
        enabled=lambda settings: settings.media_translation_enabled,
        paths=("/ui/translate/media",),
    ),
)


def turned_off(path: str) -> Toggle | None:
    """The toggle that turns ``path`` off right now, or None when the path is served."""
    for toggle in TOGGLES:
        if toggle.covers(path):
            return None if toggle.enabled(get_settings()) else toggle
    return None


class ToggleMiddleware:
    """404 for every route of a translation method that is turned off."""

    def __init__(self, app: ASGIApp, *, refuse: Callable[[Scope, Toggle], Response]) -> None:
        self.app = app
        self.refuse = refuse

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        toggle = turned_off(scope["path"]) if scope["type"] == "http" else None
        if toggle is None:
            await self.app(scope, receive, send)
            return
        await self.refuse(scope, toggle)(scope, receive, send)
