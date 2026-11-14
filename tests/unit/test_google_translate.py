import json

import httpx
import pytest

from parlance.translators.google_translate import GoogleTranslateError, GoogleTranslator


def _client(handler: httpx.MockTransport) -> httpx.Client:
    return httpx.Client(transport=handler)


def test_sends_v2_request_and_unescapes() -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["key"] = request.headers["X-goog-api-key"]
        seen["url"] = str(request.url)
        seen["body"] = json.loads(request.content)
        return httpx.Response(
            200, json={"data": {"translations": [{"translatedText": "ผู้เอาประกันภัย &amp; คุณ"}]}}
        )

    translator = GoogleTranslator("k123", client=_client(httpx.MockTransport(handler)))
    output = translator.translate(["insured & you"], "en", "th")
    assert output.texts == ["ผู้เอาประกันภัย & คุณ"]
    assert seen["key"] == "k123"  # in a header (PAR-141) ...
    assert "k123" not in str(seen["url"])  # ... never in the URL, which gets logged
    assert seen["url"] == "https://translation.googleapis.com/language/translate/v2"
    assert seen["body"] == {
        "q": ["insured & you"],
        "source": "en",
        "target": "th",
        "format": "text",
    }
    assert output.usage.cost_usd == pytest.approx(13 * 20 / 1_000_000)


def test_error_status_raises() -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(403, text="forbidden"))
    translator = GoogleTranslator("k", client=_client(transport))
    with pytest.raises(GoogleTranslateError, match="403"):
        translator.translate(["x"], "en", "th")


def test_missing_key_is_a_clear_error() -> None:
    with pytest.raises(GoogleTranslateError, match="PARLANCE_GOOGLE_TRANSLATE_API_KEY"):
        GoogleTranslator(None)
