"""The committed terminology QA demo (PAR-41) matches a fresh run on the same files."""

import json
from pathlib import Path

from parlance.glossary.importer import read_glossary_csv, reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.terminology_qa import TerminologyChecker
from parlance.terminology_qa.batch_file import read_pairs_file
from parlance.terminology_qa.summary import summarize

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "docs" / "results" / "2026-11-09-terminology-qa-v0.2-references"
METADATA = ("pairs_file", "glossary", "checked_at")


def test_committed_demo_matches_a_fresh_run() -> None:
    committed = json.loads((DEMO / "summary.json").read_text(encoding="utf-8"))
    terms = read_glossary_csv(ROOT / committed["glossary"])
    checker = TerminologyChecker(InMemoryGlossaryRepository(terms + reverse_terms(terms)))
    pairs = read_pairs_file(
        ROOT / committed["pairs_file"], source_lang="en", target_lang="th", domain="insurance"
    )
    reports = [checker.check(pair) for pair in pairs]

    assert summarize(reports).model_dump() == {
        k: v for k, v in committed.items() if k not in METADATA
    }
    lines = (DEMO / "results.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line) for line in lines] == [r.model_dump() for r in reports]
    # No manifest.json: the eval results page would list the folder as an eval run.
    assert not (DEMO / "manifest.json").exists()
