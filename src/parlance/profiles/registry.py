"""Profile registry: the single place where a language code becomes behaviour."""

from parlance.errors import RequestError
from parlance.profiles.base import LanguageProfile, RegisterOption
from parlance.profiles.en import EnglishProfile
from parlance.profiles.ja import JapaneseProfile
from parlance.profiles.th import ThaiProfile
from parlance.profiles.vi import VietnameseProfile

_PROFILES: dict[str, LanguageProfile] = {}


class UnknownLanguageError(RequestError):
    """Raised when no profile is registered for a language code."""


class UnknownRegisterError(RequestError):
    """Raised when a register id is not one of the target profile's registers."""


def register_profile(profile: LanguageProfile) -> None:
    """Add (or replace) a language profile. Call at import time of a plug-in."""
    _PROFILES[profile.code] = profile


def get_profile(code_or_locale: str) -> LanguageProfile:
    """Look up a profile by ``"th"`` or ``"th-TH"``."""
    code = code_or_locale.split("-", maxsplit=1)[0].lower()
    try:
        return _PROFILES[code]
    except KeyError:
        known = ", ".join(sorted(_PROFILES))
        raise UnknownLanguageError(f"No profile for {code_or_locale!r}; known: {known}") from None


def available_languages() -> list[str]:
    """Codes of all registered profiles."""
    return sorted(_PROFILES)


def resolve_register(profile: LanguageProfile, register_id: str | None) -> RegisterOption:
    """Return the requested register, or the profile default when None."""
    wanted = register_id or profile.default_register
    for option in profile.register_options():
        if option.id == wanted:
            return option
    ids = [o.id for o in profile.register_options()]
    raise UnknownRegisterError(
        f"Register {wanted!r} not valid for {profile.code}; choose from {ids}"
    )


register_profile(ThaiProfile())
register_profile(EnglishProfile())
register_profile(JapaneseProfile())
register_profile(VietnameseProfile())
