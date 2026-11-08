# ADR 0008 — No prompt caching for per-segment translation prompts

**Status:** accepted · 2026-11-08

## Context
PAR-25 set out to cut cost by caching the stable part of the prompt (PAR-51).
Anthropic caches a prompt prefix only if it is long enough: 512 tokens for
Claude Sonnet 5.5 and Haiku 5.5. A cache read is billed at about 0.1× the
input price and a cache write at about 1.25×.

Measured on the 2026-11-08 v0.2 run (claude-sonnet-5-5, 622 items):

| Mode | Median input tokens | Input share of cost |
|---|---|---|
| plain | 167 (en→th), 236 (th→en) | 16%, 38% |
| glossary | 207, 285 | 18%, 40% |
| full | 809, 609 | 47%, 58% |

The part of `translate.v1` that is the same for every call (instructions,
domain, register) is about 110 tokens. Everything else (matched glossary
terms, memory examples, preceding context, the segments) changes per item.

## Decision
Do not add cache markers or a cache-oriented template version. Keep recording
cache reads and writes per call (PAR-50), so any prompt that does cache shows
up in the summary's **Cached input** column.

## Why
- The stable prefix is about 110 tokens, under the 512-token minimum, so a
  marker would cache nothing.
- Making the prefix long enough costs more than it saves. The whole glossary
  as a prefix is about 2,000 tokens: at 0.1× that is the price of ~200 fresh
  tokens per call, more than the 50–100 tokens of matched terms sent today.
  The whole translation memory is about 19,500 tokens: about 3× today's
  memory examples, even at the cached rate. Both would also change what the
  model sees, so quality would need re-measuring.
- The cost lever that matters is the model: Haiku 5.5 costs a twentieth of
  Sonnet 5.5 per token (PAR-52).

## Consequences
- `translate.v1` stays the only template; no v2 for caching.
- Revisit this if a workload sends a large shared prefix on every call, such
  as translating many segments of one long document with its full text as
  context (the document-in/document-out epic). The usage recording is already
  in place to measure it.
