# Commands

> **Summary:** How to install, test, lint, type-check and run Parlance, and what CI
> expects.
>
> **Contents:** dev tooling (`uv`, pytest, parallel runs, coverage, ruff, mypy,
> lint-imports), the local CI block to run before a push, running the
> CLI/API/eval and dataset build, running without Postgres, Alembic migrations, CI, the
> quality regression gate, the dependency audit and `uv.lock`.

## Development

Python 3.12, managed with `uv`. Always run tools through `uv run`.

```bash
uv sync                                   # core deps (torch-free); extras: --extra docs|ocr|embed|comet|langfuse|otel|ui|audio
                                          # comet conflicts with langfuse and otel (protobuf); never sync both
uv run pytest                             # unit tests (integration excluded by default)
uv run pytest -n auto --dist worksteal    # same, in parallel (pytest-xdist): faster for the whole
                                          # suite, slower for one test (workers take ~10 s to start)
uv run pytest tests/unit/test_pipeline.py::test_name   # single test
uv run pytest -n auto --dist worksteal --cov   # with coverage (pytest-cov), as CI runs it
uv run pytest -m integration              # needs Postgres: docker compose up -d --build postgres migrate
                                          # migration downgrade tests drop tables and their rows: they
                                          # run only with PARLANCE_TEST_DOWNGRADES=1, on a throwaway
                                          # database (CI sets it), never on one with recorded experiments
uv run pytest -m local_llm                # needs a local LLM server, see docs/local-llm.md
uv run pytest -m docling                  # needs --extra docs; Docling fetches its models on
                                          # first use (or set DOCLING_ARTIFACTS_PATH, see the test)
uv run pytest -m ocr                      # needs --extra ocr; RapidOCR fetches its models on
                                          # first use (or set PARLANCE_OCR_MODELS_DIR)
uv run --extra audio pytest -m audio      # real ffmpeg + faster-whisper (downloads Whisper tiny)
uv run --extra comet pytest -m comet      # real COMET + COMET-QE on one pair (downloads both models)
uv run pytest -m live_llm -s              # paid: critique.v2 on the translationese fixtures; by hand only
uv run ruff check . && uv run ruff format --check .
uv run mypy                               # strict, covers src/ and tests/
uv run lint-imports                       # package layers and cycles (ADR 0015); also in pre-commit
```

### Local CI block

GitHub Actions is turned off for this repository, so before a push run what CI would run,
with CI's environment, and push only when all of it passes:

```bash
UV_FROZEN=1 uv sync                                   # build: fails if uv.lock is out of date
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run lint-imports                                   # package layers and cycles (ADR 0015)
GITHUB_ACTIONS=true UV_FROZEN=1 uv run pytest         # unit tests as CI runs them
```

`GITHUB_ACTIONS=true` makes Typer force coloured Rich output, as in CI, so tests that check
CLI text fail here if they would fail there.

## Running the app

```bash
docker compose up -d --build postgres migrate   # Postgres 16 + pgvector; migrate runs Alembic in the app image
                                          # --build: the image carries migrations/, so rebuild after adding one
docker compose up -d --build              # whole stack incl. app (API + UI) on :8000, see docs/deploy.md
                                          # docker-compose-local.yml: git-ignored personal copy (own paths);
                                          # never commit it, and don't document it as an entry point
uv run parlance glossary import data/glossary.csv     # stores both directions; --one-way to opt out
uv run parlance memory import data/translation_memory.csv   # approved pairs, both directions, idempotent
uv run parlance demo seed                 # PAR-117: both imports above for the 5-minute demo (docs/demo.md)
uv run parlance review correct "..." --target "..." --reviewer me   # write back to memory (Postgres)
uv run parlance review import reviewed.csv --reviewer me --from en --to th   # batch; blank rows skipped
uv run parlance translate --mode glossary --from en --to th "..."   # --dry-run prints the prompt only
uv run parlance translate --domain "" --from en --to th "..."   # no domain: no glossary/memory, neutral register (default domain: insurance)
uv run parlance eval --set tests/fixtures/smoke.jsonl --modes glossary,full   # → runs/<timestamp>/
uv run parlance eval --set tests/fixtures/smoke.jsonl --ablation   # glossary, full, full-minus-*
uv run parlance eval --set tests/fixtures/smoke.jsonl --concurrency 8   # 8 calls in flight, same results
uv run parlance eval --set tests/fixtures/smoke.jsonl --modes full --no-domain full   # + full-no-domain, compared with full
uv run parlance eval --set tests/fixtures/smoke.jsonl --modes plain,glossary --compare plain:glossary   # + Comparisons table (any A:B; refine variants get one by default)
uv run parlance translate --quality-estimate "..."   # + LLM judge score per segment (PARLANCE_JUDGE_MODEL); also on eval
uv run parlance translate --features glossary,refine --refine-scope needs_review "..."   # + MQM critique and refine pass (PARLANCE_CRITIC_MODEL)
uv run parlance eval-flagging runs/<id> --tune-set data/public/v0.2/test_set.s.jsonl   # flag rate vs bad caught, offline
uv run parlance eval-speed runs/<id>             # PAR-229: rebuild speed.json (latency, calls, cost) from results.jsonl, offline
uv run parlance eval-score runs/<id>             # PAR-188 scorecard per item -> scorecards.jsonl, scorecard.json (critic x --judge-repeats 3: paid; --no-critic)
docker compose --profile tracing up -d jaeger    # PAR-216: local Jaeger (UI :16686); then `uv sync --extra otel` and
                                                 # OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318 traces translate/eval/eval-score/API (docs/observability.md)
uv run parlance eval-compare runs/<a> runs/<b> --variant full   # B - A per direction and layer, paired, then speed and cost (>25% rise called out, --guardrail); offline
uv run parlance eval-accept runs/<id> --variant full   # record the accepted run (docs/results/accepted-runs.json; commit it)
uv run parlance eval-gate runs/<id> --variant full     # exit 1 on a new critical error or an overall drop > 3 points; offline
uv run parlance judge-calibration sample runs/<id> docs/results/<folder>   # PAR-205: seeded blind sheet for a reviewer (offline)
uv run parlance judge-calibration import <sheet.csv> docs/results/<folder> --reviewer <name> --date <YYYY-MM-DD>   # --pair-reviewer 'th->en=<name>' if another graded a direction
uv run parlance judge-calibration report docs/results/<folder>   # judge vs reviewer: Spearman, precision/recall, kappa, no-edits rate
uv run parlance judge-calibration weights docs/results/<folder> runs/<id> --rescored <copy> --out <dir>   # PAR-210: composite weightings vs the reviewer (offline)
uv run parlance experiments record runs/<id>     # Postgres: configuration + scores + speed per variant (list, show A B)
uv run parlance eval-facts --out docs/results/2026-11-25-fact-check-public --labels docs/results/2026-11-25-fact-check-public/labels.csv   # fact check false positives + seeded errors, offline
uv run parlance eval-write-back --set data/public/v0.2/test_set.jsonl --memory-file data/public/v0.2/translation_memory.csv --glossary-csv data/public/v0.2/glossary.csv   # PAR-63 experiment
uv run parlance qa --from en --to th "..." "..." --glossary-csv data/glossary.csv   # terminology QA, no model call
uv run parlance qa --file pairs.jsonl --glossary-csv data/glossary.csv   # batch → runs/<timestamp>-qa/
uv run parlance facts --from en --to th "..." "..."   # fact check: numbers, amounts, IDs, dates; no model call
uv run parlance facts --file pairs.jsonl              # batch (qa pairs format) → runs/<timestamp>-facts/
uv run parlance translate-document policy.docx --from en --to th --glossary-csv data/glossary.csv   # DOCX/PDF/PNG/JPG -> DOCX + report
uv run parlance markdown translate README.md --to th,ja,vi   # regenerate README.<lang>.md (paid; changed prose only)
uv run parlance markdown status README.md                     # offline: stale? review state per language
uv run parlance markdown review-sheet README.md --to th --out review.csv   # then review-import it
uv run parlance download-ocr-models       # with --extra ocr: fetch OCR models (into PARLANCE_OCR_MODELS_DIR)
uv run --extra audio parlance translate-media call.mp4 --from th --to en --format both   # SRT/VTT + transcript
uv run --extra audio parlance download-speech-models   # th,en models (into PARLANCE_SPEECH_TO_TEXT_MODELS_DIR)
uv run parlance speech-eval prepare                    # FLEURS audio for data/public/speech-v0.1 → data/raw/fleurs/
uv run --extra audio parlance speech-eval run --limit 2   # CER/WER + chrF on human vs model transcript → runs/<id>-speech/
uv run uvicorn parlance.api.app:app --reload          # POST /translate, /translate/document, /review, /qa, /score
uv run parlance serve                                 # API + UI at http://127.0.0.1:8000/ui
uv sync --extra ui && uv run parlance ui              # UI in a desktop window (pywebview)
uv run parlance dataset download data/public/v0.1/sources.json   # public sources → data/raw/
uv run parlance dataset build data/public/v0.1/sources.json      # test set, memory, report
uv run parlance dataset subset data/public/v0.2/test_set.jsonl   # S/M subsets + subsets.json
uv run parlance dataset split data/public/v0.2/test_set.jsonl    # tuning (from M) + held-out sets + split.json
```

Pass `--glossary-csv data/glossary.csv` (and `--memory-file
data/translation_memory.csv` for translation memory) to `translate`/`eval`/`qa` to
run without Postgres. Schema changes go through Alembic (`migrations/versions/`):
change `src/parlance/db.py` and add a hand-written migration that matches it.

```bash
uv run alembic upgrade head               # apply migrations (needs Postgres, see above)
uv run alembic check                      # after upgrade head: fails if db.py and the migrations differ
```

## CI

CI (`.github/workflows/ci.yml`) runs lint, mypy, unit and integration tests
with `UV_FROZEN=1`, so `uv.lock` must be committed in sync with
`pyproject.toml`.

- The unit-tests job reports coverage (`--cov`, no threshold) in the job summary.
- The integration job runs `alembic check` after `alembic upgrade head`, so a column or
  index added to `db.py` without a migration (or the reverse) fails CI.
- The `docker-image` job builds the `Dockerfile` image and validates both compose files;
  `tests/unit/test_deploy_files.py` checks the image stays pinned, torch-free and non-root.
- Every action in `.github/workflows/` is pinned by commit SHA with a `# vX.Y.Z` comment
  (`tests/unit/test_ci_workflows.py`); update both together.

### Quality regression gate (PAR-211)

`parlance eval-gate` is offline (it reads stored, scored runs and makes no model call), so
it belongs in the local checks before a push whenever a change can move translation
quality: a prompt template, the pipeline, a glossary, the translation memory settings, or
the model. Run it after the change's eval and `eval-score`. The paid eval itself is a
separate, manual step; paid model calls never run in CI.

```bash
uv run parlance eval --set data/public/v0.2/test_set.tuning.jsonl --modes full ...   # paid, by hand
uv run parlance eval-score runs/<id>                                                 # paid critic
uv run parlance eval-gate runs/<id> --variant full    # 0 pass, 1 fail, 2 refused
```

The gate compares the run with the **accepted run** for the same test set in
`docs/results/accepted-runs.json`. It fails on any item with an L1 gate failure the
accepted run did not have, or on an overall drop of more than `--noise` (3) points in
either direction, and names the items and gates by id. Accept a run only on purpose,
after reviewing it (`eval-compare`): `uv run parlance eval-accept runs/<id> --variant
full`, then commit the file. It holds per-item scores and ids, never text.

`dependency-audit.yml` runs `pip-audit` on the versions in `uv.lock` (the core install, and
every extra with comet, or with langfuse and otel) weekly, after a `uv.lock` change on main, and by
hand. It is not a pull-request check: a failed run means "upgrade", not "this PR broke
something". `smoke-eval.yml` is manual-only because it calls paid APIs.
