"""Every GitHub Action is pinned by commit SHA with its version in a comment (PAR-146).

A tag can be moved to other code; a commit cannot. Offline: reads the workflow files only.
"""

import re
from pathlib import Path

import pytest

from parlance.config import PROJECT_ROOT

WORKFLOWS = sorted((PROJECT_ROOT / ".github" / "workflows").glob("*.yml"))
USES = re.compile(r"^\s*-?\s*uses:\s*(\S+)(.*)$", re.MULTILINE)
PINNED = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40}$")
VERSION_COMMENT = re.compile(r"^\s*# v\d+(\.\d+)*$")


@pytest.mark.parametrize("workflow", WORKFLOWS, ids=lambda path: path.name)
def test_actions_are_pinned_by_commit(workflow: Path) -> None:
    uses = USES.findall(workflow.read_text(encoding="utf-8"))
    assert uses, f"{workflow.name} uses no actions"
    for action, comment in uses:
        assert PINNED.match(action), f"{workflow.name}: pin {action} by commit SHA"
        assert VERSION_COMMENT.match(comment), f"{workflow.name}: add '# vX.Y.Z' after {action}"
