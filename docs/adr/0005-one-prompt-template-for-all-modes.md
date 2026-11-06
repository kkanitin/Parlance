# ADR 0005 — One prompt template for all LLM modes

**Status:** accepted · 2026-11-06

## Context
The project's claim is "context improves translation", shown by comparing
`plain`, `glossary` and `full`. If each mode had its own prompt, a difference
in scores could come from wording, not from the context feature.

## Decision
A single template (`prompts/translate.v1.md`) with optional sections (domain,
glossary, register, context, translation memory). A mode is a set of feature
flags (`pipeline/modes.py`) that decides which sections are rendered. `plain`
renders none. All segments go in one call as numbered lines, and the parser
refuses to guess when the numbering is lost.

## Why
- Comparing plain with glossary isolates the glossary, and comparing glossary
  with full isolates the other context features.
- The template id includes a content hash, so editing the file without bumping
  the version still shows up in run manifests.

## Consequences
- Changing the base wording affects all modes at once and needs a new
  version plus a rerun of the baselines.
- The numbered-line protocol costs a few tokens. When a model breaks it, the
  result carries a warning instead of misaligned segments.
