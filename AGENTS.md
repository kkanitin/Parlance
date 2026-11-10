# AGENTS.md

Guidance for coding agents (Claude Code, Codex, Cursor, …) working in this
repository. This file is the index; the guidance itself lives in
`agent/docs/`. Tool-specific files such as `CLAUDE.md` only point here.

Parlance is a context-aware translation pipeline for Thai↔English documents
(plus Japanese and Vietnamese) from any domain; insurance is the best-supported
domain, with a glossary, translation memory and an LLM-reviewed test set (ADR 0010).
It injects context (glossary, register, document context, translation memory)
into an LLM prompt and **measures** whether each piece of context helps. Read `README.md` for the full picture and `docs/adr/` for why
things are the way they are.

## Index

Read the file that matches your task before you start it.

| File | Read it when you… |
| --- | --- |
| [`agent/docs/commands.md`](agent/docs/commands.md) | set up, run tests, lint, type-check, run the CLI/API/eval, or touch CI and `uv.lock` |
| [`agent/docs/architecture.md`](agent/docs/architecture.md) | change any module under `src/`: pipeline, domains, modes, prompts, profiles, glossary, translation memory, eval, corpus |
| [`agent/docs/conventions.md`](agent/docs/conventions.md) | write or review code or tests (typing, ruff, offline tests, torch-free core) |
| [`agent/docs/data-rules.md`](agent/docs/data-rules.md) | add, edit or generate anything under `data/`, `tests/fixtures/` or `runs/` |
| [`agent/docs/git.md`](agent/docs/git.md) | write a commit message: `type(topic): [TICKET,EPIC] message` |

When guidance changes, edit the topic file in `agent/docs/`. Every topic file
starts with a short **Summary** / **Contents** block; keep it accurate when you
edit the file. To add a file, copy `agent/docs/_template.md` and list the new
file in the table above.
