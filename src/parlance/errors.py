"""The base class of errors a caller made in the request (PAR-138).

The API maps `RequestError` to HTTP 422 with its message, and every other exception
to a 500 with a fixed message. So a `RequestError` message is shown to the caller and
must never contain request text (the text to translate, a document's content); naming
the bad value of a short field (a language code, a register id, a model name) is fine.

A `RequestError` is a `ValueError`, so code that catches `ValueError` still catches it.
This module imports nothing, so any layer can use it.
"""


class RequestError(ValueError):
    """The request asks for something that does not exist or is not allowed."""
