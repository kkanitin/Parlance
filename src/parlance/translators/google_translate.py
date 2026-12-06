"""Google Cloud Translation baseline (Basic / v2 REST, API-key auth).

v2 is used because it accepts a plain API key from the environment; v3
(Advanced) expects service-account credentials.
"""

import html

import httpx

from parlance.models import Usage
from parlance.translators.base import SegmentTranslation

ENDPOINT = "https://translation.googleapis.com/language/translate/v2"
MAX_SEGMENTS_PER_REQUEST = 128  # API limit on `q`
# List price for Cloud Translation Basic: USD 20 per million characters.
# Check https://cloud.google.com/translate/pricing before quoting results.
USD_PER_CHARACTER = 20 / 1_000_000


class GoogleTranslateError(RuntimeError):
    """Google API returned an error or is not configured."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code  # HTTP status; 429 is a rate limit (eval retries it)


class GoogleTranslator:
    """Context-free NMT baseline."""

    name = "google/translate-v2-nmt"
    endpoint = ENDPOINT

    def __init__(self, api_key: str | None, client: httpx.Client | None = None) -> None:
        if not api_key:
            raise GoogleTranslateError("Set PARLANCE_GOOGLE_TRANSLATE_API_KEY to use --mode google")
        self._api_key = api_key
        self._client = client or httpx.Client(timeout=30.0)

    def translate(
        self,
        segments: list[str],
        source_lang: str,
        target_lang: str,
        target_locale: str | None = None,  # Google offers no English variant to choose
    ) -> SegmentTranslation:
        texts: list[str] = []
        for start in range(0, len(segments), MAX_SEGMENTS_PER_REQUEST):
            batch = segments[start : start + MAX_SEGMENTS_PER_REQUEST]
            # The key goes in a header, never the URL: URLs get logged (httpx logs each
            # request URL at INFO) and the key would be written with them.
            response = self._client.post(
                ENDPOINT,
                headers={"X-goog-api-key": self._api_key},
                json={"q": batch, "source": source_lang, "target": target_lang, "format": "text"},
            )
            if response.status_code != 200:
                raise GoogleTranslateError(
                    f"Google Translate {response.status_code}: {response.text}",
                    status_code=response.status_code,
                )
            # format=text should return plain text; unescape defensively anyway.
            texts += [
                html.unescape(t["translatedText"]) for t in response.json()["data"]["translations"]
            ]
        characters = sum(len(s) for s in segments)
        return SegmentTranslation(
            texts=texts,
            model=self.name,
            usage=Usage(cost_usd=characters * USD_PER_CHARACTER, pricing="provider"),
        )
