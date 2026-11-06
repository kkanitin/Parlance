# ADR 0001 — Python, not Java

**Status:** accepted · 2026-11-06

## Context
The author's production background is Java (Spring Boot, Quarkus). The system
needs Thai NLP (segmentation, tokenization), document parsing that preserves
layout, translation metrics and neural evaluation models.

## Decision
Python 3.12 managed with uv, FastAPI + Pydantic v2, Typer.

## Why
- The libraries that matter only exist, or are only maintained, in Python:
  PyThaiNLP, Docling, sacrebleu, unbabel-comet, BGE-M3 / FlagEmbedding.
  Calling them from the JVM would mean a Python sidecar anyway.
- The eval loop (change a prompt, rerun, compare) is faster in Python, and
  that loop is the core of the project.
- The JVM habits that matter carry over: explicit interfaces (`Protocol`),
  strict typing (`mypy --strict`), small modules, dependency injection by
  constructor, a locked dependency graph (`uv.lock`).

## Consequences
- No compile-time guarantees beyond mypy; tests carry more weight.
- If a JVM service needs translations later, it calls the HTTP API.
