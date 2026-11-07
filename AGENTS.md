# AGENTS.md

Guidance for coding agents (Claude Code, Codex, Cursor, …) working in this
repository. This file is the single source of truth; tool-specific files such
as `CLAUDE.md` only point here.

Parlance is a context-aware translation pipeline (Thai↔English insurance
documents first). It injects context (glossary, register, document context,
translation memory) into an LLM prompt and **measures** whether each piece of
context helps. Read `README.md` for the full picture and `docs/adr/` for why
things are the way they are.

## Commands

Python 3.12, managed with `uv`. Always run tools through `uv run`.

```bash
uv sync                                   # core deps (torch-free); extras: --extra docs|embed|comet
uv run pytest                             # unit tests (integration excluded by default)
uv run pytest tests/unit/test_pipeline.py::test_name   # single test
uv run pytest -m integration              # needs Postgres: docker compose up -d
uv run ruff check . && uv run ruff format --check .
uv run mypy                               # strict, covers src/ and tests/
```

Running the app:

```bash
docker compose up -d                      # Postgres 16 + pgvector; migrate service runs Alembic
uv run parlance glossary import data/glossary.csv     # stores both directions; --one-way to opt out
uv run parlance memory import data/translation_memory.csv   # approved pairs, both directions, idempotent
uv run parlance translate --mode glossary --from en --to th "..."   # --dry-run prints the prompt only
uv run parlance eval --set tests/fixtures/smoke.jsonl --modes glossary,full   # → runs/<timestamp>/
uv run parlance eval --set tests/fixtures/smoke.jsonl --ablation   # glossary, full, full-minus-*
uv run uvicorn parlance.api.app:app --reload          # POST /translate
uv run parlance dataset download data/public/v0.1/sources.json   # public sources → data/raw/
uv run parlance dataset build data/public/v0.1/sources.json      # test set, memory, report
```

Pass `--glossary-csv data/glossary.csv` (and `--memory-file
data/translation_memory.csv` for translation memory) to `translate`/`eval` to
run without Postgres. Schema changes go through Alembic (`migrations/versions/`).

CI (`.github/workflows/ci.yml`) runs lint, mypy, unit and integration tests
with `UV_FROZEN=1`, so `uv.lock` must be committed in sync with
`pyproject.toml`. `smoke-eval.yml` is manual-only because it calls paid APIs.

## Architecture

Linear pipeline, plain Python, no orchestration framework (ADR 0003):

```
Source → segment → glossary lookup → translation memory → build prompt → model call → term post-check → TranslationResult
```

- `pipeline/runner.py` — `TranslationPipeline`. `prepare()` runs everything
  up to the model call (this is what `--dry-run` shows); `translate()` adds the
  call and the post-check. Back-ends are injected through the constructor.
- `pipeline/factory.py` — `build_pipeline()` wires real back-ends from
  `Settings`; shared by CLI, API and eval harness, so all three behave the same.
- `pipeline/modes.py` — a mode is a set of feature flags (`plain` → `glossary`
  → `full`, plus `google` as an external MT baseline). The runner branches on
  features, never on mode names. Term **checking** runs in every mode so modes
  stay comparable. `full-minus-<feature>` modes are generated from `full`
  (adding a flag to `full` needs a matching `Mode` member). A `Variant` is a
  named mode or a custom `--features` set; its label (`llm[glossary+memory]`)
  identifies it in results, summary and manifest, and `resolve()` is the only
  way a request becomes features.
- `prompts/translate.v1.md` — one template for all LLM modes; optional sections
  are rendered per feature flags (ADR 0005). Segments go in one call as
  `[n] text` lines and `parse_numbered_output` refuses to guess if numbering
  breaks (it returns a warning instead). Changing the template wording means
  bumping the version; the template id includes a content hash recorded in run
  manifests.
- `profiles/` — each language implements the `LanguageProfile` protocol
  (`profiles/base.py`): sentence splitting, tokenizing, normalizing, term
  patterns, registers, date formatting. `profiles/registry.py` is the **only**
  place a language code is resolved. Never write `if lang == "th"` in core
  code; add behaviour to the profile instead (ADR 0004). Adding a protocol
  method means implementing it in every profile.
- `glossary/` — CSV importer, matcher (normalized match + rapidfuzz) and
  repositories (`PostgresGlossaryRepository`, `InMemoryGlossaryRepository`).
  Thai terms are matched on normalized text, not tokens.
- `translation_memory/` — `PostgresTranslationMemoryRepository` (pgvector
  candidates) and `InMemoryTranslationMemoryRepository` (DB-less, from
  `--memory-file`) share re-ranking in `ranking.py` (cosine + rapidfuzz on
  profile-normalized text, `min_score` cut-off). `importer.py` reads CSV/JSONL;
  `embedder.py` has `HashingEmbedder` (default, torch-free) and `BGEM3Embedder`
  (`embed` extra). Vectors are stored with the embedder name; rows carry a
  unique content hash so imports are idempotent. `search(..., exclude=...)` is
  the eval leakage guard (`eval/runner.py: LEAKAGE_RULE`); do not remove it.
- `translators/` — `ChatModel` (LiteLLM, the only LLM client) and
  `SegmentTranslator` (Google Translate v2) protocols.
- `sources/` — adapters that turn input (plain text, PDF/DOCX via Docling or
  PyMuPDF fallback) into `Document` blocks.
- `eval/` — dataset loading, metrics (chrF, terminology accuracy, optional
  COMET), runner and report writing to `runs/<timestamp>/`. `significance.py`
  pairs items both modes translated and computes bootstrap intervals and
  approximate-randomization p-values (Holm-corrected) from per-item
  sufficient statistics, so corpus chrF is recomputed per resample (ADR 0006).
  `report.py` renders them and writes `comparisons.json`. Resampling is
  seeded, so keep any new randomness on the configured seed.
- `corpus/` — builds public test sets (ADR 0007): `manifest.py`
  (`sources.json`: URL, sha256, licence, split, extraction filters,
  `exclude_units`), `download.py`, `extraction.py` (PDF spans filtered by
  size/colour; `extraction_problems` flags garbled Thai), `alignment.py`
  (number-based clause/section alignment; `FORMATS` are document-genre
  markers, not language behaviour), `build.py` (test items in both
  directions, memory from `memory` documents only, leakage filter) and
  `review.py` (review sheet round trip, Cohen's kappa). CLI: `parlance
  dataset ...` in `corpus/cli.py`.
- `config.py` — `Settings` from env/`.env`, prefix `PARLANCE_` (see
  `.env.example`). Default model is a LiteLLM model string.
- `tracing.py` — `Tracer` protocol, no-op by default.

## Conventions

- `mypy --strict`; interfaces are `typing.Protocol`; dependency injection by
  constructor.
- Ruff line length 100. Thai text triggers ambiguous-character rules, which
  are ignored on purpose (`RUF001-003`).
- Spell out identifiers and paths in full (`translation_memory`, not `tm`).
- Unit tests must be offline: `tests/unit/conftest.py` makes any non-loopback
  socket connect fail. Use the fakes in `tests/fakes.py` (`FakeChatModel`,
  `FakeSegmentTranslator`) instead of real back-ends. Tests needing Postgres
  go in `tests/integration/` with `@pytest.mark.integration`.
- Core install, CI and unit tests must stay torch-free; heavy libraries
  (Docling, FlagEmbedding, COMET) belong in optional extras and must be
  imported lazily.

## Data rules

- No client or confidential data, ever. Only public bilingual documents or
  synthetic text.
- `data/raw/` and `runs/` are git-ignored.
- `data/glossary.csv`, `data/translation_memory.csv` and
  `tests/fixtures/smoke.jsonl` are synthetic smoke-test fixtures. Their CSV/JSONL column formats are documented in `README.md`.
- `data/public/<version>/` files are generated by `parlance dataset build`
  from `sources.json`; regenerate them rather than editing by hand (except
  `glossary.csv`, `sources.json` and imported review decisions).
  `tests/unit/test_public_dataset.py` guards their invariants (leakage,
  term ids, origin).
