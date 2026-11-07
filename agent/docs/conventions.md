# Conventions

> **Summary:** Code and test rules every change must follow.
>
> **Contents:** typing and dependency injection, ruff settings, naming, offline unit
> tests and fakes, integration tests, torch-free core and lazy imports.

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
- Core install, CI and unit tests must stay torch-free; heavy libraries
  (Docling, FlagEmbedding, COMET) belong in optional extras and must be
  imported lazily.
