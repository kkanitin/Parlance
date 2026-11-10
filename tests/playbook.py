"""The `uv run parlance ...` commands in docs/playbook-new-domain.md, for the tests that run
them (PAR-119): the unit test runs every command offline, the integration test runs the
Postgres imports. A command added to a `bash` block of the playbook is run automatically.
"""

import re
import shlex
from pathlib import Path

from parlance.config import PROJECT_ROOT

PLAYBOOK = PROJECT_ROOT / "docs" / "playbook-new-domain.md"
TOY_DOMAIN = "logistics"
TOY_DIRECTORY = PROJECT_ROOT / "tests" / "fixtures" / "logistics_domain"
PREFIX = ["uv", "run", "parlance"]
# Commands that write to Postgres; everything else must run without it.
POSTGRES_COMMANDS = (("glossary", "import"), ("memory", "import"))
RUN_PLACEHOLDER = "runs/<run-id>"

BASH_BLOCK = re.compile(r"^```bash\n(.*?)^```", re.MULTILINE | re.DOTALL)


def playbook_commands(path: Path = PLAYBOOK) -> list[list[str]]:
    """Each `uv run parlance` line of the playbook's bash blocks, as CLI arguments."""
    commands = []
    for block in BASH_BLOCK.findall(path.read_text(encoding="utf-8")):
        for line in block.replace("\\\n", " ").splitlines():
            words = shlex.split(line, comments=True)
            if words[: len(PREFIX)] == PREFIX:
                commands.append(words[len(PREFIX) :])
    return commands


def needs_postgres(arguments: list[str]) -> bool:
    return tuple(arguments[:2]) in POSTGRES_COMMANDS
