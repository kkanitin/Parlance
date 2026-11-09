# Commands

> **Summary:** How to install, test, lint, type-check and run Parlance, and what CI
> expects.
>
> **Contents:** dev tooling (`uv`, pytest, ruff, mypy), running the CLI/API/eval and
> dataset build, running without Postgres, Alembic migrations, CI and `uv.lock`.

## Development

Python 3.12, managed with `uv`. Always run tools through `uv run`.

```bash
uv sync                                   # core deps (torch-free); extras: --extra docs|ocr|embed|comet|langfuse|ui
                                          # comet and langfuse conflict (protobuf); never sync both
uv run pytest                             # unit tests (integration excluded by default)
uv run pytest tests/unit/test_pipeline.py::test_name   # single test
uv run pytest -m integration              # needs Postgres: docker compose up -d
uv run pytest -m local_llm                # needs a local LLM server, see docs/local-llm.md
uv run pytest -m docling                  # needs --extra docs; Docling fetches its models on
                                          # first use (or set DOCLING_ARTIFACTS_PATH, see the test)
uv run pytest -m ocr                      # needs --extra ocr; RapidOCR fetches its models on
                                          # first use (or set PARLANCE_OCR_MODELS_DIR)
uv run ruff check . && uv run ruff format --check .
uv run mypy                               # strict, covers src/ and tests/
```

## Running the app

```bash
docker compose up -d                      # Postgres 16 + pgvector; migrate service runs Alembic
uv run parlance glossary import data/glossary.csv     # stores both directions; --one-way to opt out
uv run parlance memory import data/translation_memory.csv   # approved pairs, both directions, idempotent
uv run parlance review correct "..." --target "..." --reviewer me   # write back to memory (Postgres)
uv run parlance review import reviewed.csv --reviewer me --from en --to th   # batch; blank rows skipped
uv run parlance translate --mode glossary --from en --to th "..."   # --dry-run prints the prompt only
uv run parlance eval --set tests/fixtures/smoke.jsonl --modes glossary,full   # → runs/<timestamp>/
uv run parlance eval --set tests/fixtures/smoke.jsonl --ablation   # glossary, full, full-minus-*
uv run parlance eval --set tests/fixtures/smoke.jsonl --concurrency 8   # 8 calls in flight, same results
uv run parlance eval-write-back --set data/public/v0.2/test_set.jsonl --memory-file data/public/v0.2/translation_memory.csv --glossary-csv data/public/v0.2/glossary.csv   # PAR-63 experiment
uv run parlance qa --from en --to th "..." "..." --glossary-csv data/glossary.csv   # terminology QA, no model call
uv run parlance qa --file pairs.jsonl --glossary-csv data/glossary.csv   # batch → runs/<timestamp>-qa/
uv run parlance translate-document policy.docx --from en --to th --glossary-csv data/glossary.csv   # DOCX/PDF/PNG/JPG -> DOCX + report
uv run parlance download-ocr-models       # with --extra ocr: fetch OCR models (into PARLANCE_OCR_MODELS_DIR)
uv run uvicorn parlance.api.app:app --reload          # POST /translate, /translate/document, /review, /qa
uv run parlance serve                                 # API + UI at http://127.0.0.1:8000/ui
uv sync --extra ui && uv run parlance ui              # UI in a desktop window (pywebview)
uv run parlance dataset download data/public/v0.1/sources.json   # public sources → data/raw/
uv run parlance dataset build data/public/v0.1/sources.json      # test set, memory, report
uv run parlance dataset subset data/public/v0.2/test_set.jsonl   # S/M subsets + subsets.json
```

Pass `--glossary-csv data/glossary.csv` (and `--memory-file
data/translation_memory.csv` for translation memory) to `translate`/`eval`/`qa` to
run without Postgres. Schema changes go through Alembic (`migrations/versions/`).

## CI

CI (`.github/workflows/ci.yml`) runs lint, mypy, unit and integration tests
with `UV_FROZEN=1`, so `uv.lock` must be committed in sync with
`pyproject.toml`. `smoke-eval.yml` is manual-only because it calls paid APIs.
