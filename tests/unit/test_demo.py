"""The 5-minute demo works (PAR-117): seeding, the review sheet, the saved run, and every
`uv run parlance` command in docs/demo.md with no database and no API key."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError, ProgrammingError
from typer.testing import CliRunner

from parlance import cli
from parlance.api.app import app
from parlance.api.dependencies import get_pipeline, get_review_memory, get_run_store
from parlance.commands import demo
from parlance.config import PROJECT_ROOT, Settings
from parlance.eval.runs import RunStore
from parlance.fact_check import check_facts
from parlance.glossary.repository import InMemoryGlossaryRepository
from parlance.pipeline.factory import build_pipeline
from parlance.profiles import get_profile
from parlance.translation_memory.embedder import HashingEmbedder
from parlance.translation_memory.repository import InMemoryTranslationMemoryRepository
from parlance.translation_memory.review_file import read_sheet_rows
from tests.playbook import playbook_commands

SHEET = PROJECT_ROOT / demo.REVIEW_SHEET
DEMO_COMMANDS = playbook_commands(PROJECT_ROOT / "docs" / "demo.md")
KEYS = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY")


@pytest.fixture
def stores(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[InMemoryGlossaryRepository, InMemoryTranslationMemoryRepository]:
    """`demo seed` writes to these instead of Postgres."""
    glossary = InMemoryGlossaryRepository()
    memory = InMemoryTranslationMemoryRepository(HashingEmbedder())
    monkeypatch.setattr(demo, "get_settings", lambda: Settings(embedder="hashing"))
    monkeypatch.setattr(demo, "get_engine", lambda: None)
    monkeypatch.setattr(demo, "PostgresGlossaryRepository", lambda _: glossary)
    monkeypatch.setattr(demo, "PostgresTranslationMemoryRepository", lambda *_: memory)
    return glossary, memory


def test_seed_loads_both_directions_and_can_run_again(
    stores: tuple[InMemoryGlossaryRepository, InMemoryTranslationMemoryRepository],
) -> None:
    glossary, memory = stores
    first = CliRunner().invoke(cli.app, ["demo", "seed"])
    assert first.exit_code == 0, first.output
    assert "Glossary: 30 terms" in first.output
    assert "24 segments, both directions (24 new, 0 already stored)" in first.output
    assert glossary.domains() == ["insurance"]
    assert len(memory) == 24

    again = CliRunner().invoke(cli.app, ["demo", "seed"])
    assert again.exit_code == 0, again.output
    assert "(0 new, 24 already stored)" in again.output
    assert len(memory) == 24


@pytest.mark.parametrize(
    ("error", "hint"),
    [
        (OperationalError("INSERT", {}, ConnectionError("refused")), "cannot reach Postgres"),
        (ProgrammingError("INSERT", {}, Exception("no table")), "no Parlance tables"),
    ],
)
def test_seed_says_what_to_start(
    monkeypatch: pytest.MonkeyPatch, error: Exception, hint: str
) -> None:
    class Down:
        def upsert(self, terms: object) -> int:
            raise error

    monkeypatch.setattr(demo, "get_engine", lambda: None)
    monkeypatch.setattr(demo, "PostgresGlossaryRepository", lambda _: Down())
    result = CliRunner().invoke(cli.app, ["demo", "seed"])
    assert result.exit_code == 1
    assert hint in result.output
    assert "docker compose up" in result.output


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """The app on the demo's data with no API key: LiteLLM itself refuses the call."""
    for key in KEYS:
        monkeypatch.setenv(key, "")
    settings = Settings(llm_model="anthropic/claude-sonnet-5-5", embedder="hashing")
    pipeline = build_pipeline(
        settings, glossary_csv=demo.GLOSSARY, memory_file=demo.TRANSLATION_MEMORY
    )
    memory = InMemoryTranslationMemoryRepository(HashingEmbedder())
    app.dependency_overrides[get_pipeline] = lambda: pipeline
    app.dependency_overrides[get_review_memory] = lambda: memory
    app.dependency_overrides[get_run_store] = lambda: RunStore(
        {"results": PROJECT_ROOT / "docs" / "results"}
    )
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_translating_without_a_key_says_how_to_set_one(client: TestClient) -> None:
    text = "The deductible does not apply to claims for windscreen damage."
    page = client.post(
        "/ui/translate", data={"text": text, "pair": "en-th", "mode": "full", "domain": "insurance"}
    )
    api = client.post("/translate", json={"text": text, "source_lang": "en", "target_lang": "th"})
    assert page.status_code == api.status_code == 502
    assert "ANTHROPIC_API_KEY" in page.text
    assert "ANTHROPIC_API_KEY" in api.json()["detail"]
    assert "litellm" not in api.text.lower()  # the provider's own message stays server-side


@pytest.mark.parametrize(
    "path",
    [
        "/ui",
        "/ui/translate",
        "/ui/translate/domains",
        "/ui/review",
        "/ui/qa",
        "/ui/results",
        f"/ui/results/{demo.EVAL_RUN}",
        f"/ui/results/{demo.EVAL_RUN}/items",
        f"/ui/results/{demo.EVAL_RUN}/items/syn-002",
        f"/ui/results/{demo.ABLATION_RUN}",
    ],
)
def test_demo_pages_open_without_a_key(client: TestClient, path: str) -> None:
    assert client.get(path).status_code == 200


def test_saved_run_shows_plain_missing_a_term_that_full_uses(client: TestClient) -> None:
    html = client.get(f"/ui/results/{demo.EVAL_RUN}/items/syn-002").text
    assert "ค่าเสียหายส่วนแรก" in html  # plain
    assert "ความเสียหายส่วนแรก" in html  # full, the approved term
    assert "Synthetic smoke set" in client.get(f"/ui/results/{demo.EVAL_RUN}").text


def test_review_sheet_loads_and_the_fact_check_finds_the_planted_amount(
    client: TestClient,
) -> None:
    loaded = client.post(
        "/ui/review/load",
        files={"sheet": (SHEET.name, SHEET.read_bytes(), "text/csv")},
        data={"reviewer": "Demo", "pair": "en-th", "domain": "insurance"},
    )
    assert loaded.status_code == 200
    assert "นโยบาย" in loaded.text
    en, th = get_profile("en"), get_profile("th")
    issues = [bool(check_facts(*_sheet_pair(row), en, th).issues) for row in (1, 2, 3)]
    assert issues == [False, True, False]


def _sheet_pair(row_number: int) -> tuple[str, str]:
    _, row = read_sheet_rows(SHEET.name, SHEET.read_text(encoding="utf-8"))[row_number - 1]
    assert isinstance(row, dict)
    return row["source_text"], row["machine_output"]


def test_every_demo_command_runs_with_no_database_and_no_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for key in KEYS:
        monkeypatch.setenv(key, "")
    monkeypatch.chdir(PROJECT_ROOT)
    assert any("--dry-run" in arguments for arguments in DEMO_COMMANDS)
    assert any(arguments[0] == "qa" for arguments in DEMO_COMMANDS)
    for arguments in DEMO_COMMANDS:
        result = CliRunner().invoke(cli.app, arguments)
        assert result.exit_code == 0, (arguments, result.output)
