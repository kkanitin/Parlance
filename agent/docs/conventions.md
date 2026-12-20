# Conventions

> **Summary:** Code and test rules every change must follow.
>
> **Contents:** typing and dependency injection, ruff settings, naming, offline unit
> tests and fakes, API tests and the app lifespan, integration tests, torch-free core
> and lazy imports (and their test), package layers.

## Rules

- `mypy --strict`; interfaces are `typing.Protocol`; dependency injection by
  constructor.
- Ruff line length 100. Thai text triggers ambiguous-character rules, which
  are ignored on purpose (`RUF001-003`).
- Spell out identifiers and paths in full (`translation_memory`, not `tm`).
- Unit tests must be offline: `tests/unit/conftest.py` makes any non-loopback
  socket connect fail. Use the fakes in `tests/fakes.py` (`FakeChatModel`,
  `FakeSegmentTranslator`) instead of real back-ends. Tests needing Postgres
  go in `tests/integration/` with `@pytest.mark.integration`.
- API tests use `TestClient(app)` **without** `with`, which skips the app's lifespan
  (it builds the real pipeline at start-up, PAR-142). A test that needs the lifespan
  sets `app.dependency_overrides[get_pipeline]` first and uses `with TestClient(app)`;
  the lifespan builds the pipeline through the overrides
  (`tests/unit/test_api_lifespan.py`).
- Core install, CI and unit tests must stay torch-free; heavy libraries
  (Docling, FlagEmbedding, COMET) belong in optional extras and must be
  imported lazily. `tests/unit/test_import_weight.py` imports `parlance.cli` and
  `parlance.api.app` in a fresh interpreter and fails if one of them is loaded.
- Imports follow the package layers in `agent/docs/architecture.md` (ADR 0015):
  `uv run lint-imports` fails on an import that points up a layer or closes a cycle.
