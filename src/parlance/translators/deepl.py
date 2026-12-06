"""DeepL API baseline (PAR-203): a second external machine translation to compare with.

`POST /v2/translate` with the key in the ``Authorization: DeepL-Auth-Key`` header (never
the URL, PAR-141). Free-plan keys end in ``:fx`` and use ``api-free.deepl.com``; other keys
use ``api.deepl.com``. Up to 50 texts go in one request. A 429 is a rate limit (eval
retries it); 456 means the account's character quota is used up, which is not retried.

English as a target must name a variant (``EN-US`` or ``EN-GB``): Parlance asks for the
item's target locale, ``EN-US`` for en-US and ``EN-GB`` for any other (en-GB is English's
default locale), so the gates and the critic judge DeepL in the spelling it was asked
for. A language pair DeepL does not offer raises `UnsupportedDirectionError` before
any call, so an eval run reports the direction as unsupported instead of failing.
"""

import httpx

from parlance.models import Usage
from parlance.translators.base import SegmentTranslation, UnsupportedDirectionError

PRO_ENDPOINT = "https://api.deepl.com/v2/translate"
FREE_ENDPOINT = "https://api-free.deepl.com/v2/translate"
FREE_KEY_SUFFIX = ":fx"
MAX_TEXTS_PER_REQUEST = 50  # API limit on `text`
QUOTA_EXCEEDED_STATUS = 456
MODEL_TYPES = ("latency_optimized", "quality_optimized")
# Parlance language code -> DeepL source and target codes. Every Parlance profile (en, th,
# ja, vi) is offered for text translation (DeepL release notes, 2025).
SOURCE_CODES = {"en": "EN", "th": "TH", "ja": "JA", "vi": "VI"}
TARGET_CODES = {"en": "EN-GB", "th": "TH", "ja": "JA", "vi": "VI"}
US_ENGLISH = "en-US"


def target_code(target_lang: str, target_locale: str | None) -> str:
    """DeepL's target code: English names its variant, from the locale (en-GB by default)."""
    if target_lang == "en" and (target_locale or "").lower() == US_ENGLISH.lower():
        return "EN-US"
    return TARGET_CODES[target_lang]


class DeepLError(RuntimeError):
    """The DeepL API returned an error or is not configured."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code  # HTTP status; 429 is a rate limit (eval retries it)


def endpoint_for(api_key: str) -> str:
    """The free or pro endpoint, by the key's ``:fx`` suffix."""
    return FREE_ENDPOINT if api_key.endswith(FREE_KEY_SUFFIX) else PRO_ENDPOINT


class DeepLTranslator:
    """Context-free machine translation through the DeepL API."""

    def __init__(
        self,
        api_key: str | None,
        *,
        model_type: str = "quality_optimized",
        usd_per_million_characters: float = 25.0,
        client: httpx.Client | None = None,
    ) -> None:
        if not api_key:
            raise DeepLError("Set PARLANCE_DEEPL_API_KEY to use --mode deepl")
        if model_type not in MODEL_TYPES:
            raise DeepLError(f"DeepL model_type must be one of {MODEL_TYPES}, got {model_type!r}")
        self._api_key = api_key
        self._model_type = model_type
        self._usd_per_character = usd_per_million_characters / 1_000_000
        self._client = client or httpx.Client(timeout=30.0)
        self.endpoint = endpoint_for(api_key)
        self.name = f"deepl/{model_type}"

    def supports(self, source_lang: str, target_lang: str) -> bool:
        """True when DeepL offers text translation from ``source_lang`` to ``target_lang``."""
        return source_lang in SOURCE_CODES and target_lang in TARGET_CODES

    def translate(
        self,
        segments: list[str],
        source_lang: str,
        target_lang: str,
        target_locale: str | None = None,
    ) -> SegmentTranslation:
        if not self.supports(source_lang, target_lang):
            raise UnsupportedDirectionError(
                f"DeepL does not translate {source_lang}->{target_lang}"
            )
        texts: list[str] = []
        for start in range(0, len(segments), MAX_TEXTS_PER_REQUEST):
            batch = segments[start : start + MAX_TEXTS_PER_REQUEST]
            # The key goes in a header, never the URL: httpx logs each request URL at INFO.
            response = self._client.post(
                self.endpoint,
                headers={"Authorization": f"DeepL-Auth-Key {self._api_key}"},
                json={
                    "text": batch,
                    "source_lang": SOURCE_CODES[source_lang],
                    "target_lang": target_code(target_lang, target_locale),
                    "model_type": self._model_type,
                },
            )
            if response.status_code != 200:
                quota = response.status_code == QUOTA_EXCEEDED_STATUS
                note = " (character quota used up)" if quota else ""
                raise DeepLError(
                    f"DeepL {response.status_code}{note}: {response.text}",
                    status_code=response.status_code,
                )
            texts += [t["text"] for t in response.json()["translations"]]
        characters = sum(len(s) for s in segments)
        return SegmentTranslation(
            texts=texts,
            model=self.name,
            usage=Usage(cost_usd=characters * self._usd_per_character, pricing="configured"),
        )
