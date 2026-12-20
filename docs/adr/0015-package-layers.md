# ADR 0015 — Package layers, checked by import-linter

**Status:** accepted · 2026-12-20

## Context
`src/parlance/` has grown to some 30 top-level packages. Which package may import which
was settled only in practice: `agent/docs/architecture.md` described each module but no
import direction, and nothing stopped a new cycle. On 2026-12-19 (PAR-228) the top-level packages
had cycles between `pipeline` and five stages (`translation_memory`, `scoring`,
`quality`, `refine`, `document_context`) and between `eval` and `scoring`, `corpus` and
`eval`, `models` and `fact_check`, and `api` and `ui`.

Most of them come from helpers that live in the wrong package, not from tangled design.
The stages import `pipeline` for `prompt_builder.PromptTemplate`,
`term_checker.check_terms_detailed`, the `output_check` constants and
`runner.ModelCallError`; `scoring` and `terminology_qa` import `eval.metrics`;
`sources.ocr` imports `corpus.extraction`; `models` imports `fact_check.FactReport`.

## Decision
**Seven layers, imports point down only, and no cycles between top-level packages.**
A package may import from its own layer and any layer below it.

| Layer | Packages |
|---|---|
| Entry points | `cli`, `api`, `ui` |
| Tools on the library | `eval`, `corpus` |
| Applications | `documents`, `subtitles`, `markdown_translation` |
| CLI helpers | `cli_common` |
| Orchestration | `pipeline` |
| Pipeline stages | `glossary`, `translation_memory`, `document_context`, `refine`, `naturalize`, `quality`, `scoring`, `fact_check`, `terminology_qa`, `translators`, `sources`, `tracing`, `langfuse_tracer`, `otel_tracer`, `otel_scrub` |
| Foundation | `models`, `profiles`, `domains`, `config`, `errors`, `db` |

Judgement calls:

- **`scoring` is a stage, not a tool.** The pipeline (`factory`) and `naturalize`'s
  gates call it at run time (PAR-220). Its own upward imports (`pipeline.term_checker`,
  `output_check`, `stages`, `runner.ModelCallError`, `eval.metrics`) are the misplaced
  helpers above; placed among the tools, `pipeline → scoring` and `naturalize → scoring`
  would be wrong by design.
- **`cli_common` is its own layer under the applications.** It wraps `pipeline` for
  every CLI, including those in `eval`, `documents` and `subtitles`, and imports nothing
  above `pipeline`.
- **`sources` is a stage:** it turns files into segments for the pipeline.
- **`api` and `ui` share a layer**, but not a cycle: `api.app` is the composition root
  that mounts the UI, and the UI uses `api.dependencies`.
- `prompts/` holds templates, not code, so it is not in a layer.

**Checked by import-linter** (`uv run lint-imports`), configured in `pyproject.toml`:
a `layers` contract over the table, `exhaustive` so a new top-level package fails until
it is placed, and an `acyclic_siblings` contract on `parlance` at depth 0 (top-level
packages; cycles inside a package are out of scope). `TYPE_CHECKING` imports are not
counted. It runs in pre-commit and in the local CI block.

**Today's violations are known debt, listed in `ignored_imports`,** one line per module
import, grouped by the helper to move. The check passes from day one and fails on any
new violation. An entry that no longer matches an import is an error, so the list can
only shrink. Paying it down is a set of small refactors after this one, starting with
the `pipeline` helpers, which cause most of the cycles.

**Heavy optional libraries are a separate rule.** import-linter cannot tell a lazy
(function-level) import from a module-level one, so `tests/unit/test_import_weight.py`
imports `parlance.cli` and `parlance.api.app` in a fresh interpreter and fails if
torch, Docling, COMET, FlagEmbedding, faster-whisper, RapidOCR, onnxruntime, pywebview or
Langfuse is in `sys.modules`.

## Alternatives
- **PyTestArch** (architecture rules as pytest tests): rules in Python rather than
  configuration, no CLI for pre-commit, and no stale-ignore error.
- **A hand-written test over `ast`**: no indirect chains, and every rule written by hand.
- **Fix every violation first:** a dozen refactors before any guard exists, while new
  cycles keep arriving. Guard first, then pay the debt down one helper at a time.

## Consequences
- A new import that points up a layer or closes a cycle fails pre-commit, with the
  chain that breaks the rule.
- A new top-level package needs a line in `pyproject.toml` and in
  `agent/docs/architecture.md`.
- The ignore list is duplicated in the two contracts (the layer debt closes cycles
  too); moving a helper removes its lines from both.
- Function-level imports count as dependencies, so a lazy import across layers is
  still a violation; only `TYPE_CHECKING` imports are free.
