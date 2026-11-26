# translate.v2 stable prefix length (PAR-175)

**Question.** Is the part of `translate.v2` that is the same for every item of a
document and direction long enough to cache? Anthropic only caches a prefix of at least
512 tokens on Sonnet 5.5, Haiku 5.5 and Opus 5.5.

**Setup.**
- The prefix is the v2 system message: instructions, domain, register, the summary and
  the defined terms (`translate.v2@95448e2c`).
- The summary is set to its 800-character cap of English prose, so these figures are an
  upper bound for that part.
- The defined terms are the ones the source profile finds in the whole document.
  - A term the glossary has uses the glossary's rendering.
  - Any other term uses the term the other direction defines in the same position, as a
    stand-in for a proposal.
- No model was called. `count_tokens` is free.

**Reproduce.**
```
uv run python docs/results/2026-11-26-stable-prefix-length/measure.py        # offline estimate
uv run python docs/results/2026-11-26-stable-prefix-length/count_tokens.py   # exact, needs ANTHROPIC_API_KEY
```

**Result** (`prefix_lengths.json`):

| Test set | Direction | Defined terms (from glossary) | litellm estimate | Claude `count_tokens` |
|---|---|---|---|---|
| oic-insurance-acts@0.2 | en→th | 10 (4) | 467 | 665 |
| oic-insurance-acts@0.2 | th→en | 10 (4) | 434 | 627 |
| jlt-insurance-acts@0.1 | en→ja | 11 (3) | 435 | 637 |
| jlt-insurance-acts@0.1 | ja→en | 11 (3) | 414 | 617 |

- The Claude counts are the same for Sonnet 5.5, Haiku 5.5 and Opus 5.5. They include
  about 8 tokens for the one-word user message and framing.
- litellm's counter falls back to a tiktoken encoding for Claude models. It undercounts
  by about 30–45% here, so it should not be used to decide caching.

**What it means.**
- All four prefixes are over 512 with the summary on, so a cache marker can work.
- Without the summary (about 165 tokens), the prefix is probably under 512 and will not
  cache.
- ADR 0008 is amended to match: an opt-in `PARLANCE_PROMPT_CACHE` marker. The PAR-177
  run measures its effect.
