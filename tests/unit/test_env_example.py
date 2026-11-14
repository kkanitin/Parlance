"""`.env.example` names every variable Parlance reads and holds no secret (PAR-114).

Offline: reads the files only. A variable counts as listed whether it is set or commented
out (`# PARLANCE_X=`), because optional settings are shown commented.
"""

import re

import pytest
from pydantic import AliasChoices

from parlance.config import PROJECT_ROOT, Settings

ENV_EXAMPLE = (PROJECT_ROOT / ".env.example").read_text(encoding="utf-8")
LINE = re.compile(r"^#?\s*([A-Z][A-Z0-9_]*)=(.*)$", re.MULTILINE)
LISTED = {name for name, _value in LINE.findall(ENV_EXAMPLE)}
COMPOSE_FILES = ("docker-compose.yml", "docker-compose.local-llm.yml")
COMPOSE_VARIABLE = re.compile(r"\$\{([A-Z][A-Z0-9_]*)")
SECRET = re.compile(r"(API_KEY|SECRET|SECRET_KEY|TOKEN)$")  # not ..._PER_1K_INPUT_TOKENS


def environment_names(field: str) -> list[str]:
    """The environment variables that set ``Settings.<field>``."""
    alias = Settings.model_fields[field].validation_alias
    if isinstance(alias, str):
        return [alias]
    if isinstance(alias, AliasChoices):
        return [choice for choice in alias.choices if isinstance(choice, str)]
    return [f"PARLANCE_{field.upper()}"]


@pytest.mark.parametrize("field", sorted(Settings.model_fields))
def test_every_setting_is_listed(field: str) -> None:
    names = environment_names(field)
    assert LISTED & set(names), f"add {names[0]} to .env.example (setting {field!r})"


@pytest.mark.parametrize("compose_file", COMPOSE_FILES)
def test_every_compose_variable_is_listed(compose_file: str) -> None:
    text = (PROJECT_ROOT / compose_file).read_text(encoding="utf-8")
    missing = sorted(set(COMPOSE_VARIABLE.findall(text)) - LISTED)
    assert not missing, f"add {missing} from {compose_file} to .env.example"


def test_no_secret_has_a_value() -> None:
    filled = [name for name, value in LINE.findall(ENV_EXAMPLE) if SECRET.search(name) and value]
    assert not filled, f"keys and secrets in .env.example must be empty: {filled}"
