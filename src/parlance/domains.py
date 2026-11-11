"""The domain a request is translated in (PAR-107).

A domain selects glossary terms, translation memory entries and register wording
by exact name. ``insurance`` is the best-supported domain and stays the default
when a request leaves the domain out. ``None`` means no domain: no domain section
in the prompt, no glossary or memory lookup, neutral register wording. Callers say
it with an explicit ``null`` or an empty string. ``general`` is not reserved; it is
an ordinary domain name (``data/public/vi-v0.1`` uses it).
"""

DEFAULT_DOMAIN = "insurance"


def normalize_domain(value: object) -> object:
    """Strip a domain string; blank becomes ``None`` (no domain). Other values pass through."""
    if isinstance(value, str):
        return value.strip() or None
    return value


def describe_domain(domain: str | None) -> str:
    """How a domain reads in messages: its name in quotes, or "no domain"."""
    return "no domain" if domain is None else f"domain {domain!r}"
