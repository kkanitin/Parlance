"""Prompt templates ship inside the package, so a built wheel works (PAR-145); the wheel
is typed and carries its licence (PAR-146).

Offline: the wheel is built in-process through hatchling's PEP 517 hook (a dev
dependency), not by an isolated build that would download it.
"""

import zipfile
from pathlib import Path

import pytest
from hatchling.build import build_wheel

from parlance.config import PACKAGED_PROMPTS, PROJECT_ROOT, Settings
from parlance.prompt_template import PromptTemplate

# Template ids recorded in run manifests. A v1 file must never change (a wording change
# is a new version), so these ids keep old and new runs comparable.
TEMPLATE_IDS = {
    "translate.v1.md": "translate.v1@8efe4b52",
    "judge.v1.md": "judge.v1@d70a7eb4",
    "critique.v1.md": "critique.v1@b5a6a267",
    "refine.v1.md": "refine.v1@d3e127e8",
    "summarize_document.v1.md": "summarize_document.v1@5f22c920",
    "propose_terms.v1.md": "propose_terms.v1@18ff188d",
    "translate.v2.md": "translate.v2@95448e2c",
    "critique.v2.md": "critique.v2@675b0386",
    "translate.v3.md": "translate.v3@8e3ebf8f",
    "naturalize.v2.md": "naturalize.v2@f45cd91a",
}


@pytest.mark.parametrize(("name", "template_id"), sorted(TEMPLATE_IDS.items()))
def test_packaged_template_id_is_unchanged(name: str, template_id: str) -> None:
    assert PromptTemplate(PACKAGED_PROMPTS / name).template_id == template_id


def test_prompts_default_to_the_packaged_templates(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PARLANCE_PROMPTS_DIR", raising=False)
    assert Settings(_env_file=None).prompt_templates == PACKAGED_PROMPTS


def test_prompts_dir_overrides_the_packaged_templates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PARLANCE_PROMPTS_DIR", str(tmp_path))
    assert Settings(_env_file=None).prompt_templates == tmp_path


def test_run_folders_default_to_the_working_directory(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("PARLANCE_RUNS_DIR", "PARLANCE_RESULTS_DIR"):
        monkeypatch.delenv(name, raising=False)
    settings = Settings(_env_file=None)
    assert settings.runs_dir == Path("runs")
    assert settings.results_dir == Path("docs") / "results"


def test_wheel_contains_the_prompt_templates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(PROJECT_ROOT)  # PEP 517 hooks run from the project directory
    wheel = tmp_path / build_wheel(str(tmp_path))
    with zipfile.ZipFile(wheel) as archive:
        names = set(archive.namelist())
        [metadata_name] = [n for n in names if n.endswith(".dist-info/METADATA")]
        metadata = archive.read(metadata_name).decode("utf-8")
    for name in TEMPLATE_IDS:
        assert f"parlance/prompts/{name}" in names
    assert "parlance/py.typed" in names  # typed package (PEP 561, PAR-146)
    assert "License-Expression: MIT" in metadata.splitlines()  # PEP 639 (PAR-146)
    assert any(n.endswith(".dist-info/licenses/LICENSE") for n in names)
