"""`Settings.database_url` from parts (PAR-116): docker-compose.yml passes the database as
host, user, password and name so no password is written into a URL in the compose file."""

import secrets
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy.engine import make_url

from parlance import db
from parlance.config import Settings

DATABASE_ENV = (
    "PARLANCE_DATABASE_URL",
    "PARLANCE_DATABASE_HOST",
    "PARLANCE_DATABASE_PORT",
    "PARLANCE_DATABASE_USER",
    "PARLANCE_DATABASE_PASSWORD",
    "PARLANCE_DATABASE_NAME",
)
# URL-special characters; each test adds random letters, so no fixed credential is in the file.
URL_SPECIAL = "@:/#?%"


@pytest.fixture(autouse=True)
def clean_database_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in DATABASE_ENV:
        monkeypatch.delenv(name, raising=False)


def test_url_is_used_as_given_without_a_host() -> None:
    url = "postgresql+psycopg://db.internal:6543/translations"
    assert Settings(_env_file=None, database_url=url).database_url.get_secret_value() == url


def test_parts_replace_the_url_when_a_host_is_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PARLANCE_DATABASE_URL", "postgresql+psycopg://localhost:5432/other")
    monkeypatch.setenv("PARLANCE_DATABASE_HOST", "postgres")
    monkeypatch.setenv("PARLANCE_DATABASE_USER", "app")
    generated = secrets.token_hex(8)
    monkeypatch.setenv("PARLANCE_DATABASE_PASSWORD", generated)
    monkeypatch.setenv("PARLANCE_DATABASE_NAME", "parlance")

    url = make_url(Settings(_env_file=None).database_url.get_secret_value())

    assert url.drivername == "postgresql+psycopg"
    assert (url.host, url.port, url.username, url.database) == ("postgres", 5432, "app", "parlance")
    assert url.password == generated


def test_secrets_are_not_in_repr_or_model_dump() -> None:
    """PAR-141: no secret value is shown when Settings is printed, logged or dumped."""
    password, google, langfuse = (secrets.token_hex(8) for _ in range(3))
    settings = Settings(
        _env_file=None,
        database_host="db",
        database_password=password,
        google_translate_api_key=google,
        langfuse_public_key="pk-lf-public",
        langfuse_secret_key=langfuse,
    )
    shown = [repr(settings), str(settings), str(settings.model_dump())]
    shown.append(settings.model_dump_json())
    for text in shown:
        for secret in (password, google, langfuse):
            assert secret not in text
    # Still usable where they are needed.
    assert password in settings.database_url.get_secret_value()
    assert settings.google_translate_api_key is not None
    assert settings.google_translate_api_key.get_secret_value() == google


def test_a_url_given_whole_hides_its_password() -> None:
    password = secrets.token_hex(8)
    url = f"postgresql+psycopg://app:{password}@db.internal:5432/parlance"
    settings = Settings(_env_file=None, database_url=url)
    assert password not in repr(settings)
    assert password not in str(settings.model_dump())


@pytest.mark.parametrize("value", ["", "  "])
def test_a_blank_google_key_is_unset(value: str) -> None:
    assert Settings(_env_file=None, google_translate_api_key=value).google_translate_api_key is None


def test_password_with_url_characters_survives_the_round_trip() -> None:
    generated = secrets.token_hex(4) + URL_SPECIAL
    settings = Settings(_env_file=None, database_host="db", database_password=generated)
    assert make_url(settings.database_url.get_secret_value()).password == generated


def test_connect_timeout_defaults_to_a_few_seconds() -> None:
    """PAR-149: an unreachable database fails in seconds, not minutes (libpq's default waits)."""
    assert Settings(_env_file=None).database_connect_timeout_seconds == 3


def test_connect_timeout_below_libpq_minimum_is_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_connect_timeout_seconds=1)


def test_engine_passes_the_connect_timeout_to_the_driver(monkeypatch: pytest.MonkeyPatch) -> None:
    settings = Settings(_env_file=None, database_connect_timeout_seconds=7)
    seen: dict[str, Any] = {}

    def fake_create_engine(url: str, **kwargs: Any) -> object:
        seen.update(kwargs, url=url)
        return object()

    monkeypatch.setattr(db, "get_settings", lambda: settings)
    monkeypatch.setattr(db, "create_engine", fake_create_engine)
    db.get_engine.cache_clear()
    try:
        db.get_engine()
    finally:
        db.get_engine.cache_clear()

    assert seen["connect_args"] == {"connect_timeout": 7}
    assert seen["pool_pre_ping"] is True
    assert seen["url"] == settings.database_url.get_secret_value()
