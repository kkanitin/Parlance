"""Translating with no domain, or a domain with no glossary or memory (PAR-107)."""

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from parlance import cli
from parlance.api.app import app, get_document_options, get_pipeline
from parlance.api.dependencies import DocumentOptions
from parlance.config import Settings
from parlance.documents.service import DocumentLimits
from parlance.domains import DEFAULT_DOMAIN, describe_domain, normalize_domain
from parlance.eval import cli as eval_cli
from parlance.eval.runs import RunStore
from parlance.glossary.importer import reverse_terms
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.models import GlossaryTerm, LangPair, Mode, ReviewDecision, TranslationRequest
from parlance.pipeline.modes import mode_variant, with_domain_label, with_model, without_domain
from parlance.pipeline.runner import TranslationPipeline
from parlance.prompt_template import PromptBuilder
from parlance.terminology_qa.check import check_pair
from parlance.translation_memory.embedder import HashingEmbedder
from parlance.translation_memory.importer import read_memory_file, reverse_entries
from parlance.translation_memory.repository import (
    EmptyTranslationMemoryRepository,
    InMemoryTranslationMemoryRepository,
)
from parlance.translation_memory.review import write_reviews
from tests.fakes import FakeChatModel

# Both methods are off by default (PAR-246).
pytestmark = pytest.mark.usefixtures("translation_methods_on")

ROOT = Path(__file__).resolve().parents[2]
PROMPTS_DIR = ROOT / "src" / "parlance" / "prompts"
GLOSSARY_CSV = ROOT / "data" / "glossary.csv"
MEMORY_CSV = ROOT / "data" / "translation_memory.csv"
SMOKE = ROOT / "tests" / "fixtures" / "smoke.jsonl"
DOCX = ROOT / "tests" / "fixtures" / "documents" / "policy_en.docx"
SOURCE = "If the premium is not paid by the due date, the policy will lapse."
SECTIONS = ("Domain:", "Required terminology", "Approved translations")


def _pipeline(terms: list[GlossaryTerm], chat: FakeChatModel | None = None) -> TranslationPipeline:
    entries = read_memory_file(MEMORY_CSV)
    return TranslationPipeline(
        glossary=InMemoryGlossaryRepository(terms + reverse_terms(terms)),
        memory=InMemoryTranslationMemoryRepository(
            HashingEmbedder(), entries + reverse_entries(entries)
        ),
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=chat or FakeChatModel(),
    )


# --- the domain value ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("value", "expected"), [("", None), ("  ", None), (None, None), (" travel ", "travel")]
)
def test_blank_or_null_domain_means_no_domain(value: str | None, expected: str | None) -> None:
    assert normalize_domain(value) == expected
    request = TranslationRequest(text="x", source_lang="en", target_lang="th", domain=value)
    assert request.domain == expected


def test_omitted_domain_stays_insurance() -> None:
    assert TranslationRequest(text="x", source_lang="en", target_lang="th").domain == "insurance"
    assert DEFAULT_DOMAIN == "insurance"
    assert describe_domain(None) == "no domain"
    assert describe_domain("travel") == "domain 'travel'"


# --- pipeline ------------------------------------------------------------------------


@pytest.mark.parametrize("domain", [None, "", "cooking"])
def test_full_mode_without_domain_data_translates_with_no_context_sections(
    glossary_terms: list[GlossaryTerm], domain: str | None
) -> None:
    chat = FakeChatModel()
    request = TranslationRequest(
        text=SOURCE, source_lang="en", target_lang="th", mode=Mode.FULL, domain=domain
    )
    result = _pipeline(glossary_terms, chat).translate(request)

    assert result.text == SOURCE.upper()
    assert result.domain == (domain or None)
    assert result.matched_terms == []
    assert result.memory == []
    assert result.terms.accuracy is None
    _, user = chat.prompts[0]
    assert "Required terminology" not in user
    assert "Approved translations" not in user
    # A named domain without data still names itself; no domain has no domain section.
    assert ("Domain: cooking." in user) is (domain == "cooking")
    assert "Register: Use formal written Thai (ภาษาเขียนทางการ). Do not" in user


def test_insurance_still_gets_glossary_and_memory(glossary_terms: list[GlossaryTerm]) -> None:
    chat = FakeChatModel()
    request = TranslationRequest(text=SOURCE, source_lang="en", target_lang="th", mode=Mode.FULL)
    result = _pipeline(glossary_terms, chat).translate(request)
    assert result.domain == "insurance"
    assert result.matched_terms
    assert result.memory
    _, user = chat.prompts[0]
    for marker in SECTIONS:
        assert marker in user


# --- CLI and API ---------------------------------------------------------------------


def test_cli_translate_with_empty_domain() -> None:
    args = ["translate", "--dry-run", "--mode", "full", "--glossary-csv", str(GLOSSARY_CSV)]
    result = CliRunner().invoke(cli.app, [*args, "--domain", "", SOURCE])
    assert result.exit_code == 0, result.output
    for marker in SECTIONS:
        assert marker not in result.output
    assert "Register:" in result.output
    assert "insurance" not in result.output


@pytest.fixture
def client(glossary_terms: list[GlossaryTerm]) -> Iterator[TestClient]:
    app.dependency_overrides[get_pipeline] = lambda: _pipeline(glossary_terms)
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.mark.parametrize(
    ("payload", "domain"),
    [({"domain": None}, None), ({"domain": ""}, None), ({}, "insurance")],
    ids=["null", "empty", "omitted"],
)
def test_api_translate_domain(client: TestClient, payload: dict[str, Any], domain: str) -> None:
    body = {"text": SOURCE, "source_lang": "en", "target_lang": "th", "mode": "full", **payload}
    response = client.post("/translate", json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["domain"] == domain
    assert bool(result["matched_terms"]) is (domain is not None)


class _RecordingGlossary(InMemoryGlossaryRepository):
    """Records the domain of every glossary lookup."""

    def __init__(self, terms: list[GlossaryTerm]) -> None:
        super().__init__(terms + reverse_terms(terms))
        self.domains_asked: list[str | None] = []

    def terms_for(self, pair: LangPair, domain: str | None) -> list[GlossaryTerm]:
        self.domains_asked.append(domain)
        return super().terms_for(pair, domain)


@pytest.mark.parametrize(
    ("form", "domain"),
    [({}, "insurance"), ({"domain": ""}, None), ({"domain": "travel"}, "travel")],
    ids=["omitted", "empty", "named"],
)
def test_api_document_domain(
    glossary_terms: list[GlossaryTerm], form: dict[str, str], domain: str | None
) -> None:
    glossary = _RecordingGlossary(glossary_terms)
    chat = FakeChatModel()
    pipeline = TranslationPipeline(
        glossary=glossary,
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS_DIR),
        chat_model=chat,
    )
    app.dependency_overrides[get_pipeline] = lambda: pipeline
    app.dependency_overrides[get_document_options] = lambda: DocumentOptions(
        limits=DocumentLimits(max_bytes=5 * 1024 * 1024, max_pages=50, max_blocks=500),
        concurrency=1,
        prefer_docling=False,
    )
    try:
        response = TestClient(app).post(
            "/translate/document",
            files={"file": ("policy.docx", DOCX.read_bytes())},
            # `full`, not the `document` default: this checks the domain, in v1's layout.
            data={"source_lang": "en", "target_lang": "th", "mode": "full", **form},
        )
    finally:
        app.dependency_overrides.clear()

    assert response.status_code == 200, response.text
    # Every lookup is for the request's domain; no domain asks with None (no terms).
    assert set(glossary.domains_asked) == ({domain} if domain else {None})
    _, user = chat.prompts[0]
    assert ("Domain:" in user) is (domain is not None)
    assert ("insurance" in user) is (domain == "insurance")
    assert "Register: Use formal written Thai" in user


# --- terminology QA and review -------------------------------------------------------


def test_qa_with_no_domain_says_there_is_nothing_to_check(
    glossary_terms: list[GlossaryTerm],
) -> None:
    glossary = InMemoryGlossaryRepository(glossary_terms)
    report = check_pair(SOURCE, "x", "en", "th", glossary, domain=None)
    assert report.note == "No domain given: there is no glossary to check against."
    assert report.terms == []
    assert report.accuracy is None

    unknown = check_pair(SOURCE, "x", "en", "th", glossary, domain="cooking")
    assert unknown.note is not None
    assert "domain 'cooking'" in unknown.note

    insurance = check_pair(SOURCE, "x", "en", "th", glossary)
    assert insurance.note is None
    assert "note" not in insurance.model_dump()  # JSON reports read as before


def test_qa_cli_prints_the_note() -> None:
    args = ["qa", "--glossary-csv", str(GLOSSARY_CSV), "--domain", "", SOURCE, "x"]
    result = CliRunner().invoke(cli.app, args)
    assert result.exit_code == 0, result.output
    assert "No domain given: there is no glossary to check against." in result.output


def test_api_qa_with_null_domain(client: TestClient) -> None:
    body = {"source_text": SOURCE, "target_text": "x", "source_lang": "en", "target_lang": "th"}
    response = client.post("/qa", json={**body, "domain": None})
    assert response.status_code == 200, response.text
    assert response.json()["note"].startswith("No domain given")


def test_review_without_a_domain_is_rejected_with_a_clear_reason() -> None:
    memory = InMemoryTranslationMemoryRepository(HashingEmbedder())
    decision = ReviewDecision(
        action="correct",
        source_text=SOURCE,
        target_text="หากไม่ชำระ",
        source_lang="en",
        target_lang="th",
        domain=None,
        reviewer="me",
    )
    [outcome] = write_reviews(memory, [decision])
    assert outcome.status == "rejected"
    assert outcome.reason == "no domain: choose a domain to save this pair to translation memory"


# --- eval ----------------------------------------------------------------------------


def test_no_domain_variant_labels() -> None:
    full = mode_variant(Mode.FULL)
    assert without_domain(full).label == "full-no-domain"
    assert without_domain(with_model(full, "m")).label == "full-no-domain@m"
    assert with_model(without_domain(full), "m").label == "full-no-domain@m"
    assert with_domain_label("full-no-domain@m") == "full@m"
    assert with_domain_label("full") is None
    with pytest.raises(ValueError, match="does not use a domain"):
        without_domain(mode_variant(Mode.GOOGLE))


def test_eval_no_domain_variant_is_compared_with_its_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings.model_validate({"llm_model": "fake/default", "embedder": "hashing"})
    monkeypatch.setattr(eval_cli, "get_settings", lambda: settings)
    chat = FakeChatModel()
    monkeypatch.setattr("parlance.pipeline.factory.LiteLLMChatModel", lambda **_: chat)
    monkeypatch.setattr(eval_cli, "describe_local_model", lambda *_: None)
    args = ["eval", "--set", str(SMOKE), "--modes", "full", "--no-domain", "full"]
    args += ["--glossary-csv", str(GLOSSARY_CSV), "--memory-file", str(MEMORY_CSV)]
    result = CliRunner().invoke(
        cli.app, [*args, "--out", str(tmp_path), "--bootstrap-resamples", "50", "--quiet"]
    )
    assert result.exit_code == 0, result.output
    [run_dir] = tmp_path.iterdir()

    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["modes"] == ["full", "full-no-domain"]
    assert manifest["no_domain_variants"] == ["full-no-domain"]

    summary = (run_dir / "summary.md").read_text(encoding="utf-8")
    assert "## Domain (`<mode>` minus `<mode>-no-domain`)" in summary
    assert "| en->th | full | full-no-domain |" in summary

    comparisons = json.loads((run_dir / "comparisons.json").read_text(encoding="utf-8"))
    domain_rows = [c for c in comparisons["comparisons"] if c["table"] == "domain"]
    assert domain_rows
    assert all(c["baseline"] == "full-no-domain" for c in domain_rows)

    lines = [json.loads(line) for line in (run_dir / "results.jsonl").open(encoding="utf-8")]
    no_domain = [r for r in lines if r["mode"] == "full-no-domain"]
    assert no_domain
    assert all(r["result"]["domain"] is None for r in no_domain)
    assert all(r["result"]["matched_terms"] == [] for r in no_domain)
    # Scored against the item's own glossary: expected terms are still checked.
    assert any(r["expected_terms"]["hit"] or r["expected_terms"]["missed"] for r in no_domain)
    detail = RunStore({"runs": tmp_path}).get_run(f"runs/{run_dir.name}")
    assert {"domain", "scores"} <= {t.key for t in detail.tables}
    prompts = [user for _, user in chat.prompts]
    assert sum("Required terminology" in user for user in prompts) <= len(prompts) // 2


# --- listing domains (PAR-108) ---------------------------------------------------------


def test_pipeline_lists_domains_from_glossary_and_memory(
    glossary_terms: list[GlossaryTerm],
) -> None:
    pipeline = _pipeline(glossary_terms)
    assert pipeline.domains() == ["insurance"]
    travel = glossary_terms[0].model_copy(update={"term_id": "trv-001", "domain": "travel"})
    pipeline._glossary.upsert([travel])
    entry = read_memory_file(MEMORY_CSV)[0].model_copy(update={"domain": "general"})
    pipeline._memory.add([entry])  # type: ignore[attr-defined]
    assert pipeline.domains() == ["general", "insurance", "travel"]


def test_stores_that_cannot_list_domains_contribute_none(
    glossary_terms: list[GlossaryTerm],
) -> None:
    class Opaque:
        def terms_for(self, pair: object, domain: str | None) -> list[GlossaryTerm]:
            return []

        def upsert(self, terms: object) -> int:
            return 0

    pipeline = TranslationPipeline(
        glossary=Opaque(),
        memory=EmptyTranslationMemoryRepository(),
        prompt_builder=PromptBuilder(PROMPTS_DIR),
    )
    assert pipeline.domains() == []
