"""Refuse an oversized upload before its body is read (PAR-143).

FastAPI parses a multipart form (spooling the file to disk) before the route runs,
so a size check in the route bounds memory but not what a client can send. This ASGI
middleware looks at the request's `Content-Length` first, for the upload routes only:

- over the path's limit (its configured file limit plus `ENVELOPE_BYTES` for the multipart
  boundaries and the other form fields) → 413, and the body is never read;
- no `Content-Length` (a chunked upload, whose size is unknown up front) → 411.
  Browsers and HTTP clients send a length for a form post.

The route still checks the file itself against the exact limit. A reverse proxy in
front of the app should refuse the same size (`docs/deploy.md`).
"""

from collections.abc import Callable, Collection

from starlette.responses import Response
from starlette.types import ASGIApp, Receive, Scope, Send

# Room for the multipart envelope: boundaries, part headers and the small form fields.
ENVELOPE_BYTES = 1024 * 1024

# How a refusal is answered: (scope, status code, message) -> response.
Refusal = Callable[[Scope, int, str], Response]


class UploadLimitMiddleware:
    """413/411 for an upload route whose declared body is too large or unknown."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        paths: Collection[str],
        max_bytes: Callable[[str], int],
        refuse: Refusal,
        envelope_bytes: int = ENVELOPE_BYTES,
    ) -> None:
        self.app = app
        self.paths = frozenset(paths)
        # The limit for a path, read per request, so tests and settings can change it.
        self.max_bytes = max_bytes
        self.refuse = refuse
        self.envelope_bytes = envelope_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] != "POST" or scope["path"] not in self.paths:
            await self.app(scope, receive, send)
            return
        message = self._check(scope)
        if message is None:
            await self.app(scope, receive, send)
            return
        status, text = message
        await self.refuse(scope, status, text)(scope, receive, send)

    def _check(self, scope: Scope) -> tuple[int, str] | None:
        """(status, message) when the request must be refused, else None."""
        max_bytes = self.max_bytes(scope["path"])
        limit = f"the limit is {max_bytes / 1024 / 1024:.0f} MB"
        declared = _content_length(scope)
        if declared is None:
            return 411, f"Send the upload with a Content-Length header; {limit}"
        if declared > max_bytes + self.envelope_bytes:
            return 413, f"The upload is {declared / 1024 / 1024:.1f} MB; {limit}"
        return None


def _content_length(scope: Scope) -> int | None:
    """The request's declared body size; None when absent or not a plain number."""
    for name, value in scope["headers"]:
        if name == b"content-length":
            text = value.decode("latin-1").strip()
            return int(text) if text.isdigit() else None
    return None
