# ADR 0003 — No LangChain / LlamaIndex

**Status:** accepted · 2026-11-06

## Context
The pipeline is linear: segment → look up terms → retrieve examples → build
prompt → one LLM call → check terms. The value of the project is in measuring
exactly what each step contributes.

## Decision
Plain Python functions for the stages, LiteLLM as the only LLM client, prompts
as versioned markdown files. No orchestration framework.

## Why
- Every token sent to the model must be visible and reproducible. The prompt
  is rendered from one file, and its hash is recorded with every result.
- Framework abstractions (chains, retrievers, output parsers) would hide the
  parts this project needs to explain: what context was injected, and why.
- LiteLLM alone covers provider portability (API models now, vLLM later via
  an OpenAI-compatible endpoint) without a framework.
- Fewer dependencies with fast-moving APIs.

## Consequences
- We write our own small pieces: prompt builder, numbered-segment parser,
  retry/timeout settings (via LiteLLM). Each is unit-tested.
- If the flow becomes agentic (tool use, multi-step review), revisit this.
