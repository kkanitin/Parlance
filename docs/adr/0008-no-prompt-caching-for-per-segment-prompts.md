# ADR 0008 — No prompt caching for per-segment translation prompts

**Status:** accepted · 2026-11-08 · amended 2026-11-26 (PAR-175, see the end)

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

## Amendment — 2026-11-26 (PAR-175): an opt-in cache marker for `translate.v2`

The document-context epic (PAR-155) added the workload this ADR said to wait for.
`translate.v2` puts the part of the prompt that is the same for every item of one
document and direction (instructions, domain, register, the document summary, the
defined terms) in the system message, first.

Measured on the public test sets, with Anthropic's `count_tokens` and the summary at
its 800-character cap (`docs/results/2026-11-26-stable-prefix-length/`):

| Test set | Direction | Stable prefix (Claude tokens) |
|---|---|---|
| oic-insurance-acts@0.2 | en→th | 665 |
| oic-insurance-acts@0.2 | th→en | 627 |
| jlt-insurance-acts@0.1 | en→ja | 637 |
| jlt-insurance-acts@0.1 | ja→en | 617 |

The counts are the same for Sonnet 5.5, Haiku 5.5 and Opus 5.5, and include about 8
tokens of framing. All are over the 512-token minimum, but not by much. The summary is
about 165 of those tokens, so a prefix without it (`defined_terms` or `stable_prefix`
alone) is probably below the minimum and will not cache. A real summary shorter than
the cap also brings the prefix closer to 512.

**Decision.** `PARLANCE_PROMPT_CACHE` (default off) marks the system message as a cache
breakpoint for Anthropic models (`LiteLLMChatModel`, the content-block form from
LiteLLM's prompt-caching docs). The marker is safe on every prompt: a system message under
the minimum, which includes every `translate.v1` prompt, is not cached and costs nothing
extra. Other providers get the plain string. The eval manifest records the setting. It
stays off until the PAR-177 run shows the cached-input share and the cost per 1k segments
with and without it. The summary's **Cached input** column (PAR-50) needs no change.

The original decision still holds for `translate.v1`: its stable prefix is about
110 tokens.

**Measured (PAR-177, 2026-11-26).** All three document features, Sonnet 5.5:
- 32–47% of input tokens were read from the cache;
- cost per 1k segments fell 19–34%;
- quality did not change.

This met the bar of at least 15%, so `PARLANCE_PROMPT_CACHE` now defaults to **on**
(ADR 0013). Prompts under the minimum, which includes every `translate.v1` prompt, are
still not cached and cost the same as before.

The `document` mode (`summary` + `window`, without `defined_terms`) read **0%** from the
cache in its confirmation run. Its stable prefix is under 512 tokens. Caching pays only
when the defined terms make the prefix long enough.
