"""Errors every layer may raise or catch: request errors and model-call failures.

`RequestError` is the base class of errors a caller made in the request (PAR-138). The
API maps `RequestError` to HTTP 422 with its message, and every other exception
to a 500 with a fixed message. So a `RequestError` message is shown to the caller and
must never contain request text (the text to translate, a document's content); naming
the bad value of a short field (a language code, a register id, a model name) is fine.

A `RequestError` is a `ValueError`, so code that catches `ValueError` still catches it.

`ModelCallError` wraps a failed LLM or machine-translation call; the pipeline, the
scorer and the second passes raise it, so callers can retry a rate limit.

This module imports nothing, so any layer can use it.
"""


class RequestError(ValueError):
    """The request asks for something that does not exist or is not allowed."""


class ModelCallError(RuntimeError):
    """The LLM or machine-translation back-end failed (auth, timeout, rate limit...)."""
